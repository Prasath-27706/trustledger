/* ==========================================================================
 * ReplayController — TradingView-style Manual Replay + QuantConnect-style
 * Custom Strategy Backtest, integrated with the OrderFlowChart.
 *
 * Manual mode:
 *   - Click a bar to set start point (cursor changes to crosshair, banner shows)
 *   - Configurable play speed (any value, +/- buttons, presets)
 *   - MT5-style order execution with TP/SL lines rendered on chart
 *   - Draggable TP/SL lines via chart callbacks
 *   - Floating PnL on entry line (updated each bar)
 *   - Pulsing animated playhead
 *   - Progress bar + bar counter + "Replay Complete" toast
 *
 * Algo mode:
 *   - Send custom Python strategy code OR SMA Crossover params to backend
 *   - QuantConnect-style results: Sharpe, Sortino, Calmar, CAGR, monthly grid,
 *     drawdown sub-chart, extended trade table, compare panel
 * ========================================================================== */
(function () {
    'use strict';

    const API = 'http://localhost:8000/api/v1';

    function $el(id) { return document.getElementById(id); }

    window.ReplayController = {
        sessionId: null,
        mode: null,              // 'manual' | 'algo'
        symbol: 'EURUSD.m',
        timeframe: '1m',
        totalBars: 0,
        revealedIndex: -1,
        pipelineEnabled: true,
        playing: false,
        playTimer: null,
        barsPerSecond: 1.0,      // speed in bars/second (custom)
        _lastTickTime: 0,        // for rAF-based scheduler
        _rafId: null,
        _barBuffer: [],          // pre-fetched bar snapshots for smooth play
        _bufferFetching: false,
        selecting: false,
        orderVolume: 0.01,
        tpPips: 50,
        slPips: 30,
        // Windowed bar loading — chart.bars is a sliding window over the full
        // dataset.  _windowStart/_windowEnd are ABSOLUTE indices into the
        // backend's engine.data array.
        _windowStart: 0,
        _windowEnd: 0,
        _windowSize: 5000,
        // Monotonic sequence for async data loads. Each start/seek/set_tf/
        // bars_window request captures the current seq; responses with a
        // stale seq are discarded so a slow older request can never overwrite
        // a newer timeframe's chart state (rapid TF-switch race).
        _loadSeq: 0,
        // Persisted replay session state (localStorage). Survives tab refresh
        // so a page reload restores the active backtest instead of silently
        // dropping back to LIVE mode. Cleared only on explicit exit / natural
        // completion / hard restore failure.
        REPLAY_STATE_KEY: 'replay_session_state_v1',

        // ---- lifecycle ---------------------------------------------------
        getChart() {
            return (window.orderFlowChartInstance) || null;
        },

        openReplayMenu() {
            // TradingView-style: show a small confirm dialog, keep the chart
            // visible, and remember the current chart symbol/timeframe.
            const chart = this.getChart();
            const symSel = $el('replay-confirm-symbol');
            const tfSel = $el('replay-confirm-timeframe');
            if (symSel) {
                const cur = String((chart && chart.symbol) || 'EURUSD').replace('.m', '').replace('.std', '');
                [...symSel.options].forEach(o => {
                    o.selected = String(o.value).replace('.m', '').replace('.std', '') === cur;
                });
            }
            if (tfSel) tfSel.value = (chart && chart.timeframe) ? chart.timeframe : '1m';
            const m = $el('replay-confirm-modal');
            if (m) m.style.display = 'flex';
        },

        cancelReplayConfirm() {
            const m = $el('replay-confirm-modal');
            if (m) m.style.display = 'none';
        },

        // Open the large setup modal for full control (date range, balance,
        // CSV import, algo). Still reachable from the confirm dialog.
        openReplaySetup() {
            this.cancelReplayConfirm();
            const m = $el('replay-mode-modal');
            if (m) { m.style.display = 'flex'; }
            this._fetchStoreInfo();
            this.pickMode('manual');
        },

        // Quick start: /replay/start defaults load a bounded recent slice from
        // the LOCAL data store for the selected symbol/timeframe, so this stays
        // memory-safe for the 22-year M1 store while the chart keeps its look.
        confirmReplayStart() {
            const symSel = $el('replay-confirm-symbol');
            const tfSel = $el('replay-confirm-timeframe');
            const symbol = (symSel && symSel.value) ? symSel.value : 'EURUSD.m';
            const timeframe = (tfSel && tfSel.value) ? tfSel.value : '1m';
            this.cancelReplayConfirm();
            this.startReplay(symbol, timeframe);
        },

        startReplay(symbol, timeframe) {
            const chart = this.getChart();
            if (!chart) { alert('Chart not initialised.'); return; }

            this.mode = 'manual';
            this.symbol = symbol.includes('.') ? symbol : symbol + '.m';
            this.timeframe = timeframe || (chart.timeframe || '1m');
            this.pipelineEnabled = true;
            this.revealedIndex = -1;
            this._barBuffer = [];
            this.playing = false;
            this._clearTimer();

            fetch(`${API}/replay/start`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    symbol: this.symbol,
                    count: 500000, // bounded default; backend caps and re-tails
                    timeframe: this.timeframe,
                    pipeline_enabled: this.pipelineEnabled,
                    fill_mode: ($el('replay-fillmode') && $el('replay-fillmode').value) || 'intrabar',
                    spread_points: parseFloat(($el('replay-spread') || {}).value) || 0,
                    commission_per_lot_usd: parseFloat(($el('replay-commission') || {}).value) || 0,
                    leverage: parseFloat(($el('replay-leverage') || {}).value) || 100,
                }),
            })
            .then(r => r.json())
            .then(d => {
                if (d.status !== 'success') { alert(d.message || 'Replay start failed.'); return; }
                this._applyReplayStart(d, 10000);
            })
            .catch(() => alert('Replay backend offline — is the API server running?'));
        },

        _fetchStoreInfo() {
            fetch(`${API}/data/store/info`)
                .then(r => r.json())
                .then(d => {
                    const el = $el('replay-store-info');
                    if (!el) return;
                    if (d.status !== 'success' || !d.info || !d.info.length) {
                        el.innerHTML = '<span class="text-muted">No local M1 data. Run <code>scripts/download_m1.py</code> to populate.</span>';
                        return;
                    }
                    const rows = d.info.map(s =>
                        `<b>${s.symbol}</b>: ${s.bar_count.toLocaleString()} bars, ${s.size_human} (${s.earliest} → ${s.latest})`
                    ).join('<br>');
                    el.innerHTML = `<span style="color:#4fc3f7">Local M1 Store:</span><br>${rows}`;
                })
                .catch(() => {
                    const el = $el('replay-store-info');
                    if (el) el.innerHTML = '<span class="text-muted">Store info unavailable.</span>';
                });
        },

        setStoreRange(preset) {
            const fromEl = $el('replay-store-from');
            const toEl = $el('replay-store-to');
            if (!fromEl || !toEl) return;
            const now = new Date();
            const fmt = d => d.toISOString().slice(0, 16);
            toEl.value = fmt(now);
            const from = new Date(now);
            if (preset === 'full') { from.setFullYear(2003); from.setMonth(4); from.setDate(4); }
            else if (preset === '20y') from.setFullYear(from.getFullYear() - 20);
            else if (preset === '10y') from.setFullYear(from.getFullYear() - 10);
            else if (preset === '5y') from.setFullYear(from.getFullYear() - 5);
            else if (preset === '3y') from.setFullYear(from.getFullYear() - 3);
            else if (preset === '1y') from.setFullYear(from.getFullYear() - 1);
            fromEl.value = fmt(from);
            this._estimateStoreBars();
        },

        _estimateStoreBars() {
            const fromEl = $el('replay-store-from');
            const toEl = $el('replay-store-to');
            const est = $el('replay-store-estimate');
            if (!fromEl || !toEl || !est) return;
            const from = fromEl.value;
            const to = toEl.value;
            if (!from || !to) { est.textContent = ''; return; }
            const msPerYear = 365.25 * 24 * 60 * 60 * 1000;
            const years = (new Date(to) - new Date(from)) / msPerYear;
            const estBars = Math.round(years * 363000);
            if (estBars > 1000000) {
                est.innerHTML = `<span style="color:#ff9800">~${(estBars/1000000).toFixed(1)}M bars — loading lazily, first 5000 shown on chart.</span>`;
            } else {
                est.innerHTML = `<span style="color:#4caf50">~${(estBars/1000).toFixed(0)}K bars</span>`;
            }
        },

        loadFromStore() {
            const symbol = this._readSymbol().replace('.m', '');
            const fromEl = $el('replay-store-from');
            const toEl = $el('replay-store-to');
            const from_ts = fromEl ? fromEl.value.replace('T', ' ') + ':00' : null;
            const to_ts = toEl ? toEl.value.replace('T', ' ') + ':00' : null;
            if (!from_ts || !to_ts) { this._setStatus('Pick a date range first.', 'error'); return; }

            const initBalance = parseFloat(($el('replay-initial-balance') ? $el('replay-initial-balance').value : '10000') || '10000');
            const btn = $el('replay-load-store-btn');
            if (btn) { btn.textContent = '⏳ Loading…'; btn.disabled = true; }
            this._setStatus(`Loading ${symbol} from local store (${from_ts} → ${to_ts})…`, 'info');

            fetch(`${API}/replay/start`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    symbol: symbol,
                    count: 5000,
                    timeframe: '1m',
                    initial_balance: initBalance,
                    volume: this.orderVolume,
                    pipeline_enabled: this.pipelineEnabled,
                    fill_mode: $el('replay-fillmode') ? $el('replay-fillmode').value : 'intrabar',
                    spread_points: parseFloat(($el('replay-spread') || {}).value) || 0,
                    commission_per_lot_usd: parseFloat(($el('replay-commission') || {}).value) || 0,
                    apply_commission_on: $el('replay-apply-commission-on') ? $el('replay-apply-commission-on').value : 'both',
                    swap_long_points: parseFloat(($el('replay-swap-long') || {}).value) || 0,
                    swap_short_points: parseFloat(($el('replay-swap-short') || {}).value) || 0,
                    leverage: parseFloat(($el('replay-leverage') || {}).value) || 100,
                    margin_per_lot: parseFloat(($el('replay-margin-per-lot') || {}).value) || 0,
                    from_ts: from_ts,
                    to_ts: to_ts,
                }),
            })
            .then(r => r.json())
            .then(d => {
                if (btn) { btn.textContent = '📂 Load from Local Store'; btn.disabled = false; }
                if (d.status !== 'success') {
                    const msg = d.message || 'Load failed.';
                    const est = $el('replay-store-estimate');
                    if (est && d.bar_count) {
                        est.innerHTML = `<span style="color:#ff5252">⚠ ${(d.bar_count/1000).toFixed(0)}K bars found — max ${d.max_allowed/1000}K. Pick a shorter range.</span>`;
                    }
                    this._setStatus(msg, 'error');
                    return;
                }
                this._setStatus(`Loaded ${d.total_bars.toLocaleString()} bars from local store (${d.source}).`, 'ok');
                this._applyReplayStart(d, initBalance);
            })
            .catch(() => {
                if (btn) { btn.textContent = '📂 Load from Local Store'; btn.disabled = false; }
                this._setStatus('Load failed (backend offline).', 'error');
            });
        },

        closeReplayMenu() {
            const m = $el('replay-mode-modal');
            if (m) { m.style.display = 'none'; }
            this.closeAlgoResults();
        },

        // ---- mode selection ----------------------------------------------
        pickMode(mode) {
            this.mode = mode;
            const man = $el('replay-config-manual');
            const alg = $el('replay-config-algo');
            if (man) man.style.display = (mode === 'manual') ? 'block' : 'none';
            if (alg) alg.style.display = (mode === 'algo') ? 'block' : 'none';
            const manBtn = $el('replay-mode-manual-btn');
            const algBtn = $el('replay-mode-algo-btn');
            if (manBtn) manBtn.classList.toggle('active', mode === 'manual');
            if (algBtn) algBtn.classList.toggle('active', mode === 'algo');
        },

        onStrategyChange(strategy) {
            const sma = $el('replay-sma-params');
            const cst = $el('replay-custom-params');
            if (sma) sma.style.display = (strategy === 'Custom Python') ? 'none' : 'block';
            if (cst) cst.style.display = (strategy === 'Custom Python') ? 'block' : 'none';
        },

        _readSymbol() {
            const sel = $el('replay-symbol');
            return (sel && sel.value) ? sel.value : 'EURUSD.m';
        },

        _showControlBar() {
            const bar = $el('replay-control-bar');
            if (bar) bar.style.display = 'flex';
            const strip = $el('replay-status-strip');
            if (strip) strip.style.display = 'flex';
            const dock = $el('replay-pipeline-dock');
            if (dock && dock.getAttribute('data-open') === 'true') dock.style.display = 'flex';
            this._updateAnchorBtn();
        },

        _hideControlBar() {
            const bar = $el('replay-control-bar');
            if (bar) bar.style.display = 'none';
            const strip = $el('replay-status-strip');
            if (strip) strip.style.display = 'none';
            const dock = $el('replay-pipeline-dock');
            if (dock) dock.style.display = 'none';
        },

        toggleAnchor() {
            const chart = this.getChart();
            if (!chart) return;
            chart.autoAnchorPrice = !chart.autoAnchorPrice;
            if (chart.autoAnchorPrice) {
                if (typeof chart.anchorToCurrentPrice === 'function') {
                    chart.anchorToCurrentPrice(true);
                }
                chart.draw();
            }
            this._updateAnchorBtn();
        },

        _updateAnchorBtn() {
            const chart = this.getChart();
            const btn = $el('replay-anchor-btn');
            if (!btn) return;
            const isAnchored = chart ? !!chart.autoAnchorPrice : true;
            if (isAnchored) {
                btn.classList.add('rc-active');
                btn.style.background = 'rgba(37, 99, 235, 0.4)';
                btn.style.borderColor = '#3b82f6';
                btn.style.color = '#93c5fd';
                btn.title = 'Anchor Price (Active: auto-tracking candle & price)';
            } else {
                btn.classList.remove('rc-active');
                btn.style.background = 'rgba(255, 255, 255, 0.06)';
                btn.style.borderColor = 'rgba(255, 255, 255, 0.15)';
                btn.style.color = '#94a3b8';
                btn.title = 'Anchor Price (Free-scroll mode: click to re-anchor)';
            }
        },

        _clearTimer() {
            if (this._rafId) { cancelAnimationFrame(this._rafId); this._rafId = null; }
            if (this.playTimer) { clearInterval(this.playTimer); this.playTimer = null; }
            this.playing = false;
        },

        stopReplay() {
            if (this.isTesterVisual) {
                this.isTesterVisual = false;
                this._clearTimer();
                this._hideControlBar();
                const chart = this.getChart();
                if (chart) {
                    chart.clearReplay();
                    chart.bars = [];
                    chart.fetchHistoricalData();
                }
                this.revealedIndex = -1;
                this.playing = false;
                return;
            }
            this._clearTimer();
            this._exitSelectMode();
            this.sessionId = null;
            this.revealedIndex = -1;
            this.totalBars = 0;
            this._barBuffer = [];
            this._hideControlBar();
            this._hideBacktestBadge();
            if (window.TradingSessionContext) window.TradingSessionContext.exitBacktest();
            this._clearReplayPersistence();
            this._setStatus('Replay ended.', 'info');
            // Restore live WebSocket feed
            if (window.initLiveWebSocket) {
                setTimeout(() => window.initLiveWebSocket(), 300);
            }
        },

        startTesterVisual(result) {
            if (!result || !result.metadata) return;
            const meta = result.metadata;
            const chart = this.getChart();
            if (!chart) return;

            // Clear any active session
            this._clearTimer();
            this.sessionId = null;
            this.isTesterVisual = true;
            this.testerResult = result;

            // 1. Synchronize Symbol & Timeframe everywhere
            const sym = meta.symbol || 'XAUUSD';
            const tf = meta.timeframe || '1H';
            this.symbol = sym;
            this.timeframe = tf;
            chart.symbol = sym;
            chart.timeframe = tf;

            const symInput = $el('symbol-input');
            if (symInput) symInput.value = sym;
            const symSel = $el('symbol-dropdown');
            if (symSel) {
                const opt = Array.from(symSel.options).find(o => o.value === sym || o.value === sym + '.m');
                if (opt) symSel.value = opt.value;
            }
            document.querySelectorAll('.tv-tf-btn').forEach(btn => {
                btn.classList.toggle('active', btn.textContent.trim().toUpperCase() === tf.toUpperCase());
            });

            // Update multi-pane headers if present
            document.querySelectorAll('.pane-symbol-label').forEach(el => {
                el.textContent = `${sym} · ${tf}`;
            });
            document.querySelectorAll('.pane-tf-selector').forEach(sel => {
                sel.value = tf;
            });

            // 2. Load exact bars from test
            if (result.bars && result.bars.length > 0) {
                chart.bars = this._sanitizeBars(result.bars);
            }
            if (!chart.bars || chart.bars.length === 0) {
                this._setStatus('No bars available for visual tester.', 'error');
                return;
            }

            this.totalBars = chart.bars.length;

            // 3. Map trade timestamps to exact bar indices
            const barTimeMap = new Map();
            chart.bars.forEach((b, i) => {
                const s = String(b.timestamp || '');
                if (!barTimeMap.has(s)) barTimeMap.set(s, i);
                if (!barTimeMap.has(s.slice(0, 16))) barTimeMap.set(s.slice(0, 16), i);
                if (!barTimeMap.has(s.slice(0, 10))) barTimeMap.set(s.slice(0, 10), i);
            });

            const firstBarTime = new Date(String(chart.bars[0].timestamp).replace(' ', 'T')).getTime();
            const lastBarTime = new Date(String(chart.bars[chart.bars.length - 1].timestamp).replace(' ', 'T')).getTime();

            const findBarIdx = (tsStr) => {
                if (!tsStr) return null;
                const s = String(tsStr);
                if (barTimeMap.has(s)) return barTimeMap.get(s);
                if (barTimeMap.has(s.slice(0, 16))) return barTimeMap.get(s.slice(0, 16));
                if (barTimeMap.has(s.slice(0, 10))) return barTimeMap.get(s.slice(0, 10));
                const targetTime = new Date(s.replace(' ', 'T')).getTime();
                if (isNaN(targetTime)) return null;
                // Never clamp future trades that occurred after the loaded bars!
                if (targetTime > lastBarTime + 86400000 || targetTime < firstBarTime - 86400000) {
                    return null;
                }
                let bestIdx = null, bestDiff = Infinity;
                for (let i = 0; i < chart.bars.length; i++) {
                    const bTime = new Date(String(chart.bars[i].timestamp).replace(' ', 'T')).getTime();
                    if (!isNaN(bTime)) {
                        const diff = Math.abs(bTime - targetTime);
                        if (diff < bestDiff) {
                            bestDiff = diff;
                            bestIdx = i;
                        }
                        if (bTime > targetTime) break;
                    }
                }
                return bestIdx;
            };

            // 4. Populate replayOrders with mapped bar indices (skip out-of-bounds trades)
            if (chart.replayOrders) chart.replayOrders.clear();
            const validTrades = [];
            (result.trades || []).forEach((t, i) => {
                const entryBarIdx = findBarIdx(t.open_time);
                if (entryBarIdx === null || entryBarIdx === undefined) return;

                let exitBarIdx = findBarIdx(t.close_time);
                if (exitBarIdx === null || exitBarIdx === undefined) {
                    // Trade exited after the end of this bar slice: leave as open past end
                    exitBarIdx = 999999999;
                } else if (exitBarIdx <= entryBarIdx) {
                    exitBarIdx = Math.min(this.totalBars - 1, entryBarIdx + 1);
                }

                const ticket = 900000 + i;
                const order = {
                    ticket,
                    side: t.side || 'BUY',
                    entryPrice: Number(t.entry),
                    exitPrice: (t.exit !== null && t.exit !== undefined) ? Number(t.exit) : null,
                    tpPrice: (t.tp !== undefined && t.tp !== null) ? Number(t.tp) : null,
                    slPrice: (t.sl !== undefined && t.sl !== null) ? Number(t.sl) : null,
                    volume: Number(t.lots || 0.1),
                    entryBarIdx,
                    exitBarIdx,
                    pnl: Number(t.pnl_dollars !== undefined ? t.pnl_dollars : (t.pnl || 0)),
                    closed: true
                };
                chart.replayOrders.set(ticket, order);
                validTrades.push(order);
            });
            this._testerTrades = validTrades;

            // 5. Initial start position & zoom
            let startIdx = 0;
            if (this._testerTrades.length > 0) {
                startIdx = Math.max(0, this._testerTrades[0].entryBarIdx - 15);
            }
            this.revealedIndex = startIdx;
            chart.replayActive = true;
            chart.autoAnchorPrice = true;
            chart.setReplayIndex(startIdx);
            chart.viewport.barWidth = 9;
            chart.viewport.barSpacing = 3;
            if (typeof chart.anchorToCurrentPrice === 'function') {
                chart.anchorToCurrentPrice(true);
            } else {
                chart.setCenterBar(startIdx);
                if (chart.runAutoScale) chart.runAutoScale();
            }
            chart.draw();

            // 6. Setup Replay Controls UI
            this._showControlBar();
            this._updateAnchorBtn();
            const pBtn = $el('replay-play-btn');
            if (pBtn) pBtn.textContent = '▶';
            this.playing = false;
            this.barsPerSecond = 5.0; // default visual speed
            const spdInput = $el('replay-speed-input');
            if (spdInput) spdInput.value = '5';

            this._updateTesterUI(startIdx);

            // 7. Auto-collapse strategy tester drawer so user sees chart
            if (window.StrategyTester && window.StrategyTester.open) {
                window.StrategyTester.toggle();
            }

            // 8. Auto-start playback
            setTimeout(() => {
                this.play();
            }, 300);
        },

        _updateTesterUI(idx) {
            const chart = this.getChart();
            if (!chart || !chart.bars) return;
            const total = this.totalBars;
            idx = Math.max(0, Math.min(total - 1, idx));
            this.revealedIndex = idx;

            // Bar Counter
            const counter = $el('replay-bar-counter');
            if (counter) counter.textContent = `Bar ${idx + 1} / ${total}`;

            // Date
            const dtInput = $el('replay-date-input');
            if (dtInput && chart.bars[idx]) {
                dtInput.value = String(chart.bars[idx].timestamp || '').slice(0, 16);
            }

            // Progress fill
            const fill = $el('replay-progress-fill');
            if (fill) {
                const pct = total > 1 ? (idx / (total - 1)) * 100 : 0;
                fill.style.width = `${pct.toFixed(1)}%`;
            }

            // Equity calculation
            let initBal = 10000;
            if (this.testerResult && this.testerResult.metadata && this.testerResult.metadata.initial_balance) {
                initBal = Number(this.testerResult.metadata.initial_balance);
            }
            let currentEq = initBal;
            if (this._testerTrades) {
                for (const tr of this._testerTrades) {
                    if (idx >= tr.exitBarIdx) {
                        currentEq += tr.pnl;
                    } else if (idx >= tr.entryBarIdx && idx < tr.exitBarIdx) {
                        const curBar = chart.bars[idx];
                        if (curBar) {
                            const isBuy = tr.side === 'BUY';
                            const diff = isBuy ? (curBar.close - tr.entryPrice) : (tr.entryPrice - curBar.close);
                            const mult = (this.symbol && this.symbol.includes('XAU')) ? 100.0 : 100000.0;
                            currentEq += (diff * tr.volume * mult);
                        }
                    }
                }
            }
            const eqEl = $el('replay-equity');
            if (eqEl) {
                eqEl.textContent = '$' + currentEq.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
                eqEl.style.color = currentEq >= initBal ? '#10b981' : '#f43f5e';
            }
        },

        /**
         * Fetch a window of bars centered on `absCenter` (absolute backend
         * index) and replace chart.bars.  Returns a Promise that resolves
         * with { windowStart, windowEnd, relativeIndex }.
         */
        // Defensive candle validation: only real, structurally valid candles
        // may ever reach the chart. Drops malformed rows (NaN/zero prices,
        // high < max(open,close), low > min(open,close), high < low) rather
        // than silently letting an invalid bar become a giant candle.
        _sanitizeBars(raw) {
            if (!Array.isArray(raw)) return [];
            const out = [];
            for (const b of raw) {
                if (!b) continue;
                const o = Number(b.open), h = Number(b.high),
                      l = Number(b.low), c = Number(b.close);
                if ([o, h, l, c].some(x => !isFinite(x))) continue;
                if (o <= 0 || h <= 0 || l <= 0 || c <= 0) continue;
                if (!(h >= Math.max(o, c))) continue;
                if (!(l <= Math.min(o, c))) continue;
                if (!(h >= l)) continue;
                out.push({
                    timestamp: String(b.timestamp),
                    open: o, high: h, low: l, close: c,
                    volume: Number(b.volume || 0), ticks: {},
                    gap: !!(b.gap),
                });
            }
            return out;
        },

        _fetchBarsWindow(absCenter) {
            if (!this.sessionId) return Promise.resolve(null);
            return fetch(`${API}/replay/bars_window?session_id=${this.sessionId}&center=${absCenter}&window=${this._windowSize}`)
                .then(r => r.json())
                .then(d => {
                    if (d.status !== 'success') return null;
                    const chart = this.getChart();
                    if (!chart) return null;
                    const bars = this._sanitizeBars(d.bars);
                    if (bars.length === 0) return null;
                    chart.bars = bars;
                    this._windowStart = d.window_start;
                    this._windowEnd = d.window_end;
                    const relIdx = Math.max(0, Math.min(absCenter - d.window_start, bars.length - 1));
                    return { windowStart: d.window_start, windowEnd: d.window_end, relativeIndex: relIdx };
                });
        },

        // ==================================================================
        // MANUAL MODE (TradingView-style bar replay)
        // ==================================================================
        startManual() {
            const chart = this.getChart();
            if (!chart) { alert('Chart not initialised.'); return; }

            this.mode = 'manual';
            this.symbol = this._readSymbol();
            const tfSel = $el('replay-timeframe');
            this.timeframe = (tfSel && tfSel.value) ? tfSel.value : (chart.timeframe || '1m');
            const pt = $el('replay-pipeline-toggle');
            this.pipelineEnabled = pt ? pt.checked : true;
            const countInp = $el('replay-manual-count');
            const count = countInp ? (parseInt(countInp.value, 10) || 500) : 500;
            const balInp = $el('replay-manual-balance');
            const initBalance = balInp ? (parseFloat(balInp.value) || 10000) : 10000;

            this.revealedIndex = -1;
            this._barBuffer = [];
            this.playing = false;
            this._clearTimer();

            const btn = $el('replay-manual-start');
            if (btn) { btn.textContent = 'Loading...'; btn.disabled = true; }

            fetch(`${API}/replay/start`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    symbol: this.symbol,
                    count: Math.min(count, 5000),
                    timeframe: this.timeframe,
                    pipeline_enabled: this.pipelineEnabled,
                    initial_balance: initBalance,
                    volume: this.orderVolume,
                    fill_mode: ($el('replay-fillmode') && $el('replay-fillmode').value) || 'intrabar',
                    spread_points: parseFloat(($el('replay-spread') || {}).value) || 0,
                    commission_per_lot_usd: parseFloat(($el('replay-commission') || {}).value) || 0,
                    swap_long_points: parseFloat(($el('replay-swap-long') || {}).value) || 0,
                    swap_short_points: parseFloat(($el('replay-swap-short') || {}).value) || 0,
                    leverage: parseFloat(($el('replay-leverage') || {}).value) || 100,
                }),
            })
            .then(r => r.json())
            .then(d => {
                if (btn) { btn.textContent = '▶ Start Replay'; btn.disabled = false; }
                if (d.status !== 'success') { alert(d.message || 'Replay start failed.'); return; }
                this._applyReplayStart(d, initBalance);
            })
            .catch(err => {
                if (btn) { btn.textContent = '▶ Start Replay'; btn.disabled = false; }
                console.error('Replay start failed:', err);
                alert('Replay backend offline — is the API server running?');
            });
        },

        // ---- select mode (click-on-chart to pick start bar) ----------------
        _enterSelectMode() {
            this.selecting = true;
            const chart = this.getChart();
            if (!chart) return;

            // Change cursor
            if (chart.canvas) {
                chart.canvas.style.cursor = 'crosshair';
                // REMOVE first so repeated entry (e.g. each timeframe switch
                // inside select mode) never stacks duplicate mousedown
                // handlers — otherwise one click books the start multiple times.
                chart.canvas.removeEventListener('mousedown', this._onCanvasSelect, { capture: true });
                chart.canvas.addEventListener('mousedown', this._onCanvasSelect, { capture: true });
            }

            // Show pulsing instruction banner
            const chartSection = chart.canvas ? chart.canvas.closest('.tv-chart-section, .chart-container-large') : null;
            const container = chartSection || (chart.canvas ? chart.canvas.parentElement : null);
            if (container) {
                let banner = container.querySelector('.replay-select-banner');
                if (!banner) {
                    banner = document.createElement('div');
                    banner.className = 'replay-select-banner';
                    banner.id = 'replay-select-banner';
                    banner.textContent = '⏱ Click any bar to start replay from that point';
                    container.style.position = 'relative';
                    container.appendChild(banner);
                }
                banner.style.display = 'block';
            }

            this._setStatus('Click a bar to set the replay start point.', 'info');
        },

        _exitSelectMode() {
            this.selecting = false;
            const chart = this.getChart();
            if (chart && chart.canvas) {
                chart.canvas.style.cursor = '';
                chart.canvas.removeEventListener('mousedown', this._onCanvasSelect, { capture: true });
            }
            // Hide banner
            const banner = document.getElementById('replay-select-banner');
            if (banner) banner.style.display = 'none';
        },

        _onCanvasSelect: function (e) {
            if (!window.ReplayController.selecting) return;
            // Stop BOTH propagation to other elements AND any further listeners
            // on this same canvas (the chart's own mousedown pan/draw handler),
            // so picking the replay start point never triggers a pan.
            e.stopImmediatePropagation();
            const chart = window.ReplayController.getChart();
            if (!chart || !chart.canvas) return;
            const rect = chart.canvas.getBoundingClientRect();
            const x = e.clientX - rect.left;
            const relIdx = Math.floor(chart.xToBar(x));
            if (relIdx >= 0 && relIdx < chart.bars.length) {
                // Convert window-relative index to absolute
                const absIdx = window.ReplayController._windowStart + relIdx;
                chart.setReplayIndex(relIdx);
                window.ReplayController.selectStart(absIdx);
            }
        },

        selectStart(absBarIndex) {
            this._exitSelectMode();
            const chart = this.getChart();
            const targetIdx = Math.max(0, Math.min(absBarIndex, this.totalBars - 1));

            fetch(`${API}/replay/seek?session_id=${this.sessionId}&index=${targetIdx}&window=${this._windowSize}`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.status !== 'success') {
                        this._setStatus('Could not reveal starting bar.', 'error');
                        return;
                    }
                    // Replace chart bars with window
                    if (d.bars && d.bars.length > 0 && chart) {
                        const bars = this._sanitizeBars(d.bars);
                        if (bars.length === 0) {
                            this._setStatus('Could not load valid bars for start point.', 'error');
                            return;
                        }
                        chart.bars = bars;
                        this._windowStart = d.window_start;
                        this._windowEnd = d.window_end;
                    }
                    this.revealedIndex = Math.max(0, targetIdx - this._windowStart);
                    if (chart) {
                        chart.setReplayIndex(this.revealedIndex);
                        chart.fitToScreen();
                        chart.setCenterBar(this.revealedIndex);
                    }
                    if ((d.data_start && d.data_end) || (d.store_start && d.store_end)) this._setDateBounds(bars, d.data_start, d.data_end, d.store_start, d.store_end);
                    if (d.state) this._updateState(d.state, d.snapshot);
                    this._persistReplay();
                    this._setStatus('Replay ready — use controls to step through time.', 'ok');
                })
                .catch(() => this._setStatus('Reveal failed (backend offline).', 'error'));
        },

        // ---- playback controls --------------------------------------------
        togglePlay() {
            if (this.playing) this.pause();
            else this.play();
        },

        play() {
            const chart = this.getChart();
            if (chart) {
                chart.autoAnchorPrice = true;
                if (typeof chart.anchorToCurrentPrice === 'function') {
                    chart.anchorToCurrentPrice(true);
                }
            }
            this._updateAnchorBtn();

            if (this.isTesterVisual) {
                if (this.revealedIndex >= this.totalBars - 1) {
                    this.revealedIndex = 0;
                }
                this.playing = true;
                const btn = $el('replay-play-btn');
                if (btn) btn.textContent = '⏸';
                this._lastTickTime = performance.now();
                this._rafTick();
                return;
            }
            if (!this.sessionId) return;
            if (this.revealedIndex >= this.totalBars - 1) {
                this._setStatus('Replay complete.', 'info');
                return;
            }
            this.playing = true;
            const btn = $el('replay-play-btn');
            if (btn) btn.textContent = '⏸';
            this._lastTickTime = performance.now();
            this._rafTick();
        },

        pause() {
            this.playing = false;
            this._clearTimer();
            const btn = $el('replay-play-btn');
            if (btn) btn.textContent = '▶';
        },

        _rafTick() {
            if (!this.playing) return;
            const now = performance.now();
            const elapsed = (now - this._lastTickTime) / 1000; // seconds since last bar
            const msPerBar = 1000 / Math.max(0.1, this.barsPerSecond);
            const barsDue = Math.floor(elapsed * this.barsPerSecond);

            if (barsDue >= 1) {
                this._lastTickTime = now;
                this.stepForward(barsDue);
            }
            if (this.playing) {
                this._rafId = requestAnimationFrame(() => this._rafTick());
            }
        },

        stepForward(n) {
            n = Math.max(1, n || 1);
            if (this.isTesterVisual) {
                const prev = this.revealedIndex;
                const next = Math.min(this.totalBars - 1, this.revealedIndex + n);
                this.revealedIndex = next;
                const chart = this.getChart();
                if (chart) {
                    chart.setReplayIndex(next, prev);
                    if (chart.autoAnchorPrice && typeof chart.anchorToCurrentPrice === 'function') {
                        chart.anchorToCurrentPrice();
                    } else {
                        chart.setCenterBar(next);
                    }
                }
                this._updateTesterUI(next);
                if (next >= this.totalBars - 1) {
                    this.pause();
                    this._setStatus('✓ Visual Backtest Complete.', 'info');
                }
                return;
            }
            if (!this.sessionId) return;
            fetch(`${API}/replay/step?session_id=${this.sessionId}&n=${n}`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.status === 'done') {
                        this.pause();
                        this._setStatus('✓ Replay complete.', 'info');
                        this._showCompleteToast();
                        this.stopReplay();
                        return;
                    }
                    if (d.status === 'success') {
                        const absIdx = (d.state && d.state.bar_index !== undefined)
                            ? d.state.bar_index : (this._windowStart + this.revealedIndex + n);
                        const prev = this.revealedIndex;

                        // Check if we need a new window (within 200 bars of edge)
                        const needNewWindow = absIdx >= this._windowEnd - 200 || absIdx < this._windowStart + 200;

                        const applyUpdate = (newAbsIdx) => {
                            // Convert absolute index to relative to current window
                            this.revealedIndex = Math.max(0, Math.min(newAbsIdx - this._windowStart, (this._windowEnd - this._windowStart) - 1));
                            const chart = this.getChart();
                            if (chart) {
                                chart.setReplayIndex(this.revealedIndex, prev);
                                if (chart.autoAnchorPrice && typeof chart.anchorToCurrentPrice === 'function') {
                                    chart.anchorToCurrentPrice();
                                } else {
                                    chart.setCenterBar(this.revealedIndex);
                                }
                            }
                            if (d.state) {
                                this._updateState(d.state, d.snapshot);
                                if (chart && d.state.open_trades) {
                                    const currentPrice = d.state.current_price;
                                    if (currentPrice) {
                                        (d.state.open_trades || []).forEach(t => {
                                            if (chart.updateReplayOrderPnL) {
                                                chart.updateReplayOrderPnL(t.ticket, currentPrice, t.side, t.entry_price, t.volume, t.symbol);
                                            }
                                        });
                                    }
                                }
                            }
                            this._persistReplay();
                        };

                        if (needNewWindow) {
                            this._fetchBarsWindow(absIdx).then(result => {
                                if (result) {
                                    this.revealedIndex = result.relativeIndex;
                                    const chart = this.getChart();
                                    if (chart) {
                                        chart.setReplayIndex(this.revealedIndex, -1);
                                        if (chart.autoAnchorPrice && typeof chart.anchorToCurrentPrice === 'function') {
                                            chart.anchorToCurrentPrice();
                                        } else {
                                            chart.setCenterBar(this.revealedIndex);
                                        }
                                    }
                                    if (d.state) this._updateState(d.state, d.snapshot);
                                    this._persistReplay();
                                }
                            });
                        } else {
                            applyUpdate(absIdx);
                        }
                    }
                })
                .catch(() => { if (this.playing) this.pause(); });
        },

        stepBackward() {
            if (this.isTesterVisual) {
                const prev = this.revealedIndex;
                const next = Math.max(0, this.revealedIndex - 1);
                this.revealedIndex = next;
                const chart = this.getChart();
                if (chart) {
                    chart.setReplayIndex(next, prev);
                    if (chart.autoAnchorPrice && typeof chart.anchorToCurrentPrice === 'function') {
                        chart.anchorToCurrentPrice();
                    } else {
                        chart.setCenterBar(next);
                    }
                }
                this._updateTesterUI(next);
                return;
            }
            if (!this.sessionId) return;
            fetch(`${API}/replay/rewind?session_id=${this.sessionId}&n=1`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.status === 'success' && d.state) {
                        const absIdx = d.state.bar_index;
                        const needNewWindow = absIdx < this._windowStart + 200 || absIdx >= this._windowEnd - 200;
                        if (needNewWindow) {
                            this._fetchBarsWindow(absIdx).then(result => {
                                if (result) {
                                    this.revealedIndex = result.relativeIndex;
                                    const chart = this.getChart();
                                    if (chart) {
                                        chart.setReplayIndex(this.revealedIndex);
                                        if (chart.autoAnchorPrice && typeof chart.anchorToCurrentPrice === 'function') {
                                            chart.anchorToCurrentPrice();
                                        } else {
                                            chart.setCenterBar(this.revealedIndex);
                                        }
                                    }
                                    this._updateState(d.state, null);
                                    this._persistReplay();
                                }
                            });
                        } else {
                            this.revealedIndex = Math.max(0, absIdx - this._windowStart);
                            const chart = this.getChart();
                            if (chart) {
                                chart.setReplayIndex(this.revealedIndex);
                                if (chart.autoAnchorPrice && typeof chart.anchorToCurrentPrice === 'function') {
                                    chart.anchorToCurrentPrice();
                                } else {
                                    chart.setCenterBar(this.revealedIndex);
                                }
                            }
                            this._updateState(d.state, null);
                            this._persistReplay();
                        }
                    }
                });
        },

        // ---- intrabar tick stepping (Phase D) -----------------------------
        // Bound the Go-to-date input by the FULL STORE range (not just the
        // currently-loaded window) so the picker always covers every date the
        // local store can replay (e.g. 2003 → 2025 for EURUSD M1).
        _setDateBounds(bars, dataStart, dataEnd, storeStart, storeEnd) {
            const inp = $el('replay-date-input');
            if (!inp) return;
            const fmt = s => String(s).replace(' ', 'T').slice(0, 16);
            let lo, hi;
            if (storeStart && storeEnd) {
                lo = storeStart; hi = storeEnd;
            } else if (dataStart && dataEnd) {
                lo = dataStart; hi = dataEnd;
            } else if (bars && bars.length) {
                lo = bars[0].timestamp; hi = bars[bars.length - 1].timestamp;
            } else {
                return;
            }
            inp.min = fmt(lo);
            inp.max = fmt(hi);
            inp.title = `Jump to date/time (available: ${lo} → ${hi})`;
        },

        tickStep() {
            if (!this.sessionId) return;
            const lbl = $el('replay-tick-label');
            fetch(`${API}/replay/tick?session_id=${this.sessionId}`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.status === 'success' && d.tick) {
                        const t = d.tick;
                        if (lbl) lbl.textContent = `${t.index + 1}/${t.total} ${t.label}`;
                        this._setStatus(`Tick ${t.label} @ ${Number(t.price).toFixed(5)} (bar ${t.bar_index + 1}/${this.totalBars})`, 'info');
                        if (d.state) this._updateState(d.state, null);
                    } else if (d.status === 'bar_exhausted') {
                        if (lbl) lbl.textContent = '';
                        // Current bar's OHLC points are spent — advance one bar;
                        // the next bar's Open tick becomes available immediately.
                        this._setStatus('Bar ticks exhausted — advancing to next bar.', 'info');
                        this.stepForward(1);
                    }
                })
                .catch(() => this._setStatus('Tick step failed (backend offline).', 'error'));
        },

        // ---- speed controls (custom) --------------------------------------
        setSpeedFromInput(val) {
            const v = parseFloat(val);
            if (!isNaN(v) && v > 0) {
                this.barsPerSecond = v;
                this._updateSpeedUI();
            }
        },

        adjustSpeed(delta) {
            // delta = +1 or -1: next step up/down in a nice sequence
            const steps = [0.5, 1, 2, 3, 5, 10, 20, 50, 100];
            let cur = this.barsPerSecond;
            let idx = 0;
            let best = 0;
            steps.forEach((s, i) => { if (Math.abs(s - cur) < Math.abs(steps[best] - cur)) best = i; });
            idx = Math.max(0, Math.min(steps.length - 1, best + delta));
            this.barsPerSecond = steps[idx];
            this._updateSpeedUI();
        },

        setPresetSpeed(v) {
            this.barsPerSecond = v;
            this._updateSpeedUI();
            // Update active state on preset buttons
            document.querySelectorAll('.rc-preset-btn').forEach(b => {
                b.classList.toggle('active', parseFloat(b.textContent.replace('×', '')) === v);
            });
        },

        _updateSpeedUI() {
            const inp = $el('replay-speed-input');
            if (inp) inp.value = this.barsPerSecond;
            this._persistReplay();
        },

        // Click on the progress timeline to jump straight to that position.
        seekToProgress(ev) {
            if (this.isTesterVisual && this.totalBars > 0) {
                const wrap = ev.currentTarget;
                const rect = wrap.getBoundingClientRect();
                const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / (rect.width || 1)));
                const absIdx = Math.round(frac * (this.totalBars - 1));
                const chart = this.getChart();
                if (chart) {
                    chart.setReplayIndex(absIdx);
                    chart.setCenterBar(absIdx);
                }
                this._updateTesterUI(absIdx);
                return;
            }
            if (!this.sessionId || this.totalBars <= 0) return;
            const wrap = ev.currentTarget;
            const rect = wrap.getBoundingClientRect();
            const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / (rect.width || 1)));
            const absIdx = Math.round(frac * (this.totalBars - 1));
            this._setStatus(`Jumping to bar ${absIdx + 1}/${this.totalBars}…`, 'info');
            this.selectStart(absIdx);
        },

        // Robust date parsing for the Go-to-date input (a plain text field, so
        // the exact visible string IS input.value). Accepts DD/MM/YYYY,
        // DD-MM-YYYY, YYYY-MM-DD (or / and . separators) with an optional
        // HH:MM[:SS] time separated by space or 'T'. Never relies on
        // new Date("17/01/2022") — that format is not reliably parseable by
        // the JS engine. Returns the server-style naive "YYYY-MM-DD HH:MM:SS"
        // string, or null when the text cannot be parsed.
        _parseDateText(raw) {
            if (!raw) return null;
            const s = String(raw).trim();
            if (!s) return null;
            let datePart = s, timePart = null;
            if (s.includes('T')) {
                const p = s.split('T');
                datePart = p[0]; timePart = p[1];
            } else {
                const m = s.match(/^(\S+)\s+(\S+)$/);
                if (m && /^\d{1,2}:\d{2}/.test(m[2])) { datePart = m[1]; timePart = m[2]; }
            }

            const parts = datePart.split(/[\/\-.]/).map(p => p.trim());
            let y, mo, d;
            if (parts.length === 3 && /^\d{4}$/.test(parts[0])) {
                [y, mo, d] = [Number(parts[0]), Number(parts[1]), Number(parts[2])];   // YYYY-MM-DD
            } else if (parts.length === 3 && /^\d{4}$/.test(parts[2])) {
                [d, mo, y] = [Number(parts[0]), Number(parts[1]), Number(parts[2])];   // DD/MM/YYYY
            } else {
                return null;
            }

            let hh = 0, mm = 0, ss = 0;
            if (timePart) {
                const tm = timePart.match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?/);
                if (!tm) return null;
                hh = Number(tm[1]); mm = Number(tm[2]); ss = tm[3] ? Number(tm[3]) : 0;
            }

            if (y < 1990 || y > 2100) return null;
            if (mo < 1 || mo > 12 || d < 1 || d > 31 || hh > 23 || mm > 59 || ss > 59) return null;

            const dt = new Date(Date.UTC(y, mo - 1, d, hh, mm, ss));
            // Round-trip check rejects impossible dates (e.g. 2022-02-30).
            if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) return null;
            const pad = n => String(n).padStart(2, '0');
            return `${y}-${pad(mo)}-${pad(d)} ${pad(hh)}:${pad(mm)}:${pad(ss)}`;
        },

        jumpToDate() {
            const inp = $el('replay-date-input');
            const raw = inp ? inp.value : '';
            const ts = this._parseDateText(raw);
            if (!ts) {
                const txt = String(raw || '').trim();
                this._setStatus(txt
                    ? `Could not parse "${txt}" (use DD/MM/YYYY or YYYY-MM-DD, optional HH:MM).`
                    : 'Pick a date first.', 'info');
                return;
            }
            if (!this.sessionId) { this._setStatus('Start a replay first (Replay → Enter Backtest).', 'error'); return; }
            this._setStatus('Jumping to ' + ts + '...', 'info');
            fetch(`${API}/replay/seek_date?session_id=${this.sessionId}&ts=${encodeURIComponent(ts)}&window=${this._windowSize}`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.status !== 'success') { this._setStatus(d.message || 'Jump failed.', 'error'); return; }
                    this._applySeekDateSuccess(d, ts);
                })
                .catch(() => this._setStatus('Jump failed (backend offline).', 'error'));
        },

        // ---- replay session persistence (survives tab refresh) ------------
        // The backend keeps replay sessions in-memory keyed by session_id, so
        // a page refresh only loses the FRONTEND state. Persist enough of it
        // to rebuild the UI and reconnect to the same backend session when it
        // is still alive. localStorage matches the existing replay_bar_pos key.
        _persistReplay() {
            // Only persist once a replay is actually active (or being restored);
            // UI-only tweaks like a speed preset with no session must not write
            // active:true and resurrect a phantom replay on the next refresh.
            if (!this.sessionId && !this._restoring) return;
            try {
                const chart = this.getChart();
                let ts = null;
                if (this.revealedIndex >= 0 && chart && chart.bars && chart.bars[this.revealedIndex]) {
                    ts = chart.bars[this.revealedIndex].timestamp;
                }
                localStorage.setItem(this.REPLAY_STATE_KEY, JSON.stringify({
                    version: 1,
                    active: true,
                    symbol: this.symbol,
                    timeframe: this.timeframe,
                    sessionId: this.sessionId || null,
                    replayTimestamp: ts,
                    revealedIndex: this.revealedIndex,
                    windowStart: this._windowStart,
                    windowEnd: this._windowEnd,
                    totalBars: this.totalBars,
                    barsPerSecond: this.barsPerSecond,
                    wasPlaying: this.playing,
                    savedAt: new Date().toISOString(),
                }));
            } catch (_) {}
        },

        _clearReplayPersistence() {
            try { localStorage.removeItem(this.REPLAY_STATE_KEY); } catch (_) {}
        },

        // Apply a /replay/seek_date response to chart + replay state. Shared
        // by jumpToDate(), the refresh restore, and the recreate fallback so
        // the post-seek UI behaviour stays identical everywhere.
        _applySeekDateSuccess(d, ts) {
            if (Number.isFinite(d.window_start)) this._windowStart = d.window_start;
            if (Number.isFinite(d.window_end)) this._windowEnd = d.window_end;

            const chart = this.getChart();
            let bars = null;
            if (chart && d.bars && d.bars.length > 0) {
                bars = this._sanitizeBars(d.bars);
                if (bars.length > 0) chart.bars = bars;
            }

            const windowLen = (bars && bars.length) || 0;
            this.revealedIndex = windowLen > 0
                ? Math.max(0, Math.min(d.index - this._windowStart, windowLen - 1))
                : 0;
            if (d.total_bars) this.totalBars = d.total_bars;

            if (chart) {
                this._exitSelectMode();
                chart.setReplayIndex(this.revealedIndex);
                chart.fitToScreen();
                chart.setCenterBar(this.revealedIndex);
                chart.draw();
            }
            if ((d.data_start && d.data_end) || (d.store_start && d.store_end)) this._setDateBounds(bars, d.data_start, d.data_end, d.store_start, d.store_end);
            this._syncHeaderToSession();
            this._updateState(d.state, d.snapshot);
            this._showControlBar();
            this._showBacktestBadge();
            if (window.TradingSessionContext) window.TradingSessionContext.enterBacktest(this.sessionMode || 'MANUAL_BACKTEST');
            const inp = $el('replay-date-input');
            if (inp && bars && bars[this.revealedIndex]) {
                inp.value = String(bars[this.revealedIndex].timestamp).substring(0, 16);
            }
            if (d.found === false) {
                const range = (d.earliest_ts && d.latest_ts)
                    ? `${d.earliest_ts} → ${d.latest_ts}` : 'loaded window';
                this._setStatus(`⚠ "${ts}" is OUTSIDE the loaded data (available: ${range}). Jumped to the nearest bar.`, 'error');
            } else {
                this._setStatus('Replay ready. Use controls to advance.', 'ok');
            }
            this._persistReplay();
        },

        _seekToTimestamp(ts) {
            return fetch(`${API}/replay/seek_date?session_id=${this.sessionId}&ts=${encodeURIComponent(ts)}&window=${this._windowSize}`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.status !== 'success') return Promise.reject(new Error(d.message || 'seek_date failed'));
                    this._applySeekDateSuccess(d, ts);
                    return true;
                });
        },

        // Create a fresh backend session from the persisted symbol/timeframe,
        // then (when a timestamp is given) seek it to that position.
        _recreateSessionForRestore(ts) {
            return fetch(`${API}/replay/start`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    symbol: this.symbol,
                    count: 500000,
                    timeframe: this.timeframe,
                    pipeline_enabled: this.pipelineEnabled,
                    fill_mode: ($el('replay-fillmode') && $el('replay-fillmode').value) || 'intrabar',
                    spread_points: parseFloat(($el('replay-spread') || {}).value) || 0,
                    commission_per_lot_usd: parseFloat(($el('replay-commission') || {}).value) || 0,
                    leverage: parseFloat(($el('replay-leverage') || {}).value) || 100,
                }),
            })
            .then(r => r.json())
            .then(d => {
                if (d.status !== 'success') return Promise.reject(new Error(d.message || 'replay/start failed'));
                this._applyReplayStart(d, d.state ? d.state.balance : 10000);
                if (ts) {
                    // A fresh session may not cover the saved date — seek_date
                    // re-resolves from the store when needed. If the position
                    // itself can't be found, keep the (valid) session and warn
                    // instead of tearing the whole restore down.
                    return this._seekToTimestamp(ts).catch(() => {
                        this._setStatus('Replay restored, but the saved position could not be found — click a bar or use Go-to-date.', 'error');
                    });
                }
                return true;
            });
        },

        _restoreReplay() {
            let saved = null;
            try { saved = JSON.parse(localStorage.getItem(this.REPLAY_STATE_KEY) || 'null'); } catch (_) {}
            if (!saved || !saved.active || saved.version !== 1) return;

            const chart = this.getChart();
            if (!chart) { this._clearReplayPersistence(); return; }

            const sym = String(saved.symbol || 'EURUSD.m');
            this.symbol = sym.includes('.') ? sym : sym + '.m';
            this.timeframe = String(saved.timeframe || '1m');
            if (Number.isFinite(saved.barsPerSecond) && saved.barsPerSecond > 0) this.barsPerSecond = saved.barsPerSecond;
            this.sessionMode = 'MANUAL_BACKTEST';
            this.pipelineEnabled = true;
            this.revealedIndex = -1;
            this.playing = false;
            this._clearTimer();
            this._restoring = true;

            // Raise backtest mode SYNCHRONOUSLY (before any await) so every
            // live side effect of the default LIVE init (history fetch, WS
            // ticks) is suppressed by the existing isBacktestMode() guards.
            if (window.TradingSessionContext) window.TradingSessionContext.enterBacktest('MANUAL_BACKTEST');
            if (window.stopLiveWebSocket) window.stopLiveWebSocket();
            this._showControlBar();
            this._showBacktestBadge();
            this._updateSpeedUI();
            this._setStatus('Restoring replay session…', 'info');

            const ts = saved.replayTimestamp || null;

            const task = ts
                ? (saved.sessionId ? this._seekToTimestamp(ts).catch(() => this._recreateSessionForRestore(ts)) : this._recreateSessionForRestore(ts))
                : this._recreateSessionForRestore(null);

            task.then(() => {
                this._restoring = false;
                this._setStatus(ts ? 'Replay restored from last session.' : 'Replay restored (select mode).', 'ok');
            }).catch(err => {
                this._restoring = false;
                // Genuine failure (backend unreachable / cannot start a
                // session): do NOT silently exit — clear the stale state and
                // fall back to a clean LIVE app with a visible error.
                this._setStatus('Could not restore the saved replay session: ' + (err && err.message ? err.message : 'unknown error'), 'error');
                this._clearReplayPersistence();
                if (window.TradingSessionContext) window.TradingSessionContext.exitBacktest();
                this._hideControlBar();
                this._hideBacktestBadge();
                if (window.initLiveWebSocket) window.initLiveWebSocket();
            });
        },

        // ---- CSV manual data import (deep history escape hatch) ------------
        _applyReplayStart(d, initBalance) {
            const chart = this.getChart();
            if (!chart) return;

            // Pause live WebSocket so simulated ticks don't overwrite real bars
            if (window.stopLiveWebSocket) window.stopLiveWebSocket();

            this.sessionId = d.session_id;
            this.totalBars = d.total_bars;
            if (d.symbol) this.symbol = d.symbol;
            if (d.timeframe) this.timeframe = d.timeframe;
            this.sessionMode = d.mode || 'MANUAL_BACKTEST';
            this._setDateBounds(d.bars, d.data_start, d.data_end, d.store_start, d.store_end);
            const bars = this._sanitizeBars(d.bars);
            if (bars.length === 0) {
                this._setStatus('Replay could not load valid bars.', 'error');
                return;
            }
            chart.bars = bars;
            chart.timeframe = this.timeframe;  // single source of truth
            this._windowStart = 0;
            this._windowEnd = bars.length;
            chart.clearReplay();
            if (chart.replayOrders) chart.replayOrders.clear();
            chart.fitToScreen();
            this.closeReplayMenu();
            this._showControlBar();
            this._enterSelectMode();
            // Raise the global mode so every guard in the UI agrees we are backtesting.
            if (window.TradingSessionContext) {
                window.TradingSessionContext.enterBacktest(this.sessionMode);
            }
            this._showBacktestBadge();
            // Sync the symbol/range/timeframe widgets to the session symbol so
            // the header does not silently drift back to live data.
            this._syncHeaderToSession();
            this._setStatus('Click a bar on the chart to set the replay start point.', 'info');
            this._updateState({ bar_index: -1, total_bars: this.totalBars, balance: d.state ? d.state.balance : initBalance, equity: initBalance }, null);
            this._persistReplay();
        },

        _showBacktestBadge() {
            const badge = document.getElementById('bt-mode-badge');
            const btn = document.getElementById('bt-exit-btn');
            if (badge) {
                badge.style.display = 'inline-flex';
                badge.textContent = this.sessionMode === 'ALGO_BACKTEST' ? '[ALGO BACKTEST]' : '[BACKTEST]';
            }
            if (btn) btn.style.display = 'inline-flex';
        },

        _hideBacktestBadge() {
            const badge = document.getElementById('bt-mode-badge');
            const btn = document.getElementById('bt-exit-btn');
            if (badge) badge.style.display = 'none';
            if (btn) btn.style.display = 'none';
        },

        _syncHeaderToSession() {
            const dropdown = document.getElementById('symbol-dropdown');
            const input = document.getElementById('symbol-input');
            const title = document.getElementById('chart-title-asset');
            const sym = String(this.symbol || '').replace('.m', '').replace('.std', '');
            if (dropdown) dropdown.value = sym;
            if (input) input.value = sym;
            if (title) title.textContent = this.symbol;
            // Highlight the active timeframe button.
            document.querySelectorAll('.tv-tf-btn').forEach(btn => {
                btn.classList.toggle('active', btn.textContent === this.timeframe);
            });
        },

        // ---- in-session symbol change ------------------------------------
        // Changing the instrument while backtesting must NOT leave backtest
        // mode. We start a fresh session on the new symbol at the current
        // timeframe and stay in MANUAL_BACKTEST.
        changeBacktestSymbol(symbol) {
            if (!symbol) return;
            const clean = String(symbol).replace('.m', '').replace('.std', '');
            const oldSession = this.sessionId;
            this.symbol = symbol.includes('.') ? symbol : clean + '.m';
            const chart = this.getChart();

            fetch(`${API}/replay/start`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    symbol: this.symbol,
                    count: Math.min(5000, this.totalBars || 5000),
                    timeframe: this.timeframe,
                    initial_balance: 10000,
                    volume: this.orderVolume,
                    pipeline_enabled: this.pipelineEnabled,
                    fill_mode: ($el('replay-fillmode') && $el('replay-fillmode').value) || 'intrabar',
                    spread_points: parseFloat(($el('replay-spread') || {}).value) || 0,
                    commission_per_lot_usd: parseFloat(($el('replay-commission') || {}).value) || 0,
                    leverage: parseFloat(($el('replay-leverage') || {}).value) || 100,
                }),
            })
            .then(r => r.json())
            .then(d => {
                if (d.status !== 'success') {
                    this._setStatus('Could not switch symbol in backtest: ' + (d.message || 'start failed.'), 'error');
                    return;
                }
                // Kill the old backend session now that the new one exists.
                if (oldSession && oldSession !== d.session_id) {
                    fetch(`${API}/replay?session_id=${oldSession}`, { method: 'DELETE' }).catch(() => {});
                }
                this._applyReplayStart(d, 10000);
                this._setStatus(`Backtest symbol switched to ${d.symbol} (${d.source}). Click a bar to set the start point.`, 'ok');
            })
            .catch(() => this._setStatus('Symbol switch failed (backend offline).', 'error'));
        },

        // ---- in-session timeframe change ----------------------------------
        // Switches the timeframe WITHOUT exiting the backtest. The backend
        // re-resolves the data at the new timeframe and preserves time/account.
        switchBacktestTimeframe(tf) {
            if (!this.sessionId) return;
            this.timeframe = tf;
            this._setStatus(`Switching timeframe to ${tf} (staying in backtest)…`, 'info');
            // Capture the load sequence so a stale response (from a previous
            // rapid TF click) can't overwrite this newer timeframe's bars.
            const seq = ++this._loadSeq;
            fetch(`${API}/replay/set_timeframe`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: this.sessionId, timeframe: tf, window: this._windowSize }),
            })
            .then(r => r.json())
            .then(d => {
                if (seq !== this._loadSeq) return; // superseded by a newer request
                if (d.status !== 'success') {
                    this._setStatus('Timeframe switch failed: ' + (d.message || 'backend error.'), 'error');
                    return;
                }
                this.totalBars = d.total_bars;
                if (d.session) {
                    if (d.session.symbol) this.symbol = d.session.symbol;
                    if (d.session.timeframe) this.timeframe = d.session.timeframe;
                }
                const chart = this.getChart();
                let bars = null;
                if (chart && d.bars && d.bars.length) {
                    bars = this._sanitizeBars(d.bars);
                    if (bars.length === 0) {
                        this._setStatus('Timeframe switch returned no valid bars.', 'error');
                        return;
                    }
                    chart.bars = bars;
                    chart.timeframe = this.timeframe;
                    this._windowStart = d.window_start;
                    this._windowEnd = d.window_end;
                    chart.clearReplay();
                    if (chart.replayOrders) chart.replayOrders.clear();
                    if (this.selecting) {
                        // Switching timeframe before a start bar is picked:
                        // stay in select mode, show NO boundary, re-anchor banner.
                        chart.setReplayIndex(null);
                        chart.fitToScreen();
                        this._enterSelectMode();
                    } else {
                        this.revealedIndex = Math.max(0, Math.min(d.index - d.window_start, bars.length - 1));
                        chart.setReplayIndex(this.revealedIndex);
                        // fitToScreen() re-anchors the view to the END of the
                        // window (bars.length-1) and would otherwise shove the
                        // playhead off-screen-left — leaving ONLY future bars
                        // visible and the 0.82-alpha cutoff mask painting the
                        // ENTIRE plot, which reads as "candles faded/dark".
                        // So fit FIRST, then pin the playhead at screen centre
                        // (same pattern as selectStart).
                        chart.fitToScreen();
                        chart.setCenterBar(this.revealedIndex);
                    }
                }
                this._setDateBounds(bars, d.data_start, d.data_end, d.store_start, d.store_end);
                this._syncHeaderToSession();
                if (d.state) this._updateState(d.state, d.snapshot);
                this._persistReplay();
                this._setStatus(`Timeframe switched to ${this.timeframe}. Session preserved.`, 'ok');
            })
            .catch(() => this._setStatus('Timeframe switch failed (backend offline).', 'error'));
        },

        importCsv() {
            const inp = $el('replay-csv-input');
            if (!inp || !inp.files || !inp.files.length) { this._setStatus('Pick a CSV file first.', 'error'); return; }
            const file = inp.files[0];
            const symbol = (this.symbol || 'IMPORTED').toUpperCase();
            const initBalance = parseFloat(($el('replay-initial-balance') ? $el('replay-initial-balance').value : '10000') || '10000');
            const btn = $el('replay-import-btn');
            if (btn) { btn.textContent = '⏳ Importing…'; btn.disabled = true; }
            const fd = new FormData();
            fd.append('file', file);
            fd.append('symbol', symbol);
            fd.append('initial_balance', String(initBalance));
            fd.append('volume', String(this.orderVolume));
            fd.append('pipeline_enabled', String(this.pipelineEnabled));
            fd.append('fill_mode', $el('replay-fillmode') ? $el('replay-fillmode').value : 'intrabar');
            fd.append('spread_points', $el('replay-spread') ? $el('replay-spread').value : '0');
            fd.append('commission_per_lot_usd', $el('replay-commission') ? $el('replay-commission').value : '0');
            fd.append('apply_commission_on', $el('replay-apply-commission-on') ? $el('replay-apply-commission-on').value : 'both');
            fd.append('swap_long_points', $el('replay-swap-long') ? $el('replay-swap-long').value : '0');
            fd.append('swap_short_points', $el('replay-swap-short') ? $el('replay-swap-short').value : '0');
            fd.append('leverage', $el('replay-leverage') ? $el('replay-leverage').value : '100');
            fd.append('margin_per_lot', $el('replay-margin-per-lot') ? $el('replay-margin-per-lot').value : '0');
            fetch(`${API}/replay/import`, { method: 'POST', body: fd })
                .then(r => r.json())
                .then(d => {
                    if (btn) { btn.textContent = '📥 Import CSV…'; btn.disabled = false; }
                    if (d.status !== 'success') { alert(d.message || 'Import failed.'); this._setStatus('CSV import failed.', 'error'); return; }
                    this._setStatus(`CSV imported: ${d.total_bars} bars (${d.symbol}, ${d.source}).`, 'ok');
                    this._applyReplayStart(d, initBalance);
                })
                .catch(() => {
                    if (btn) { btn.textContent = '📥 Import CSV…'; btn.disabled = false; }
                    this._setStatus('CSV import failed (backend offline).', 'error');
                });
        },

        // ---- orders (MT5-style with TP/SL) --------------------------------
        placeOrder(side) {
            if (!this.sessionId) return;
            // Read volume from Trading Panel if available, else use stored default
            const lotEl = $el('ticket-lots');
            const vol = lotEl ? (parseFloat(lotEl.value) || this.orderVolume) : this.orderVolume;
            const tp = this.tpPips;
            const sl = this.slPips;

            fetch(`${API}/replay/order`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    session_id: this.sessionId,
                    side: side,
                    volume: vol,
                    tp_pips: tp,
                    sl_pips: sl,
                }),
            })
            .then(r => r.json())
            .then(d => {
                if (d.status === 'success') {
                    const label = (side === 'BUY' ? 'BUY' : 'SELL') + ' #' + d.ticket + ' @ ' + Number(d.entry_price).toFixed(5);
                    this._setStatus(label, 'ok');

                    // Render MT5-style order lines on chart
                    const chart = this.getChart();
                    if (chart && chart.addReplayOrder) {
                        chart.addReplayOrder(
                            d.ticket, side, d.entry_price,
                            d.tp_price || null, d.sl_price || null,
                            vol
                        );
                    }
                    this._refreshState();
                } else if (d.status === 'rejected') {
                    const fillAt = d.would_fill_at ? ' @ ' + Number(d.would_fill_at).toFixed(5) : '';
                    this._setStatus('Gate BLOCKED: ' + d.message + fillAt + ' (would have been entered — logged to protection ledger)', 'error');
                    this._refreshState();
                } else {
                    this._setStatus(d.message || 'Order failed.', 'error');
                }
            });
        },

        closeAll() {
            if (!this.sessionId) return;
            fetch(`${API}/replay/close_all?session_id=${this.sessionId}`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.state) {
                        this._updateState(d.state, null);
                        // Close all lines on chart
                        const chart = this.getChart();
                        if (chart && chart.replayOrders && chart.closeReplayOrder) {
                            const currentPrice = d.state.current_price || 0;
                            chart.replayOrders.forEach((order, ticket) => {
                                if (!order.closed) {
                                    chart.closeReplayOrder(ticket, currentPrice);
                                }
                            });
                        }
                    }
                })
                .catch(() => this._setStatus('Close failed (backend offline).', 'error'));
        },

        // Callback fired by chart when user drags a TP/SL line
        onOrderLineUpdate(ticket, { tp, sl }) {
            if (!this.sessionId) return;
            fetch(`${API}/replay/tp_sl`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    session_id: this.sessionId,
                    ticket: ticket,
                    tp_price: tp,
                    sl_price: sl,
                }),
            })
            .then(r => r.json())
            .then(d => { if (d.status === 'success') { /* lines already updated in chart */ } });
        },

        togglePipeline() {
            this.pipelineEnabled = !this.pipelineEnabled;
            const t = $el('replay-pipeline-btn');
            if (t) {
                t.classList.toggle('active', this.pipelineEnabled);
                t.textContent = 'TrustLedger ' + (this.pipelineEnabled ? 'ON' : 'OFF');
            }
            if (this.sessionId) {
                fetch(`${API}/replay/toggle_pipeline`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ session_id: this.sessionId, enabled: this.pipelineEnabled }),
                });
            }
        },

        togglePipelineDock() {
            const dock = $el('replay-pipeline-dock');
            if (!dock) return;
            dock.style.display = (dock.style.display === 'none') ? 'flex' : 'none';
            dock.setAttribute('data-open', dock.style.display === 'flex' ? 'true' : 'false');
        },

        // ---- pipeline dock: live telemetry + protection ledger -------------
        _renderPipelineDock(state) {
            const dock = $el('replay-pipeline-dock');
            if (!dock || dock.style.display === 'none') return;
            const snap = state || {};

            // Header telemetry
            const gate = snap.gate_approved;
            const gp = $el('rpd-gate');
            if (gp) {
                gp.textContent = gate === false ? 'GATE BLOCKED' : 'GATE OPEN';
                gp.className = 'rpd-badge ' + (gate === false ? 'b-block' : 'b-open');
            }
            $el('rpd-regime') && ($el('rpd-regime').textContent = (snap.regime || '--').toUpperCase());
            $el('rpd-u') && ($el('rpd-u').textContent = 'u=' + (snap.epistemic_u === null || snap.epistemic_u === undefined ? '--' : Number(snap.epistemic_u).toFixed(3)));
            $el('rpd-mt') && ($el('rpd-mt').textContent = 'M_t=' + (snap.m_t === null || snap.m_t === undefined ? '--' : Number(snap.m_t).toFixed(3)));

            // Protection ledger summary
            const bs = snap.blocked_summary || {};
            $el('rpd-blocked') && ($el('rpd-blocked').textContent = (bs.blocked_count || 0) + ' blocked');
            $el('rpd-avoided') && ($el('rpd-avoided').textContent = 'Avoided −$' + Number(bs.avoided_loss || 0).toFixed(2));

            // Live radar
            this._drawDockRadar(snap);

            // Ledger table
            const body = $el('rpd-ledger-body');
            if (body) {
                const ledger = snap.blocked_ledger || [];
                this._renderBlockedLedger(ledger, body);
            }
        },

        _renderBlockedLedger(ledger, bodyEl) {
            const body = bodyEl || $el('rpd-ledger-body');
            if (!body) return;
            const ledgerArr = ledger || [];
            if (!ledgerArr.length) {
                body.innerHTML = '<tr class="rpd-empty"><td colspan="9">No gate interventions yet — place an order while GATE BLOCKED to log a counterfactual.</td></tr>';
            } else {
                body.innerHTML = ledgerArr.slice().reverse().map(e => {
                    const wp = Number(e.would_have_pnl || 0);
                    const wpCls = wp >= 0 ? 'rpd-wp-pos' : 'rpd-wp-neg';
                    const avoided = Number(e.avoided_loss || 0);
                    const avoidCls = avoided > 0 ? 'rpd-avoid' : 'rpd-foregone';
                    const avoidTxt = avoided > 0 ? '$' + avoided.toFixed(2) + ' saved' : (wp > 0 ? 'foregone' : '');
                    const sideCls = e.side === 'BUY' ? 'q-green' : 'q-red';
                    return `<tr>
                        <td>${(e.blocked_at || '-').substring(5, 16)}</td>
                        <td class="${sideCls}">${e.side}</td>
                        <td>${e.size}</td>
                        <td>${e.entry_price ? Number(e.entry_price).toFixed(5) : '-'}</td>
                        <td>${e.exit_price ? Number(e.exit_price).toFixed(5) : '-'}</td>
                        <td>${(e.exit_time || '-').substring(5, 16)}</td>
                        <td>${e.exit_reason || '-'}</td>
                        <td class="${wpCls}">${wp >= 0 ? '+' : ''}${wp.toFixed(2)}</td>
                        <td class="${avoidCls}">${avoidTxt || '-'}</td>
                    </tr>`;
                }).join('');
            }
        },

        _drawDockRadar(snap) {
            const canvas = $el('rpd-radar');
            if (!canvas) return;
            const dpr = window.devicePixelRatio || 1;
            const w = 150, h = 150;
            canvas.width = w * dpr; canvas.height = h * dpr;
            const ctx = canvas.getContext('2d');
            ctx.scale(dpr, dpr);
            ctx.clearRect(0, 0, w, h);

            const u = snap.epistemic_u !== null && snap.epistemic_u !== undefined ? Math.max(0, Math.min(1, snap.epistemic_u)) : 0;
            const m = snap.m_t !== null && snap.m_t !== undefined ? Math.max(0, Math.min(1, snap.m_t)) : 0;
            const gate = snap.gate_approved !== false ? 1 : 0;

            // Three live axes: epistemic uncertainty (1-u), M_t, gate
            const axes = [
                { label: 'M_t', value: m, color: '#3b82f6' },
                { label: '1−u', value: 1 - u, color: '#10b981' },
                { label: 'GATE', value: gate, color: gate ? '#10b981' : '#f43f5e' },
            ];
            const cx = w / 2, cy = h / 2, R = Math.min(w, h) / 2 - 18;
            const n = axes.length;

            // Grid rings
            ctx.strokeStyle = 'rgba(120,123,134,0.2)';
            ctx.lineWidth = 1;
            for (let r = 0.25; r <= 1.0; r += 0.25) {
                ctx.beginPath();
                for (let i = 0; i <= n; i++) {
                    const a = (i % n) / n * Math.PI * 2 - Math.PI / 2;
                    const x = cx + Math.cos(a) * R * r;
                    const y = cy + Math.sin(a) * R * r;
                    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
                }
                ctx.stroke();
            }
            // Axis spokes
            axes.forEach((ax, i) => {
                const a = i / n * Math.PI * 2 - Math.PI / 2;
                ctx.beginPath();
                ctx.moveTo(cx, cy);
                ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
                ctx.stroke();
                ctx.fillStyle = 'rgba(232,234,239,0.7)';
                ctx.font = '9px monospace';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.fillText(ax.label, cx + Math.cos(a) * (R + 12), cy + Math.sin(a) * (R + 12));
            });
            // Data polygon
            ctx.beginPath();
            axes.forEach((ax, i) => {
                const a = i / n * Math.PI * 2 - Math.PI / 2;
                const x = cx + Math.cos(a) * R * ax.value;
                const y = cy + Math.sin(a) * R * ax.value;
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            });
            ctx.closePath();
            const gateColor = gate ? 'rgba(78,205,196,' : 'rgba(242,54,69,';
            ctx.fillStyle = gateColor + '0.25)';
            ctx.fill();
            ctx.strokeStyle = gateColor + '0.9)';
            ctx.lineWidth = 2;
            ctx.stroke();
        },

        comparePipeline() {
            if (!this.sessionId) return;
            this._setStatus('Running pipeline ON vs OFF on same bars…', 'info');
            fetch(`${API}/replay/compare_pipeline`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: this.sessionId }),
            })
            .then(r => r.json())
            .then(d => {
                if (d.status !== 'success') { this._setStatus(d.message || 'Compare failed.', 'error'); return; }
                const cmp = $el('rpd-compare');
                if (cmp) cmp.style.display = 'flex';
                const onCurve = d.on && d.on.equity_curve ? d.on.equity_curve : [];
                const offCurve = d.off && d.off.equity_curve ? d.off.equity_curve : [];
                const ib = d.on && d.on.initial_balance ? d.on.initial_balance : 10000;
                this._drawCompareCurve('rpd-on-canvas', onCurve, ib);
                this._drawCompareCurve('rpd-off-canvas', offCurve, ib);
                const cmpData = d.comparison || {};
                const dp = $el('rpd-delta');
                if (dp) {
                    const imp = Number(cmpData.pnl_improvement || 0);
                    $el('rpd-delta') && ($el('rpd-delta').querySelector('strong').textContent = (imp >= 0 ? '+' : '') + '$' + Number(imp).toFixed(2));
                    $el('rpd-delta-dd') && ($el('rpd-delta-dd').textContent = (Number(cmpData.drawdown_reduction || 0) >= 0 ? '−' : '+') + Math.abs(Number(cmpData.drawdown_reduction || 0)).toFixed(2) + '%');
                }
                const bs = (d.on && d.on.blocked_summary) || d.blocked_summary || {};
                const bsLed = (d.on && d.on.blocked_ledger) || d.blocked_ledger || [];
                this._renderBlockedLedger(bsLed);
                this._setStatus(`Compare done — pipeline saved $${Number(bs.avoided_loss || 0).toFixed(2)} across ${bs.blocked_count || 0} blocked orders.`, 'ok');
            })
            .catch(() => this._setStatus('Compare failed (backend offline).', 'error'));
        },

        _drawCompareCurve(canvasId, data, initialBalance) {
            const canvas = $el(canvasId);
            if (!canvas) return;
            const dpr = window.devicePixelRatio || 1;
            const w = canvas.clientWidth || 240;
            const h = canvas.clientHeight || 72;
            canvas.width = w * dpr; canvas.height = h * dpr;
            const ctx = canvas.getContext('2d');
            ctx.scale(dpr, dpr);
            ctx.clearRect(0, 0, w, h);
            if (!data || data.length < 2) {
                ctx.fillStyle = 'rgba(232,234,239,0.4)';
                ctx.font = '9px monospace';
                ctx.fillText('n/a', 8, h / 2 + 3);
                return;
            }
            const min = Math.min(...data), max = Math.max(...data);
            const range = (max - min) || 1;
            const pad = 6;
            ctx.beginPath();
            for (let i = 0; i < data.length; i++) {
                const x = pad + (i / (data.length - 1)) * (w - 2 * pad);
                const y = pad + (1 - (data[i] - min) / range) * (h - 2 * pad);
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            }
            ctx.strokeStyle = data[data.length - 1] >= initialBalance ? '#10b981' : '#f43f5e';
            ctx.lineWidth = 1.5;
            ctx.stroke();
        },

        setOrderVolume(vol) {
            const v = parseFloat(vol);
            if (!isNaN(v) && v > 0) this.orderVolume = v;
        },

        // ---- state / status UI --------------------------------------------
        _updateState(state, snapshot) {
            const barIdx = state.bar_index !== undefined ? state.bar_index : 0;
            const total = state.total_bars || this.totalBars;

            $el('replay-bar-counter') && ($el('replay-bar-counter').textContent = 'Bar ' + (barIdx + 1) + ' / ' + total);
            $el('replay-equity') && ($el('replay-equity').textContent = '$' + Number(state.equity || 0).toFixed(2));
            $el('replay-positions') && ($el('replay-positions').textContent = 'Pos ' + (state.open_positions || 0));

            // Progress bar
            const pf = $el('replay-progress-fill');
            if (pf && total > 0) {
                pf.style.width = Math.round((barIdx / total) * 100) + '%';
            }

            // Date in control bar
            if (state.current_timestamp) {
                const ts = String(state.current_timestamp).substring(0, 16).replace('T', ' ');
                $el('replay-bar-counter') && ($el('replay-bar-counter').textContent = 'Bar ' + (barIdx + 1) + '/' + total + '  ' + ts);
            }

            const snap = snapshot || {};
            // Single source of truth: regime / u / M_t always come from the
            // backend state. Until a value is computed it is null and the UI
            // shows "--" — never a fake 0.000 placeholder (BUILD_PLAN #5).
            const regimeVal = snap.regime !== undefined ? snap.regime
                            : (state.regime !== undefined ? state.regime : null);
            const regime = regimeVal ? String(regimeVal).toUpperCase() : '--';
            const rg = $el('replay-regime');
            if (rg) {
                rg.textContent = regime;
                rg.className = 'replay-badge ' + ((regimeVal === 'trending') ? 'b-trend'
                    : (regimeVal === 'high_volatility') ? 'b-vol' : 'b-range');
            }

            const uVal = snap.epistemic_u !== undefined ? snap.epistemic_u
                       : (state.epistemic_u !== undefined ? state.epistemic_u : null);
            $el('replay-unc') && ($el('replay-unc').textContent = 'u=' + (uVal === null ? '--' : Number(uVal).toFixed(3)));

            // Repoint the top-right header regime meter at the replay bar's
            // EDL regime (and u) so it follows the session instead of the live
            // market. Falls back to the live meter once replay ends.
            if (regimeVal && window.updateRegimeDisplay) {
                window.updateRegimeDisplay(regimeVal, uVal);
            }

            const mtVal = snap.m_t !== undefined ? snap.m_t
                        : (state.m_t !== undefined ? state.m_t : null);
            $el('replay-mt') && ($el('replay-mt').textContent = 'M_t=' + (mtVal === null ? '--' : Number(mtVal).toFixed(3)));

            const gate = snap.gate_approved !== undefined ? snap.gate_approved : state.gate_approved;
            const gp = $el('replay-gate');
            if (gp) {
                gp.textContent = gate === false ? 'GATE BLOCKED' : 'GATE OPEN';
                gp.className = 'replay-badge ' + (gate === false ? 'b-block' : 'b-open');
            }

            // Live pipeline dock (telemetry + protection ledger)
            this._renderPipelineDock(state);

            // Cache the latest pipeline state so the patent inspectors can
            // repoint at the live replay bar (regime / u / M_t / gate).
            this.lastPipelineState = {
                regime: regimeVal,
                epistemic_u: uVal,
                m_t: mtVal,
                gate_approved: gate,
                blocked_ledger: state.blocked_ledger,
                blocked_summary: state.blocked_summary,
            };
        },

        _refreshState() {
            if (!this.sessionId) return;
            fetch(`${API}/replay/state?session_id=${this.sessionId}`)
                .then(r => r.json())
                .then(d => { if (d.state) this._updateState(d.state, null); });
        },

        _setStatus(msg, kind) {
            const s = $el('replay-status');
            if (!s) return;
            s.textContent = msg;
            s.className = 'replay-status ' + (kind || 'info');
        },

        _showCompleteToast() {
            const chart = this.getChart();
            const container = chart && chart.canvas ? chart.canvas.parentElement : null;
            if (!container) return;
            const toast = document.createElement('div');
            toast.className = 'replay-complete-toast';
            toast.textContent = '✓ Replay Complete';
            container.appendChild(toast);
            setTimeout(() => toast.remove(), 3600);
        },

        // ==================================================================
        // ALGO MODE (QuantConnect-style custom strategy backtest)
        // ==================================================================
        startAlgo() {
            this.mode = 'algo';
            this.symbol = $el('replay-algo-symbol') ? $el('replay-algo-symbol').value : 'EURUSD.m';
        },

        runAlgoBacktest() {
            const btn = $el('replay-algo-run');
            if (btn) { btn.textContent = 'Running...'; btn.disabled = true; }

            const strategyEl = $el('replay-algo-strategy');
            const strategy = strategyEl ? strategyEl.value : 'SMA Crossover';
            const customCodeEl = $el('replay-custom-code');
            const customCode = customCodeEl ? customCodeEl.value : '';
            const pipelineEl = $el('replay-algo-pipeline');
            const compareEl = $el('replay-algo-compare');
            const balEl = $el('replay-algo-balance');
            const tfEl = $el('replay-algo-timeframe');

            const payload = {
                symbol: $el('replay-algo-symbol').value,
                count: parseInt($el('replay-algo-count').value, 10) || 2000,
                timeframe: tfEl ? tfEl.value : '1m',
                fast_period: parseInt(($el('replay-algo-fast') || {value: '10'}).value, 10) || 10,
                slow_period: parseInt(($el('replay-algo-slow') || {value: '30'}).value, 10) || 30,
                take_profit_pips: parseFloat(($el('replay-algo-tp') || {value: '50'}).value) || 50,
                stop_loss_pips: parseFloat(($el('replay-algo-sl') || {value: '30'}).value) || 30,
                volume: parseFloat(($el('replay-algo-vol') || {value: '0.01'}).value) || 0.01,
                initial_balance: balEl ? (parseFloat(balEl.value) || 10000) : 10000,
                use_pipeline: pipelineEl ? pipelineEl.checked : true,
                strategy_name: strategy,
                custom_code: customCode,
            };

            const isCompare = compareEl && compareEl.checked;

            const endpoint = isCompare ? `${API}/backtest/compare` : `${API}/backtest/algo`;

            fetch(endpoint, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            })
            .then(r => r.json())
            .then(d => {
                if (btn) { btn.textContent = '▶ Run Backtest'; btn.disabled = false; }
                if (d.status !== 'success') { alert(d.message || 'Backtest failed.'); return; }
                this.closeReplayMenu();
                if (isCompare) {
                    this._renderCompareResults(d.result);
                } else {
                    this._renderAlgoResults(d.result);
                }
            })
            .catch(err => {
                if (btn) { btn.textContent = '▶ Run Backtest'; btn.disabled = false; }
                console.error('Backtest error:', err);
                alert('Algo backtest backend offline.');
            });
        },

        _renderAlgoResults(r) {
            const panel = $el('replay-algo-results-panel');
            if (!panel) return;
            panel.style.display = 'block';

            const pnl = Number(r.total_pnl || 0);
            const pnlCls = pnl >= 0 ? 'q-green' : 'q-red';
            const fmt2 = v => Number(v || 0).toFixed(2);
            const fmt4 = v => Number(v || 0).toFixed(4);

            $el('q-symbol') && ($el('q-symbol').textContent = r.symbol || '-');
            $el('q-pnl') && ($el('q-pnl').textContent = '$' + fmt2(pnl));
            $el('q-pnl') && ($el('q-pnl').className = 'q-kpi ' + pnlCls);
            $el('q-balance') && ($el('q-balance').textContent = '$' + fmt2(r.final_balance || r.initial_balance));
            $el('q-trades') && ($el('q-trades').textContent = r.total_trades || 0);
            $el('q-winrate') && ($el('q-winrate').textContent = ((r.win_rate || 0) * 100).toFixed(1) + '%');
            $el('q-sharpe') && ($el('q-sharpe').textContent = fmt4(r.sharpe_ratio || 0));
            $el('q-sortino') && ($el('q-sortino').textContent = fmt4(r.sortino_ratio || 0));
            $el('q-calmar') && ($el('q-calmar').textContent = fmt4(r.calmar_ratio || 0));
            $el('q-cagr') && ($el('q-cagr').textContent = fmt2(r.cagr || 0) + '%');
            $el('q-drawdown') && ($el('q-drawdown').textContent = fmt2(r.max_drawdown_pct || 0) + '%');
            $el('q-pf') && ($el('q-pf').textContent = fmt4(r.profit_factor || 0));
            $el('q-holdtime') && ($el('q-holdtime').textContent = fmt2(r.avg_hold_bars || 0));
            $el('q-recovery') && ($el('q-recovery').textContent = (r.recovery_bars || 0) + ' bars');

            // Equity curve canvas
            const eq = r.equity_curve || [];
            const eqCanvas = $el('q-equity-canvas');
            if (eqCanvas && eq.length) this._drawEquityCurve(eqCanvas, eq, r.initial_balance);

            // Drawdown canvas
            const ddCanvas = $el('q-drawdown-canvas');
            if (ddCanvas && eq.length) this._drawDrawdown(ddCanvas, eq);

            // Monthly returns heatmap
            const monthly = r.monthly_returns || {};
            if (Object.keys(monthly).length > 0) {
                this._renderMonthlyReturns(monthly);
            }

            // Trade table
            this._renderTradeTable(r.trades || []);
        },

        _renderTradeTable(trades) {
            const body = $el('q-trades-body');
            if (!body) return;
            if (!trades.length) {
                body.innerHTML = '<tr><td colspan="8" style="opacity:0.5;text-align:center;">No trades executed.</td></tr>';
                return;
            }
            const fmt5 = v => Number(v || 0).toFixed(5);
            const fmt2 = v => Number(v || 0).toFixed(2);
            body.innerHTML = trades.map(t => {
                const pnlCls = (t.pnl || 0) >= 0 ? 'q-green' : 'q-red';
                const holdBars = (t.exit_bar_idx !== null && t.exit_bar_idx !== undefined && t.entry_bar_idx !== undefined)
                    ? (t.exit_bar_idx - t.entry_bar_idx) : '-';
                return `<tr>
                    <td class="${t.side === 'BUY' ? 'q-green' : 'q-red'}">${t.side}</td>
                    <td>${(t.entry_time || '-').substring(0, 16)}</td>
                    <td>${fmt5(t.entry_price)}</td>
                    <td>${t.exit_price ? fmt5(t.exit_price) : '-'}</td>
                    <td>${holdBars}</td>
                    <td class="${pnlCls}">${fmt2(t.pnl)}</td>
                    <td>${t.exit_reason || '-'}</td>
                    <td>${t.regime_at_entry || '-'}</td>
                </tr>`;
            }).join('');
        },

        _drawEquityCurve(canvas, data, initialBalance) {
            const dpr = window.devicePixelRatio || 1;
            const w = canvas.clientWidth || 480;
            const h = canvas.clientHeight || 150;
            canvas.width = w * dpr;
            canvas.height = h * dpr;
            const ctx = canvas.getContext('2d');
            ctx.scale(dpr, dpr);
            ctx.clearRect(0, 0, w, h);
            if (data.length < 2) return;

            const min = Math.min(...data);
            const max = Math.max(...data);
            const range = (max - min) || 1;
            const pad = 8;

            // Zero line (initial balance)
            const zeroY = pad + (1 - (initialBalance - min) / range) * (h - 2 * pad);
            ctx.strokeStyle = 'rgba(120,123,134,0.3)';
            ctx.lineWidth = 1;
            ctx.setLineDash([4, 4]);
            ctx.beginPath();
            ctx.moveTo(pad, zeroY);
            ctx.lineTo(w - pad, zeroY);
            ctx.stroke();
            ctx.setLineDash([]);

            // Gradient fill
            const gradient = ctx.createLinearGradient(0, pad, 0, h - pad);
            gradient.addColorStop(0, 'rgba(8,153,129,0.3)');
            gradient.addColorStop(1, 'rgba(8,153,129,0.02)');

            ctx.beginPath();
            for (let i = 0; i < data.length; i++) {
                const x = pad + (i / (data.length - 1)) * (w - 2 * pad);
                const y = pad + (1 - (data[i] - min) / range) * (h - 2 * pad);
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            }
            const lastX = pad + (w - 2 * pad);
            const lastY = h - pad;
            ctx.lineTo(lastX, h - pad);
            ctx.lineTo(pad, h - pad);
            ctx.closePath();
            ctx.fillStyle = gradient;
            ctx.fill();

            // Line
            ctx.beginPath();
            for (let i = 0; i < data.length; i++) {
                const x = pad + (i / (data.length - 1)) * (w - 2 * pad);
                const y = pad + (1 - (data[i] - min) / range) * (h - 2 * pad);
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            }
            ctx.strokeStyle = data[data.length - 1] >= initialBalance ? '#089981' : '#f23645';
            ctx.lineWidth = 2;
            ctx.stroke();
        },

        _drawDrawdown(canvas, equity) {
            const dpr = window.devicePixelRatio || 1;
            const w = canvas.clientWidth || 480;
            const h = canvas.clientHeight || 80;
            canvas.width = w * dpr;
            canvas.height = h * dpr;
            const ctx = canvas.getContext('2d');
            ctx.scale(dpr, dpr);
            ctx.clearRect(0, 0, w, h);
            if (equity.length < 2) return;

            // Compute drawdown series
            let peak = equity[0];
            const dd = equity.map(v => {
                if (v > peak) peak = v;
                return peak > 0 ? (peak - v) / peak : 0;
            });
            const maxDd = Math.max(...dd);
            const pad = 4;

            const gradient = ctx.createLinearGradient(0, pad, 0, h - pad);
            gradient.addColorStop(0, 'rgba(242,54,69,0.5)');
            gradient.addColorStop(1, 'rgba(242,54,69,0.05)');

            ctx.beginPath();
            ctx.moveTo(pad, h - pad);
            for (let i = 0; i < dd.length; i++) {
                const x = pad + (i / (dd.length - 1)) * (w - 2 * pad);
                const y = pad + (dd[i] / (maxDd || 0.01)) * (h - 2 * pad);
                ctx.lineTo(x, y);
            }
            ctx.lineTo(w - pad, h - pad);
            ctx.closePath();
            ctx.fillStyle = gradient;
            ctx.fill();
        },

        _renderMonthlyReturns(monthly) {
            const section = $el('q-monthly-section');
            const container = $el('q-monthly-grid-container');
            if (!container) return;

            // Parse keys and group by year
            const byYear = {};
            Object.entries(monthly).forEach(([key, val]) => {
                const [yr, mo] = key.split('-');
                if (!byYear[yr]) byYear[yr] = {};
                byYear[yr][mo] = val;
            });

            const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
            let html = '<table class="q-monthly-grid"><thead><tr><th>Year</th>';
            months.forEach(m => html += `<th>${m}</th>`);
            html += '<th>Total</th></tr></thead><tbody>';

            Object.keys(byYear).sort().forEach(yr => {
                html += `<tr><td class="q-month-year">${yr}</td>`;
                let yearTotal = 0;
                for (let m = 1; m <= 12; m++) {
                    const mo = String(m).padStart(2, '0');
                    const val = byYear[yr][mo];
                    if (val !== undefined) {
                        yearTotal += val;
                        const cls = val > 0 ? 'q-month-pos' : (val < 0 ? 'q-month-neg' : 'q-month-flat');
                        html += `<td class="${cls}">${val >= 0 ? '+' : ''}${val.toFixed(0)}</td>`;
                    } else {
                        html += '<td class="q-month-flat">-</td>';
                    }
                }
                const totalCls = yearTotal > 0 ? 'q-month-pos' : (yearTotal < 0 ? 'q-month-neg' : 'q-month-flat');
                html += `<td class="${totalCls} q-month-year">${yearTotal >= 0 ? '+' : ''}${yearTotal.toFixed(0)}</td></tr>`;
            });

            html += '</tbody></table>';
            container.innerHTML = html;
            if (section) section.style.display = 'block';
        },

        _renderCompareResults(r) {
            const panel = $el('replay-algo-results-panel');
            if (!panel) return;
            panel.style.display = 'block';

            const tl = r.trustledger || {};
            const std = r.standard || {};
            const bah = r.buy_and_hold || {};
            const cmp = r.comparison || {};

            // Render TL results as primary
            this._renderAlgoResults(tl);

            // Show compare panel
            const cp = $el('q-compare-panel');
            if (cp) cp.style.display = 'flex';

            // TL equity curve
            const tlCanvas = $el('q-tl-canvas');
            if (tlCanvas && tl.equity_curve) {
                this._drawEquityCurve(tlCanvas, tl.equity_curve, tl.initial_balance);
            }

            // STD equity curve
            const stdCanvas = $el('q-std-canvas');
            if (stdCanvas && std.equity_curve) {
                this._drawEquityCurve(stdCanvas, std.equity_curve, std.initial_balance);
            }

            // Delta badges
            $el('q-delta-sharpe') && ($el('q-delta-sharpe').textContent = (cmp.sharpe_improvement || 0) >= 0
                ? '+' + Number(cmp.sharpe_improvement || 0).toFixed(3) : Number(cmp.sharpe_improvement || 0).toFixed(3));
            $el('q-delta-dd') && ($el('q-delta-dd').textContent = (cmp.drawdown_reduction || 0) >= 0
                ? '-' + Math.abs(Number(cmp.drawdown_reduction || 0)).toFixed(2) + '%' : '+' + Math.abs(Number(cmp.drawdown_reduction || 0)).toFixed(2) + '%');
            $el('q-delta-pnl') && ($el('q-delta-pnl').textContent = (cmp.pnl_improvement || 0) >= 0
                ? '+$' + Number(cmp.pnl_improvement || 0).toFixed(2) : '-$' + Math.abs(Number(cmp.pnl_improvement || 0)).toFixed(2));
        },

        closeAlgoResults() {
            const panel = $el('replay-algo-results-panel');
            if (panel) panel.style.display = 'none';
        },

        // ==================================================================
        // EXIT / JUMP TO LIVE
        // ==================================================================
        jumpToLive() {
            this.isTesterVisual = false;
            const chart = this.getChart();
            if (chart) {
                chart.clearReplay();
                if (chart.replayOrders) chart.replayOrders.clear();
                chart.bars = [];
                chart.fetchHistoricalData();
            }
            this._cleanupSession();
            this._hideControlBar();
            this._hideBacktestBadge();
            if (window.TradingSessionContext) window.TradingSessionContext.exitBacktest();
            // Restore live WebSocket feed
            if (window.initLiveWebSocket) {
                setTimeout(() => window.initLiveWebSocket(), 300);
            }
        },

        exitReplay() {
            this.isTesterVisual = false;
            const chart = this.getChart();
            if (chart) {
                chart.clearReplay();
                if (chart.replayOrders) chart.replayOrders.clear();
                chart.bars = [];
                chart.fetchHistoricalData();
            }
            this._cleanupSession();
            this._hideControlBar();
            this._hideBacktestBadge();
            if (window.TradingSessionContext) window.TradingSessionContext.exitBacktest();
            // Restore live WebSocket feed
            if (window.initLiveWebSocket) {
                setTimeout(() => window.initLiveWebSocket(), 300);
            }
        },

        _cleanupSession() {
            this._clearTimer();
            const banner = document.getElementById('replay-select-banner');
            if (banner) banner.remove();
            if (this.sessionId) {
                fetch(`${API}/replay?session_id=${this.sessionId}`, { method: 'DELETE' }).catch(() => {});
            }
            this.sessionId = null;
            this.revealedIndex = -1;
            this.playing = false;
            this.selecting = false;
            this._clearReplayPersistence();
        },

        init() {
            // Bind the top-bar replay button and keyboard shortcut (R).
            const btn = $el('hdr-replay-btn');
            if (btn) btn.addEventListener('click', () => this.openReplayMenu());
            document.addEventListener('keydown', (e) => {
                const tag = (e.target.tagName || '').toLowerCase();
                if (e.key === 'r' && tag !== 'input' && tag !== 'textarea' && tag !== 'select' && !e.ctrlKey && !e.metaKey) {
                    this.openReplayMenu();
                }
                // Space = toggle play during replay
                if (e.key === ' ' && this.sessionId && tag !== 'input' && tag !== 'textarea') {
                    e.preventDefault();
                    this.togglePlay();
                }
                // Enter in the Go-to-date field = jump (same as clicking Go).
                if (e.key === 'Enter' && tag === 'input' && e.target.id === 'replay-date-input') {
                    e.preventDefault();
                    this.jumpToDate();
                }
            });

            // Set up TP/SL drag callback from chart
            const chart = this.getChart();
            if (chart) {
                chart.onOrderLineUpdate = (ticket, data) => this.onOrderLineUpdate(ticket, data);
            }

            // Make replay control bar draggable
            this._initDrag();

            // Restore a persisted replay session (if any) AFTER the chart has
            // been created by initApp() — a setTimeout(0) here runs once the
            // whole DOMContentLoaded batch (including initApp) has finished.
            setTimeout(() => this._restoreReplay(), 0);
        },

        _initDrag() {
            const bar = $el('replay-control-bar');
            const handle = $el('replay-drag-handle');
            if (!bar || !handle) return;

            let isDragging = false, startX, startY, startLeft, startTop;

            const onMouseDown = (e) => {
                isDragging = true;
                bar.classList.add('dragging');
                handle.style.cursor = 'grabbing';
                const rect = bar.getBoundingClientRect();
                startX = e.clientX;
                startY = e.clientY;
                startLeft = rect.left;
                startTop = rect.top;
                bar.style.right = 'auto';
                bar.style.bottom = 'auto';
                bar.style.left = startLeft + 'px';
                bar.style.top = startTop + 'px';
                e.preventDefault();
            };

            const onMouseMove = (e) => {
                if (!isDragging) return;
                const dx = e.clientX - startX;
                const dy = e.clientY - startY;
                const newLeft = Math.max(0, Math.min(window.innerWidth - bar.offsetWidth, startLeft + dx));
                const newTop = Math.max(0, Math.min(window.innerHeight - bar.offsetHeight, startTop + dy));
                bar.style.left = newLeft + 'px';
                bar.style.top = newTop + 'px';

                // Move status strip to follow
                const strip = $el('replay-status-strip');
                if (strip) {
                    strip.style.position = 'absolute';
                    strip.style.left = newLeft + 'px';
                    strip.style.top = (newTop + bar.offsetHeight + 2) + 'px';
                    strip.style.right = 'auto';
                    strip.style.width = bar.offsetWidth + 'px';
                    strip.style.zIndex = '40';
                }
            };

            const onMouseUp = () => {
                if (!isDragging) return;
                isDragging = false;
                bar.classList.remove('dragging');
                handle.style.cursor = 'grab';
                try {
                    localStorage.setItem('replay_bar_pos', JSON.stringify({
                        left: bar.style.left, top: bar.style.top
                    }));
                } catch(_){}
            };

            handle.addEventListener('mousedown', onMouseDown);
            document.addEventListener('mousemove', onMouseMove);
            document.addEventListener('mouseup', onMouseUp);

            // Double-click handle to reset to default position
            handle.addEventListener('dblclick', () => {
                bar.style.right = '12px';
                bar.style.bottom = '42px';
                bar.style.left = '12px';
                bar.style.top = 'auto';
                const strip = $el('replay-status-strip');
                if (strip) {
                    strip.style.position = '';
                    strip.style.left = '';
                    strip.style.top = '';
                    strip.style.right = '';
                    strip.style.width = '';
                }
                try { localStorage.removeItem('replay_bar_pos'); } catch(_){}
            });

            // Restore saved position
            try {
                const saved = JSON.parse(localStorage.getItem('replay_bar_pos'));
                if (saved && saved.left && saved.top) {
                    bar.style.right = 'auto';
                    bar.style.bottom = 'auto';
                    bar.style.left = saved.left;
                    bar.style.top = saved.top;
                }
            } catch(_){}
        }
    };

    // Auto-init when DOM is ready.
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => {
            window.ReplayController.init();
            // Hook chart's onOrderLineUpdate after chart is likely initialized
            setTimeout(() => {
                const chart = window.orderFlowChartInstance;
                if (chart) {
                    chart.onOrderLineUpdate = (ticket, data) => window.ReplayController.onOrderLineUpdate(ticket, data);
                }
            }, 500);
        });
    } else {
        window.ReplayController.init();
    }
})();