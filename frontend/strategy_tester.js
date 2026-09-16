/* ==========================================================================
 * StrategyTester — MT5-Style Offline Strategy Tester (native TrustLedger)
 * Dockable bottom panel: Overview / Settings / Inputs / Results / Graph /
 * Trades / Journal.  Uses /api/v1/tester/* offline engine only.
 * Toggle: header button ⚡ or Ctrl+T.  No Python, no bridge.
 * ========================================================================== */
(function () {
  'use strict';
  const API = (window.location.origin.includes('8000') ? window.location.origin : 'http://localhost:8000') + '/api/v1/tester';
  const $ = id => document.getElementById(id);

  function fmt(n, d) { d = d == null ? 2 : d; if (n == null || isNaN(n)) return '—'; const v = Number(n); if (!isFinite(v)) return '—'; return v.toFixed(d); }
  function pct(n) { if (n == null) return '—'; return fmt(n, 2) + '%'; }

  window.StrategyTester = {
    open: false,
    running: false,
    activeTab: 'overview',
    strategies: [],
    catalog: null,
    lastResult: null,
    lastTrades: [],
    lastJournal: [],
    optimizeResults: null,

    init() {
      // Ctrl+T
      document.addEventListener('keydown', e => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 't') {
          e.preventDefault(); this.toggle();
        }
      });
      this.fetchStrategies();
      this.fetchCatalog();
    },

    toggle() {
      this.open = !this.open;
      const p = $('strategy-tester-panel');
      const btn = $('tester-toggle-btn');
      if (!p) return;
      if (this.open) {
        p.classList.remove('collapsed');
        p.setAttribute('aria-hidden', 'false');
        if (btn) btn.classList.add('active');
        // ensure workspace resizes
        setTimeout(() => window.dispatchEvent(new Event('resize')), 120);
      } else {
        p.classList.add('collapsed');
        p.setAttribute('aria-hidden', 'true');
        if (btn) btn.classList.remove('active');
      }
    },

    switchTab(tab) {
      this.activeTab = tab;
      document.querySelectorAll('.st-tab').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
      document.querySelectorAll('.st-tab-pane').forEach(p => p.classList.toggle('active', p.id === 'st-pane-' + tab));
      if (tab === 'graph' && this.lastResult) this.renderGraph();
      if (tab === 'results' && this.optimizeResults) this.renderOptimize();
    },

    quickAction(kind) {
      if (kind === 'single') { this.switchTab('settings'); }
      else if (kind === 'visual') { const c = $('st-visual'); if (c) c.checked = true; this.switchTab('settings'); }
      else if (kind === 'stress') { this.switchTab('settings'); const g = $('st-symbol'); if (g) g.focus(); }
      else if (kind === 'optimize') { this.switchTab('inputs'); setTimeout(() => this.runOptimize(), 200); }
    },

    // ------------------------------------------------------------------
    // ------------------------------------------------------------------
    fetchStrategies() {
      fetch(API + '/strategies').then(r => r.json()).then(d => {
        if (d && d.status === 'success' && d.strategies && d.strategies.length) {
          this.strategies = d.strategies;
          const sel = $('st-expert');
          if (!sel) return;
          const curVal = sel.value;
          sel.innerHTML = '';
          this.strategies.forEach(s => {
            const o = document.createElement('option');
            o.value = s.id; o.textContent = s.display_name;
            sel.appendChild(o);
          });
          if (curVal && Array.from(sel.options).some(o => o.value === curVal)) {
            sel.value = curVal;
          }
          this.onExpertChange();
        } else {
          this.ensureDefaultStrategies();
        }
      }).catch(() => {
        this.ensureDefaultStrategies();
      });
    },

    ensureDefaultStrategies() {
      const sel = $('st-expert');
      if (!sel) return;
      if (sel.options.length === 0) {
        const defaults = [
          {id: 'GoldSnap', display_name: 'Gold Snap Clean Room v1.0 (MQ5)'},
          {id: 'The_Gold_Reaper_MT5', display_name: 'The Gold Reaper MT5 (MQ5)'},
          {id: 'TopBottomEA', display_name: 'TopBottomEA (MQ5)'},
          {id: 'The_Gold_Reaper_v4_5_safe', display_name: 'The Gold Reaper v4.5 safe (EX5)'},
          {id: 'Apex_Gold_Algo_2_0', display_name: 'Apex Gold Algo 2.0 (EX5)'},
          {id: 'Lizard_EA_1_85_MQ5_Source_code__', display_name: 'Lizard EA 1.85 (MQ5)'},
          {id: 'Nexorion_Initium_Novum_EA_1_2', display_name: 'Nexorion Initium Novum EA 1.2 (EX5)'},
          {id: 'Piner_EA_fix', display_name: 'Piner EA Fix (EX5)'},
          {id: '3XComboAI_3_20', display_name: '3XComboAI 3.20 (EX5)'},
          {id: 'MovingAverageBreakout', display_name: 'Moving Average Breakout'}
        ];
        defaults.forEach(s => {
          const o = document.createElement('option');
          o.value = s.id; o.textContent = s.display_name;
          sel.appendChild(o);
        });
      }
      this.onExpertChange();
    },

    fetchCatalog() {
      fetch(API + '/data_catalog').then(r => r.json()).then(d => {
        if (d.status !== 'success') return;
        this.catalog = d;
        const cov = $('st-overview-coverage');
        if (cov && d.symbols) {
          const lines = d.symbols.map(s => `${s.symbol} ${s.timeframe}: ${s.bars.toLocaleString()} bars (${s.start} → ${s.end})`).join(' • ');
          cov.textContent = lines || '—';
          const src = $('st-overview-source');
          if (src) src.textContent = d.symbols.length + ' symbol(s) offline';
        }
        // populate symbol/timeframe selects if catalog has richer info
        const symSel = $('st-symbol');
        if (symSel && d.symbols && d.symbols.length) {
          const uniq = [...new Set(d.symbols.map(x => x.symbol))];
          // keep existing but ensure XAUUSD/EURUSD present
          if (!uniq.includes('XAUUSD')) uniq.unshift('XAUUSD');
          if (!uniq.includes('EURUSD') && !uniq.includes('EURUSD')) uniq.push('EURUSD');
        }
      }).catch(() => {});
    },

    onExpertChange() {
      const sel = $('st-expert');
      const id = sel ? sel.value : 'GoldSnap';
      const def = this.strategies.find(s => s.id === id) || null;
      const title = $('st-inputs-title');
      if (title) title.textContent = (def ? def.display_name : (sel && sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].text : id)) + ' — Inputs';
      this.renderInputs(def);
    },

    renderInputs(def) {
      const body = $('st-inputs-body');
      if (!body) return;
      body.innerHTML = '';
      const params = (def && def.params && def.params.length) ? def.params : [
        {name: 'Lots', label: 'Base Lots', default: 0.10, step: 0.01, opt_start: 0.05, opt_step: 0.05, opt_stop: 0.50, description: 'Trade volume in lots'},
        {name: 'StopLoss', label: 'Stop Loss ($/pts)', default: 50.0, step: 5.0, opt_start: 20.0, opt_step: 10.0, opt_stop: 100.0, description: 'Stop loss distance'},
        {name: 'TakeProfit', label: 'Take Profit ($/pts)', default: 100.0, step: 10.0, opt_start: 50.0, opt_step: 25.0, opt_stop: 200.0, description: 'Take profit distance'},
        {name: 'InpSpread', label: 'Spread ($/pts)', default: 0.35, step: 0.05, opt_start: 0.20, opt_step: 0.10, opt_stop: 1.0, description: 'Spread allowance'},
        {name: 'MagicNumber', label: 'Magic Number', default: 100001, step: 1, opt_start: 100001, opt_step: 1, opt_stop: 100010, description: 'EA identifier'}
      ];
      params.forEach(p => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td class="st-var"><span class="st-var-name">${p.name}</span><span class="st-var-desc">${p.description || ''}</span></td>
          <td><input type="number" class="st-input st-input--xs" data-param="${p.name}" data-role="value" value="${p.default}" step="${p.step || 1}"></td>
          <td><input type="number" class="st-input st-input--xs" data-param="${p.name}" data-role="start" value="${p.opt_start != null ? p.opt_start : p.default}" step="${p.step || 1}"></td>
          <td><input type="number" class="st-input st-input--xs" data-param="${p.name}" data-role="step" value="${p.opt_step != null ? p.opt_step : (p.step || 1)}" step="${p.step || 0.1}"></td>
          <td><input type="number" class="st-input st-input--xs" data-param="${p.name}" data-role="stop" value="${p.opt_stop != null ? p.opt_stop : (p.max != null ? p.max : p.default)}" step="${p.step || 1}"></td>
        `;
        body.appendChild(tr);
      });
    },

    resetInputs() { this.onExpertChange(); },

    getInputsPayload() {
      const out = {};
      document.querySelectorAll('#st-inputs-body input[data-role="value"]').forEach(inp => {
        const k = inp.dataset.param; const v = inp.value;
        if (v === '' || v == null) return;
        const n = Number(v);
        out[k] = isNaN(n) ? v : n;
      });
      return out;
    },

    buildOptimizeGrid() {
      const grid = {};
      const def = this.strategies.find(s => s.id === ($('st-expert') ? $('st-expert').value : 'GoldSnap'));
      if (!def) return grid;
      // use first 3 params with distinct start/stop/step
      let count = 0;
      document.querySelectorAll('#st-inputs-body tr').forEach(tr => {
        if (count >= 3) return;
        const name = tr.querySelector('input[data-role="value"]').dataset.param;
        const s = tr.querySelector('input[data-role="start"]').value;
        const e = tr.querySelector('input[data-role="stop"]').value;
        const st = tr.querySelector('input[data-role="step"]').value;
        const sv = Number(s), ev = Number(e), stv = Number(st);
        if (isFinite(sv) && isFinite(ev) && isFinite(stv) && stv > 0 && sv !== ev) {
          const vals = []; let cur = sv;
          for (let i = 0; i < 30 && cur <= ev + 1e-9; i++) { vals.push(Number(cur.toFixed(6))); cur += stv; }
          if (vals.length > 1) { grid[name] = vals; count++; }
        }
      });
      return grid;
    },

    applyPreset(v) {
      if (v === 'last_year') { $('st-date-start').value = '2025-09-03'; $('st-date-end').value = '2026-09-03'; }
      else if (v === 'entire') { $('st-date-start').value = '2011-11-02'; $('st-date-end').value = '2026-09-03'; }
      else if (v === '2023') { $('st-date-start').value = '2023-01-01'; $('st-date-end').value = '2026-09-03'; }
    },

    // ------------------------------------------------------------------
    collectRunPayload() {
      const params = this.getInputsPayload();
      return {
        strategy: $('st-expert') ? $('st-expert').value : 'GoldSnap',
        symbol: $('st-symbol') ? $('st-symbol').value : 'XAUUSD',
        timeframe: $('st-timeframe') ? $('st-timeframe').value : '1H',
        start_date: $('st-date-start') ? $('st-date-start').value : '2023-01-01',
        end_date: $('st-date-end') ? $('st-date-end').value : '2026-09-03',
        mode: $('st-gate') ? $('st-gate').value : 'pcrc',
        modeling: $('st-modeling') ? $('st-modeling').value : 'intrabar',
        initial_balance: Number(($('st-deposit') ? $('st-deposit').value : 10000)),
        leverage: Number(($('st-leverage') ? $('st-leverage').value : 100)),
        spread: Number(($('st-spread') ? $('st-spread').value : 0.35)),
        commission: 0,
        latency: Number(($('st-latency') ? $('st-latency').value : 0)),
        slippage: Number(($('st-slippage') ? $('st-slippage').value : 0)),
        params: params,
        visual: $('st-visual') ? $('st-visual').checked : false,
      };
    },

    setProgress(show, label, pct) {
      const wrap = $('st-progress'), fill = $('st-progress-fill'), lbl = $('st-progress-lbl');
      if (!wrap) return;
      if (show) {
        wrap.style.display = 'flex';
        if (fill) fill.style.width = (pct != null ? pct : 100) + '%';
        if (lbl) lbl.textContent = label || 'Running…';
        const b1 = $('st-run-btn'), b2 = $('st-stop-btn');
        if (b1) b1.style.display = 'none'; if (b2) b2.style.display = 'inline-flex';
        this.running = true;
      } else {
        wrap.style.display = 'none';
        const b1 = $('st-run-btn'), b2 = $('st-stop-btn');
        if (b1) b1.style.display = 'inline-flex'; if (b2) b2.style.display = 'none';
        this.running = false;
      }
    },

    run() {
      if (this.running) return;
      const payload = this.collectRunPayload();
      // visual mode: also push bars to chart
      this.setProgress(true, `Backtesting ${payload.strategy} ${payload.symbol} ${payload.timeframe}…`, 15);
      const hint = $('st-settings-hint'); if (hint) hint.textContent = 'Running offline…';
      fetch(API + '/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
        .then(r => r.json()).then(d => {
          if (d.status !== 'success') {
            this.setProgress(false); if (hint) hint.textContent = d.message || 'Error'; alert(d.message || 'Backtest failed'); return;
          }
          this.lastResult = d.result;
          this.lastTrades = d.result.trades || [];
          this.lastJournal = d.result.journal || [];
          this.optimizeResults = null;
          this.setProgress(false);
          if (hint) hint.textContent = `Done — ${d.result.metadata.bars} bars in ${d.result.metadata.elapsed_seconds}s`;
          $('st-overview-last').textContent = new Date().toLocaleString() + ` • ${d.result.report.net_profit >= 0 ? '+' : ''}$${fmt(d.result.report.net_profit)} • ${d.result.report.total_trades} trades`;
          this.renderResults();
          this.renderTrades();
          this.renderJournal();
          this.renderGraph();
          this.tryVisualPlayback(d.result);
          this.switchTab('results');
          this.loadReports();
          const sub = $('st-subtitle');
          if (sub) sub.textContent = `${payload.symbol} ${payload.timeframe} • ${payload.modeling === 'intrabar' ? 'Every Tick (Adverse-First)' : 'Open Prices'} • ${payload.mode.toUpperCase()} • ${d.result.metadata.bars.toLocaleString()} bars`;
        }).catch(e => { this.setProgress(false); if (hint) hint.textContent = String(e); alert('Tester backend offline — is the API running on :8000?'); });
    },

    stop() { this.setProgress(false); },

    runOptimize() {
      const payload = this.collectRunPayload();
      const grid = this.buildOptimizeGrid();
      if (!Object.keys(grid).length) { alert('Set distinct Start/Stop/Step per variable first (Inputs tab).'); this.switchTab('inputs'); return; }
      this.setProgress(true, `Optimizing ${payload.strategy} — grid ${Object.keys(grid).join(', ')}…`, 25);
      fetch(API.replace('/tester','/tester') + '/optimize', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          strategy: payload.strategy, symbol: payload.symbol, timeframe: payload.timeframe,
          start_date: payload.start_date, end_date: payload.end_date, mode: payload.mode,
          param_grid: grid, max_combinations: 32
        })
      }).then(r => r.json()).then(d => {
        this.setProgress(false);
        if (d.status !== 'success') { alert(d.message || 'Optimization failed'); return; }
        this.optimizeResults = d.results || [];
        this.renderOptimize();
        this.switchTab('results');
      }).catch(e => { this.setProgress(false); alert(String(e)); });
    },

    // Results card grid
    renderResults() {
      const r = this.lastResult ? this.lastResult.report : null;
      const empty = $('st-results-empty'), grid = $('st-results-grid'), optWrap = $('st-results-optimize');
      if (!r) { if (empty) empty.style.display = 'block'; if (grid) grid.style.display = 'none'; return; }
      if (empty) empty.style.display = 'none';
      if (grid) grid.style.display = 'grid';
      if (optWrap) optWrap.style.display = 'none';
      const pfClass = r.profit_factor >= 1.5 ? 'good' : r.profit_factor >= 1.0 ? 'mid' : 'bad';
      const wrClass = r.win_rate >= 55 ? 'good' : r.win_rate >= 45 ? 'mid' : 'bad';
      const ddClass = r.max_drawdown_pct <= 6 ? 'good' : r.max_drawdown_pct <= 12 ? 'mid' : 'bad';
      grid.innerHTML = `
        <div class="st-kpi ${r.net_profit >= 0 ? 'good' : 'bad'}"><span>Net Profit</span><strong>$${fmt(r.net_profit)}</strong></div>
        <div class="st-kpi"><span>Gross Profit</span><strong>$${fmt(r.gross_profit)}</strong></div>
        <div class="st-kpi"><span>Gross Loss</span><strong>$${fmt(r.gross_loss)}</strong></div>
        <div class="st-kpi ${pfClass}"><span>Profit Factor</span><strong>${fmt(r.profit_factor,2)}</strong></div>
        <div class="st-kpi"><span>Expected Payoff</span><strong>$${fmt(r.expected_payoff)}</strong></div>
        <div class="st-kpi"><span>Realized RR</span><strong>${fmt(r.realized_rr,2)}</strong></div>
        <div class="st-kpi"><span>Total Trades</span><strong>${r.total_trades}</strong></div>
        <div class="st-kpi ${wrClass}"><span>Win Rate</span><strong>${pct(r.win_rate)}</strong></div>
        <div class="st-kpi"><span>Loss Rate</span><strong>${pct(r.loss_rate)}</strong></div>
        <div class="st-kpi ${ddClass}"><span>Max Drawdown</span><strong>$${fmt(r.max_drawdown)} (${pct(r.max_drawdown_pct)})</strong></div>
        <div class="st-kpi"><span>Recovery Factor</span><strong>${fmt(r.recovery_factor,2)}</strong></div>
        <div class="st-kpi"><span>Sharpe</span><strong>${fmt(r.sharpe,2)}</strong></div>
        <div class="st-kpi"><span>Sortino</span><strong>${fmt(r.sortino,2)}</strong></div>
        <div class="st-kpi"><span>Calmar</span><strong>${fmt(r.calmar,2)}</strong></div>
        <div class="st-kpi"><span>PBO (Overfit)</span><strong>${fmt(r.pbo,3)}</strong></div>
        <div class="st-kpi good"><span>Suppressed Toxic</span><strong>${r.toxic_fakeouts_suppressed}</strong></div>
        <div class="st-kpi good"><span>Commission Saved</span><strong>$${fmt(r.commission_saved)}</strong></div>
      `;
    },

    renderOptimize() {
      const grid = $('st-results-grid'), optWrap = $('st-results-optimize'), empty = $('st-results-empty');
      if (!this.optimizeResults || !this.optimizeResults.length) return;
      if (empty) empty.style.display = 'none';
      if (grid) grid.style.display = 'none';
      if (!optWrap) return;
      optWrap.style.display = 'block';
      const rows = this.optimizeResults.map((row, i) => {
        const rep = row.report || {};
        const ps = row.params ? Object.entries(row.params).map(([k,v])=>`${k}=${v}`).join(', ') : '—';
        return `<tr class="${i===0?'opt-best':''}"><td>${i+1}</td><td class="opt-params">${ps}</td><td>$${fmt(rep.net_profit)}</td><td>${fmt(rep.profit_factor,2)}</td><td>${rep.total_trades ?? '—'}</td><td>${rep.win_rate != null ? pct(rep.win_rate) : '—'}</td><td>$${fmt(rep.max_drawdown)}</td><td>${fmt(rep.sharpe,2)}</td></tr>`;
      }).join('');
      optWrap.innerHTML = `<div class="st-opt-title">Optimization Results — ranked by Net Profit (top = best)</div>
        <div class="st-table-wrap"><table class="st-table st-table--opt"><thead><tr><th>#</th><th>Parameters</th><th>Net Profit</th><th>PF</th><th>Trades</th><th>Win Rate</th><th>Max DD</th><th>Sharpe</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    },

    // Trades ledger
    renderTrades() {
      const body = $('st-trades-body'), count = $('st-trades-count');
      if (!body) return;
      const trades = this.lastTrades || [];
      if (count) count.textContent = trades.length + ' trades';
      if (!trades.length) { body.innerHTML = '<tr><td colspan="11" class="st-empty-cell">No trades</td></tr>'; return; }
      body.innerHTML = trades.map(t => {
        const ret = t.entry ? ((t.exit - t.entry) / t.entry * 100 * (t.side === 'SELL' ? -1 : 1)) : 0;
        const profClass = (t.pnl_dollars != null ? t.pnl_dollars : t.pnl) >= 0 ? 'pos' : 'neg';
        return `<tr>
          <td>${t.open_time || ''}</td><td>${t.side || ''}</td><td>${t.lots ?? ''}</td>
          <td>${t.entry != null ? fmt(t.entry,2) : ''}</td><td>—</td><td>—</td>
          <td>${t.close_time || ''}</td><td>${t.exit != null ? fmt(t.exit,2) : ''}</td>
          <td class="${profClass}">$${fmt(t.pnl_dollars != null ? t.pnl_dollars : t.pnl)}</td>
          <td class="${profClass}">${fmt(ret,2)}%</td><td>${t.reason || ''}</td></tr>`;
      }).join('');
    },

    filterTrades(q) {
      q = (q || '').toLowerCase();
      const rows = document.querySelectorAll('#st-trades-body tr');
      rows.forEach(tr => { tr.style.display = tr.textContent.toLowerCase().includes(q) ? '' : 'none'; });
    },

    // Journal
    renderJournal() {
      const el = $('st-journal');
      if (!el) return;
      const lines = this.lastJournal || [];
      if (!lines.length) { el.textContent = '—'; return; }
      el.innerHTML = lines.map(l => {
        const cls = l.includes('VETO') || l.includes('HIGH_EPISTEMIC') ? 'jr-veto' : l.includes('ENTER') ? 'jr-enter' : l.includes('EXIT') ? 'jr-exit' : '';
        return `<div class="jr-line ${cls}">${l.replace(/</g,'&lt;')}</div>`;
      }).join('');
    },
    copyJournal() {
      const el = $('st-journal');
      if (!el) return;
      const txt = el.innerText || '';
      navigator.clipboard.writeText(txt).catch(()=>{});
    },

    // Graph — equity + drawdown
    renderGraph() {
      const c = $('st-equity-canvas'); if (!c || !this.lastResult) return;
      const eq = this.lastResult.equity_curve || [];
      const dd = this.lastResult.drawdown_curve || [];
      const trades = this.lastResult.trades || [];
      const ctx = c.getContext('2d');
      const W = c.width, H = c.height, pad = 36;
      ctx.clearRect(0,0,W,H);
      if (!eq.length) return;
      const minV = Math.min(...eq), maxV = Math.max(...eq), range = maxV - minV || 1;
      const n = eq.length;
      function x(i){ return pad + (i/(n-1))*(W-pad-12); }
      function y(v){ return H - pad - ((v - minV)/range)*(H - pad*2); }
      // grid
      ctx.strokeStyle = 'rgba(255,255,255,0.06)'; ctx.lineWidth = 1;
      for(let i=0;i<4;i++){ const gy = pad + i*(H-pad*2)/3; ctx.beginPath(); ctx.moveTo(pad,gy); ctx.lineTo(W-12,gy); ctx.stroke(); }
      // drawdown area
      if (dd.length === n) {
        const maxDD = Math.max(...dd, 1);
        ctx.fillStyle = 'rgba(242,54,69,0.12)'; ctx.beginPath();
        ctx.moveTo(x(0), y(eq[0]));
        for(let i=0;i<n;i++){ const ddY = H - pad - (dd[i]/maxDD)*(H*0.22); ctx.lineTo(x(i), ddY); }
        ctx.lineTo(x(n-1), H-pad); ctx.lineTo(x(0), H-pad); ctx.closePath(); ctx.fill();
      }
      // equity line
      ctx.strokeStyle = '#3b82f6'; ctx.lineWidth = 1.6; ctx.beginPath();
      eq.forEach((v,i)=>{ const xi=x(i), yi=y(v); if(i===0) ctx.moveTo(xi,yi); else ctx.lineTo(xi,yi); }); ctx.stroke();
      // watermark peak
      const peak = Math.max(...eq); const peakIdx = eq.indexOf(peak);
      ctx.fillStyle = 'rgba(255,255,255,0.22)'; ctx.font = '10px JetBrains Mono, monospace';
      ctx.fillText('PEAK $' + fmt(peak), x(peakIdx)+4, y(peak)-6);
      // markers
      trades.forEach(t=>{
        // approximate index by time not available; scatter markers along equity
      });
      // axes labels
      ctx.fillStyle = 'rgba(255,255,255,0.45)'; ctx.font = '10px JetBrains Mono, monospace';
      ctx.fillText('$' + fmt(minV), 4, H-pad);
      ctx.fillText('$' + fmt(maxV), 4, pad+4);
      ctx.fillText(n + ' bars', W-60, H-8);
    },

    exportGraph(){
      if (!this.lastResult) return;
      const eq = this.lastResult.equity_curve || []; const dd = this.lastResult.drawdown_curve || [];
      let csv = 'bar,equity,drawdown\n';
      eq.forEach((v,i)=>{ csv += i + ',' + v + ',' + (dd[i] != null ? dd[i] : '') + '\n'; });
      const blob = new Blob([csv],{type:'text/csv'}); const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download='equity_curve.csv'; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href), 2000);
    },

    loadReports(){
      fetch(API + '/reports?limit=10').then(r=>r.json()).then(d=>{
        const box = $('st-overview-reports');
        if (!box) return;
        if (d.status !== 'success' || !d.reports || !d.reports.length) { box.innerHTML = '<div class="st-empty">No stored reports yet.</div>'; return; }
        box.innerHTML = d.reports.map(rep=>{
          const m = rep.metadata || {}; const rr = rep.report || {};
          return `<div class="st-report-row"><span class="st-report-meta">${m.strategy || ''} • ${m.symbol} ${m.timeframe} • ${m.start||''}→${m.end||''} • ${m.mode}</span><span class="st-report-vals">$${fmt(rr.net_profit)} • PF ${fmt(rr.profit_factor,2)} • ${rr.total_trades} trades • DD $${fmt(rr.max_drawdown)}</span><span class="st-report-time">${rep.timestamp || ''}</span></div>`;
        }).join('');
      }).catch(()=>{});
    },

    tryVisualPlayback(result){
      const visual = $('st-visual') ? $('st-visual').checked : false;
      if (!visual || !result) return;
      if (window.ReplayController && typeof window.ReplayController.startTesterVisual === 'function') {
        window.ReplayController.startTesterVisual(result);
      }
    }
  };

  document.addEventListener('DOMContentLoaded', () => window.StrategyTester.init());
})();
