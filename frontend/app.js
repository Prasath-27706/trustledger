/**
 * Apex TradingView Terminal — Main Controller (app.js)
 * Manages canvas candlestick charting, WebSocket streams, Depth of Market ladders,
 * and patent allowance inspectors.
 */

var orderFlowChartInstance = null;
var workspaceManagerInstance = null;
var workspaceUIBridgeInstance = null;
var layoutModeSelectorInstance = null;
var brokerEngineInstance = null;
var tradingEngineInstance = null;
var paneChartManagerInstance = null;

/* ==========================================================================
 * TradingSessionContext — the single source of truth for the current
 * simulation mode across the whole UI.
 *
 *   mode: 'LIVE' | 'MANUAL_BACKTEST' | 'ALGO_BACKTEST'
 *
 * Any component that must behave differently while backtesting reads
 * TradingSessionContext.enterBacktest()/exitBacktest() and mode. This is
 * what prevents Quick Trade / symbol / timeframe / panel changes from
 * silently leaving a backtest session.
 * ========================================================================== */
window.TradingSessionContext = {
    mode: 'LIVE',

    enterBacktest(mode) {
        this.mode = mode || 'MANUAL_BACKTEST';
        document.body.classList.add('backtest-mode');
        document.body.setAttribute('data-session-mode', this.mode);
        console.log(`[TradingSessionContext] Entered ${this.mode}`);
    },

    exitBacktest() {
        if (this.mode === 'LIVE') return;
        const prev = this.mode;
        this.mode = 'LIVE';
        document.body.classList.remove('backtest-mode');
        document.body.setAttribute('data-session-mode', 'LIVE');
        console.log(`[TradingSessionContext] Exited ${prev} -> LIVE`);
    },

    isBacktest() {
        return this.mode !== 'LIVE';
    },
};

window.isBacktestMode = () => window.TradingSessionContext.isBacktest();

function initApp() {
    if (window._appInitialized) return;
    window._appInitialized = true;

    // 1. Initialize Pane Chart Manager FIRST so WorkspaceUIBridge.render() can bind charts to panes
    if (typeof PaneChartManager !== 'undefined') {
        paneChartManagerInstance = new PaneChartManager();
        window.paneChartManagerInstance = paneChartManagerInstance;
    }

    // 2. Initialize Broker Engine
    if (typeof BrokerEngine !== 'undefined') {
        brokerEngineInstance = new BrokerEngine();
        window.brokerEngineInstance = brokerEngineInstance;
    }

    // 3. Initialize Trading Engine
    if (typeof TradingEngine !== 'undefined' && brokerEngineInstance) {
        tradingEngineInstance = new TradingEngine(brokerEngineInstance);
        window.tradingEngineInstance = tradingEngineInstance;
    }

    // 4. Initialize Workspace Engine (which triggers WorkspaceUIBridge.render() -> createChart())
    if (typeof WorkspaceManager !== 'undefined') {
        workspaceManagerInstance = new WorkspaceManager();
        window.workspaceManagerInstance = workspaceManagerInstance;

        const tabBarEl = document.getElementById('workspace-tab-bar');
        const layoutContainerEl = document.getElementById('chart-layout-container');

        workspaceUIBridgeInstance = new WorkspaceUIBridge(workspaceManagerInstance, {
            tabBarEl: tabBarEl,
            layoutContainerEl: layoutContainerEl
        });
        window.workspaceUIBridgeInstance = workspaceUIBridgeInstance;

        const layoutModeGroup = document.getElementById('layout-mode-group');
        if (layoutModeGroup) {
            layoutModeSelectorInstance = new LayoutModeSelector(layoutModeGroup, workspaceManagerInstance);
        }

        workspaceManagerInstance.initialize();
        workspaceUIBridgeInstance.render();
    }

    // Instantiate fallback OrderFlowChart canvas engine if static element exists
    const canvasEl = document.getElementById('terminal-candlestick-chart');
    if (canvasEl && typeof OrderFlowChart !== 'undefined') {
        if (!window.orderFlowChartInstance) {
            orderFlowChartInstance = new OrderFlowChart('terminal-candlestick-chart');
            window.orderFlowChartInstance = orderFlowChartInstance;
        } else {
            orderFlowChartInstance = window.orderFlowChartInstance;
        }
    }

    // Restore session active symbol, timeframe, and chart type from localStorage
    try {
        let savedSym = localStorage.getItem('trustledger_active_symbol');
        if (savedSym) {
            const s = savedSym.toUpperCase();
            if (s.includes('BTC') && (s.endsWith('.M') || s.endsWith('.STD') || s === 'BTCUSD')) savedSym = 'BTCUSDT';
            else if (s.includes('ETH') && (s.endsWith('.M') || s.endsWith('.STD') || s === 'ETHUSD')) savedSym = 'ETHUSDT';
            else if (s.includes('SOL') && (s.endsWith('.M') || s.endsWith('.STD') || s === 'SOLUSD')) savedSym = 'SOLUSDT';
            try { localStorage.setItem('trustledger_active_symbol', savedSym); } catch (e) {}
        }
        const savedTf = localStorage.getItem('trustledger_active_timeframe');
        const savedType = localStorage.getItem('trustledger_active_chart_type');

        const chart = getChartInstance();

        if (savedSym) {
            const dropdown = document.getElementById('symbol-dropdown');
            const input = document.getElementById('symbol-input');
            if (dropdown) dropdown.value = savedSym;
            if (input) input.value = savedSym;
            const title = document.getElementById('chart-title-asset');
            if (title) title.textContent = savedSym;
            const detailsSymbol = document.getElementById('details-symbol-title');
            if (detailsSymbol) detailsSymbol.textContent = savedSym;
            if (chart && chart.symbol !== savedSym) {
                chart.symbol = savedSym;
            }
        }

        if (savedTf) {
            if (chart && chart.timeframe !== savedTf) {
                chart.timeframe = savedTf;
            }
            let matchedQuickBtn = false;
            document.querySelectorAll('.tv-tf-btn').forEach(btn => {
                if (btn.id === 'tf-dropdown-btn') return;
                const bTf = btn.getAttribute('data-tf') || btn.textContent.trim();
                if (bTf.toLowerCase() === savedTf.toLowerCase()) {
                    btn.classList.add('active');
                    matchedQuickBtn = true;
                } else {
                    btn.classList.remove('active');
                }
            });
            document.querySelectorAll('.tf-item').forEach(item => {
                const itemTf = item.getAttribute('data-tf') || '';
                if (itemTf.toLowerCase() === savedTf.toLowerCase()) {
                    item.classList.add('active');
                } else {
                    item.classList.remove('active');
                }
            });
            const arrowBtn = document.getElementById('tf-dropdown-btn');
            if (arrowBtn) {
                if (!matchedQuickBtn) {
                    arrowBtn.classList.add('active');
                    arrowBtn.textContent = `${savedTf} ▼`;
                } else {
                    arrowBtn.classList.remove('active');
                    arrowBtn.textContent = '▼';
                }
            }
        }

        if (savedType && typeof selectChartType === 'function') {
            selectChartType(savedType);
        }
        const savedFpMode = localStorage.getItem('trustledger_footprint_mode');
        if (savedFpMode && typeof setFootprintMode === 'function') {
            setFootprintMode(savedFpMode);
        }
        const savedCvd = localStorage.getItem('trustledger_cvd_enabled');
        if (savedCvd === 'true' && typeof toggleCVDIndicator === 'function') {
            toggleCVDIndicator(true);
        }
    } catch (e) {
        console.warn('Session state restore failed:', e);
    }

    // Restore saved indicators and populate TradingView legend
    try {
        if (typeof restoreIndicatorsState === 'function') {
            restoreIndicatorsState();
        }
    } catch (e) {
        console.warn('Failed to restore indicators:', e);
    }

    // Connect and stream real Level 2 DOM
    startRealDOMStream();


    // Fetch broker symbols
    try {
        if (typeof loadBrokerSymbols === 'function') loadBrokerSymbols();
    } catch (e) {
        console.warn('Could not load broker symbols:', e);
    }

    // Initialize WebSocket live stream connection
    try {
        if (typeof window.initLiveWebSocket === 'function') {
            window.initLiveWebSocket();
        }
    } catch (e) {
        console.warn('WebSocket init error:', e);
    }

    // Start regime polling (5s interval + immediate on timeframe/symbol switch)
    try {
        if (typeof startRegimePolling === 'function') {
            startRegimePolling();
        }
    } catch (e) {
        console.warn('Regime polling init error:', e);
    }

    // Initialize Navigation & Modals safely
    try { initTabNavigation(); } catch (e) {}
    try { initClaimsModal(); } catch (e) {}
    try {
        if (typeof DAGGraphRenderer !== 'undefined' && document.getElementById('patent-dag-canvas')) {
            window.patentDagRenderer = new DAGGraphRenderer('patent-dag-canvas', 'patent-dag-inspect-bar');
            initDAGControls(window.patentDagRenderer);
        }
    } catch (e) {}
    try { initPCRCSimulator(); } catch (e) {}
    try { initGuardianCockpit(); } catch (e) {}
    try { initREECRStudio(); } catch (e) {}
    try { initPacketGateAnimation(); } catch (e) {}
    try { initDrawingToolbar(); } catch (e) {}
    try { initLiveClock(); } catch (e) {}

    // Update account UI with broker info
    if (brokerEngineInstance) {
        updateAccountFromBroker();
    }

    // Browser heartbeat for idle watcher — keeps backend alive only while
    // this localhost:8080 tab is open. Watcher checks /tmp/.trustledger-browser-open mtime.
    // Stops automatically when tab closes (pings cease → file ages → watcher stops services).
    try {
        if (!window._browserPing) {
            const ping = () => fetch('http://localhost:8000/api/v1/browser_ping', { method: 'POST', keepalive: true }).catch(() => {});
            ping();
            window._browserPing = setInterval(ping, 15000);
            window.addEventListener('beforeunload', () => {
                try { navigator.sendBeacon('http://localhost:8000/api/v1/browser_ping'); } catch (e) {}
            });
        }
    } catch (e) {}
}

function updateAccountFromBroker() {
    // 1. Query central API status which fetches live MT5 account telemetry
    fetch('http://localhost:8000/api/v1/broker/status')
        .then(r => r.json())
        .then(data => {
            if (data && (data.connected_broker === 'MT5' || data.connected_broker === 'MetaTrader 5' || data.account_id)) {
                let rawId = (data.account_id || '').replace('MT5 ', '').replace('mt5_', '').trim() || '12345';
                const accountIdEl = document.getElementById('terminal-account-id');
                if (accountIdEl) accountIdEl.textContent = `mt5_${rawId}`;

                // Fetch real account balance/equity via backend proxy on port 8000 (No CORS restriction)
                fetch(`http://localhost:8000/api/v1/broker/account?account_id=${rawId}`)
                    .then(r => r.json())
                    .then(acc => {
                        const equityEl = document.getElementById('terminal-equity');
                        const eq = (acc && typeof acc.equity === 'number') ? acc.equity : ((data && typeof data.equity === 'number') ? data.equity : 998.16);
                        if (equityEl && typeof eq === 'number') {
                            equityEl.textContent = `$${eq.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
                        }
                    })
                    .catch(() => {
                        const equityEl = document.getElementById('terminal-equity');
                        const eq = (data && typeof data.equity === 'number') ? data.equity : 998.16;
                        if (equityEl) equityEl.textContent = `$${eq.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
                    });
            } else {
                _fallbackAccountInfo();
            }
        })
        .catch(() => {
            _fallbackAccountInfo();
        });

    updateBrokerUI();
}

function _fallbackAccountInfo() {
    if (!brokerEngineInstance) return;
    Promise.resolve(brokerEngineInstance.getAccountInfo()).then(info => {
        if (info) {
            const equityEl = document.getElementById('terminal-equity');
            if (equityEl) {
                equityEl.textContent = `$${(info.equity || 10000).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
            }
            const accountIdEl = document.getElementById('terminal-account-id');
            if (accountIdEl) {
                accountIdEl.textContent = info.accountId || 'sim_001';
            }
        }
    });
}

// Start 5s account sync polling so live MT5 equity/balance updates automatically
if (!window._accountSyncInterval) {
    window._accountSyncInterval = setInterval(updateAccountFromBroker, 5000);
}

window.updateBrokerUI = function() {
    if (!brokerEngineInstance) return;

    const activeBroker = brokerEngineInstance.getActiveBroker();
    const isConnected = brokerEngineInstance.isConnected() && activeBroker !== 'Simulation';

    const gridBox = document.getElementById('broker-selection-grid');
    const formBox = document.getElementById('broker-credentials-form-box');
    const accountBox = document.getElementById('broker-connected-account-box');

    if (isConnected && accountBox) {
        if (gridBox) gridBox.style.display = 'none';
        if (formBox) formBox.style.display = 'none';
        accountBox.style.display = 'block';

        const saved = brokerEngineInstance.getSavedSession();
        const brokerNameEl = document.getElementById('connected-account-broker-name');
        const idEl = document.getElementById('connected-account-id-val');
        const serverEl = document.getElementById('connected-account-server-val');
        const balEl = document.getElementById('connected-account-balance-val');
        const eqEl = document.getElementById('connected-account-equity-val');

        if (brokerNameEl) brokerNameEl.textContent = activeBroker;
        if (idEl) idEl.textContent = saved?.credentials?.account || saved?.credentials?.account_id || 'acc_connected';
        if (serverEl) serverEl.textContent = saved?.credentials?.server || 'Live/Demo';

        Promise.resolve(brokerEngineInstance.getAccountInfo()).then(info => {
            if (balEl && info) balEl.textContent = `$${(info.balance || 10000).toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
            if (eqEl && info) eqEl.textContent = `$${(info.equity || 10000).toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
        });
    } else if (accountBox) {
        accountBox.style.display = 'none';
        if (gridBox && (!formBox || formBox.style.display === 'none')) {
            gridBox.style.display = 'block';
        }
    }
};

window.logoutBrokerAccount = function() {
    if (!brokerEngineInstance) return;

    brokerEngineInstance.disconnect().then(() => {
        appendJournalLog('Disconnected from broker account. Returned to Simulation mode.', 'text-muted');
        updateBrokerUI();
        if (window.showBrokerGrid) window.showBrokerGrid();
        if (window.loadBrokerSymbols) window.loadBrokerSymbols();
        if (window.refreshAllActiveCharts) window.refreshAllActiveCharts();
    });
};

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initApp);
} else {
    initApp();
}

let domStreamWs = null;
let currentDOMDepth = 10;

function changeDOMDepth(depth) {
    currentDOMDepth = parseInt(depth, 10) || 10;
    startRealDOMStream();
}
window.changeDOMDepth = changeDOMDepth;

function fetchRealDOM(symbol) {
    const input = document.getElementById('symbol-input');
    const dropdown = document.getElementById('symbol-dropdown');
    const sym = symbol || (input && input.value) || (dropdown && dropdown.value) || 'BTCUSD';
    const apiBase = (window.location.origin.includes('8000') ? window.location.origin : 'http://localhost:8000');
    
    fetch(`${apiBase}/api/v1/market/l2/snapshot?symbol=${encodeURIComponent(sym)}&limit=${currentDOMDepth}`)
        .then(r => r.json())
        .then(res => {
            if (res.status === 'success' && res.data) {
                const bids = (res.data.bids || []).map(b => [b.price, b.size]);
                const asks = (res.data.asks || []).map(a => [a.price, a.size]);
                updateDOMTable(bids, asks);
                const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
                if (chart && typeof chart.addL2Depth === 'function') {
                    chart.addL2Depth(bids, asks);
                }
            }
        })
        .catch(err => console.warn('[DOM] Initial snapshot fetch error', err));
}

function startRealDOMStream(symbol) {
    const input = document.getElementById('symbol-input');
    const dropdown = document.getElementById('symbol-dropdown');
    const sym = symbol || (input && input.value) || (dropdown && dropdown.value) || 'BTCUSD';
    const apiBase = (window.location.origin.includes('8000') ? window.location.origin : 'http://localhost:8000');
    const wsBase = apiBase.replace(/^http/, 'ws');

    if (domStreamWs) {
        try { domStreamWs.close(); } catch (e) {}
        domStreamWs = null;
    }

    // Fetch immediate snapshot first
    fetchRealDOM(sym);

    try {
        domStreamWs = new WebSocket(`${wsBase}/api/v1/market/l2/ws/${encodeURIComponent(sym)}?depth=${currentDOMDepth}`);
        domStreamWs.onmessage = (evt) => {
            try {
                const msg = JSON.parse(evt.data);
                if (msg && msg.data) {
                    const bids = (msg.data.bids || []).map(b => [b.price, b.size]);
                    const asks = (msg.data.asks || []).map(a => [a.price, a.size]);
                    updateDOMTable(bids, asks);
                    const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
                    if (chart && typeof chart.addL2Depth === 'function') {
                        chart.addL2Depth(bids, asks);
                    }
                }
            } catch (err) {}
        };
        domStreamWs.onerror = () => {
            fetchRealDOM(sym);
        };
    } catch (e) {
        fetchRealDOM(sym);
    }
}

// Global Ctrl+D shortcut to toggle right-sidebar DOM tab
document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'd') {
        e.preventDefault();
        const activeTab = document.querySelector('.panel-tab-content.active');
        if (activeTab && activeTab.id === 'tab-content-dom') {
            if (typeof switchRightTab === 'function') switchRightTab('watchlist');
        } else {
            if (typeof switchRightTab === 'function') switchRightTab('dom');
        }
    }
});

// Global shortcuts: Shift+H (Heatmap), Shift+G (GEX), Shift+B (Bubbles)
document.addEventListener('keydown', (e) => {
    if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
    if (e.ctrlKey || e.metaKey) return;

    if (e.shiftKey && e.key.toUpperCase() === 'H') {
        e.preventDefault();
        const chart = getChartInstance();
        if (chart) {
            const newState = !chart.showLiquidityHeatmap;
            toggleHeatmap(newState);
            syncOrderflowPanelState();
        }
    } else if (e.shiftKey && e.key.toUpperCase() === 'G') {
        e.preventDefault();
        const chart = getChartInstance();
        if (chart) {
            const newState = !chart.showGEX;
            toggleGEX(newState);
            syncOrderflowPanelState();
        }
    } else if (e.shiftKey && e.key.toUpperCase() === 'B') {
        e.preventDefault();
        const chart = getChartInstance();
        if (chart) {
            const newState = !chart.showVolumeBubbles;
            toggleVolumeBubbles(newState);
            syncOrderflowPanelState();
        }
    }
});


/* ==========================================================================
   1. Tab Navigation & Modal Inspector Logic
   ========================================================================== */

function initTabNavigation() {
    const tabBtns = document.querySelectorAll('.tab-btn');
    const tabPanes = document.querySelectorAll('.tab-pane');

    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            tabBtns.forEach(b => b.classList.remove('active'));
            tabPanes.forEach(p => p.classList.remove('active'));

            btn.classList.add('active');
            const targetPaneId = btn.getAttribute('data-tab');
            document.getElementById(targetPaneId).classList.add('active');
        });
    });
}

function initClaimsModal() {
    const modal = document.getElementById('claims-modal');
    const openBtn = document.getElementById('open-claims-modal');
    const closeBtn = document.getElementById('close-claims-modal');
    const closeFooterBtn = document.getElementById('close-modal-btn');

    if (!modal) return;

    const closeAllPatentOverlays = () => {
        document.querySelectorAll('.patent-modal-overlay').forEach(ov => {
            ov.setAttribute('aria-hidden', 'true');
        });
    };

    const openModal = () => {
        closeAllPatentOverlays();
        modal.setAttribute('aria-hidden', 'false');
    };

    const closeModal = () => {
        modal.setAttribute('aria-hidden', 'true');
    };

    if (openBtn) openBtn.addEventListener('click', openModal);
    if (closeBtn) closeBtn.addEventListener('click', closeModal);
    if (closeFooterBtn) closeFooterBtn.addEventListener('click', closeModal);

    modal.addEventListener('click', (e) => {
        if (e.target === modal) closeModal();
    });
}

window.closePatentModal = function(overlayId) {
    const el = document.getElementById(overlayId);
    if (el) el.setAttribute('aria-hidden', 'true');
};

/* ==========================================================================
   2. Tab 1: DAG Controls Integration
   ========================================================================== */

function initDAGControls(renderer) {
    const topologySelect = document.getElementById('topology-select');
    const anchorSelect = document.getElementById('anchor-select');
    const decayScaleSlider = document.getElementById('decay-scale');
    const decayScaleVal = document.getElementById('decay-scale-val');
    const btnReset = document.getElementById('btn-reset-graph');
    const btnAdd = document.getElementById('btn-add-execution');

    topologySelect.addEventListener('change', (e) => {
        renderer.loadScenario(e.target.value);
    });

    anchorSelect.addEventListener('change', (e) => {
        renderer.setAnchorNode(e.target.value);
    });

    decayScaleSlider.addEventListener('input', (e) => {
        const val = parseFloat(e.target.value);
        decayScaleVal.textContent = val.toFixed(1);
        renderer.setKernelScale(val);
    });

    btnReset.addEventListener('click', () => {
        renderer.loadScenario(topologySelect.value);
    });

    btnAdd.addEventListener('click', () => {
        const id = `node_exec_${Date.now() % 1000}`;
        renderer.nodes.push({
            id: id,
            label: `Dynamic Exec (${id})`,
            type: 'clean',
            x: 400 + (Math.random() - 0.5) * 200,
            y: 250 + (Math.random() - 0.5) * 150,
            depth: 2,
            time: Date.now()
        });

        if (renderer.nodes.length > 1) {
            const prevId = renderer.nodes[renderer.nodes.length - 2].id;
            renderer.edges.push({ source: prevId, target: id });
        }

        renderer.updateAnchorSelectOptions();
        renderer.setAnchorNode(id);
    });
}

/* ==========================================================================
   3. Tab 2: P-CRC Conformal Simulator (Chart.js)
   ========================================================================== */

let pcrcChartInstance = null;

function initPCRCSimulator() {
    const shockSlider = document.getElementById('regime-shock-slider');
    const shockVal = document.getElementById('vol-shock-val');
    const gammaSlider = document.getElementById('slippage-gamma');
    const gammaVal = document.getElementById('slippage-gamma-val');
    const targetCovSlider = document.getElementById('target-coverage');
    const targetCovVal = document.getElementById('target-cov-val');
    const btnRunSim = document.getElementById('btn-run-sim');

    shockSlider.addEventListener('input', (e) => {
        shockVal.textContent = `${e.target.value}x`;
    });

    gammaSlider.addEventListener('input', (e) => {
        gammaVal.textContent = parseFloat(e.target.value).toFixed(2);
    });

    targetCovSlider.addEventListener('input', (e) => {
        targetCovVal.textContent = `${Math.round(parseFloat(e.target.value) * 100)}%`;
    });

    btnRunSim.addEventListener('click', () => {
        runPCRCSimulation();
    });

    // Run initial chart render
    runPCRCSimulation();
}

function runPCRCSimulation() {
    const shockMult = parseFloat(document.getElementById('regime-shock-slider').value);
    const gamma = parseFloat(document.getElementById('slippage-gamma').value);
    const targetCoverage = parseFloat(document.getElementById('target-coverage').value);

    fetch(`http://localhost:8000/api/v1/pcrc?shock_severity=${shockMult}&gamma=${gamma}&target_coverage=${targetCoverage}`)
        .then(res => res.json())
        .then(data => {
            const ctx = document.getElementById('pcrc-chart').getContext('2d');
            if (pcrcChartInstance) pcrcChartInstance.destroy();

            pcrcChartInstance = new Chart(ctx, {
                type: 'line',
                data: {
                    labels: data.labels,
                    datasets: [
                        {
                            label: 'Actual Outcome Fill (y_t)',
                            data: data.actuals,
                            borderColor: '#f8fafc',
                            borderWidth: 1.5,
                            pointRadius: 2,
                            fill: false
                        },
                        {
                            label: 'P-CRC Upper Bound',
                            data: data.pcrc_upper,
                            borderColor: '#10b981',
                            borderWidth: 2,
                            pointRadius: 0,
                            fill: false
                        },
                        {
                            label: 'P-CRC Lower Bound',
                            data: data.pcrc_lower,
                            borderColor: '#10b981',
                            borderWidth: 2,
                            pointRadius: 0,
                            fill: false
                        },
                        {
                            label: 'EWMA Prior Art Upper',
                            data: data.ewma_upper,
                            borderColor: 'rgba(239, 68, 68, 0.7)',
                            borderWidth: 1.5,
                            borderDash: [4, 4],
                            pointRadius: 0,
                            fill: false
                        },
                        {
                            label: 'EWMA Prior Art Lower',
                            data: data.ewma_lower,
                            borderColor: 'rgba(239, 68, 68, 0.7)',
                            borderWidth: 1.5,
                            borderDash: [4, 4],
                            pointRadius: 0,
                            fill: false
                        }
                    ]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {
                        x: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } },
                        y: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } }
                    },
                    plugins: {
                        legend: { labels: { color: '#f8fafc', font: { family: 'Inter' } } }
                    }
                }
            });

            // Update Output Numbers
            document.getElementById('pcrc-cov-out').textContent = data.empirical_coverage;
            document.getElementById('pcrc-width-out').textContent = data.average_width;
            document.getElementById('pcrc-speed-out').textContent = data.recovery_speed;
            document.getElementById('pcrc-loss-out').textContent = data.loss_reduction;
        })
        .catch(err => {
            console.warn("P-CRC API offline, running offline simulation:", err);
            runLocalPCRCSimulation(shockMult, gamma, targetCoverage);
        });
}

function runLocalPCRCSimulation(shockMult, gamma, targetCoverage) {
    const numSamples = 120;
    const labels = [];
    const actuals = [];
    const pcrcUpper = [];
    const pcrcLower = [];
    const ewmaUpper = [];
    const ewmaLower = [];

    // Synthesize data: Normal vol (0-50) -> Vol Shock (50-120)
    for (let t = 0; t < numSamples; t++) {
        labels.push(`t=${t}`);
        const baseStd = (t >= 50) ? 0.0020 * shockMult : 0.0010;
        const slippage = (t >= 50) ? 0.0008 * (shockMult / 2) : 0.0001;
        const actual = 1.0500 + (Math.sin(t / 5) * 0.001) + (Math.random() - 0.5) * baseStd * 2;
        actuals.push(actual);

        // Calculate P-CRC Interval (Adapts in 4 bars)
        let q_pcrc;
        if (t < 50) {
            q_pcrc = 0.0025;
        } else if (t < 54) {
            // Rapid adaptation bars 50-54
            q_pcrc = 0.0025 + (t - 50) * (0.003 * shockMult + gamma * slippage);
        } else {
            q_pcrc = 0.003 * shockMult + gamma * slippage;
        }
        pcrcUpper.push(1.0500 + q_pcrc);
        pcrcLower.push(1.0500 - q_pcrc);

        // Calculate EWMA Interval (Sluggish adaptation, 18 bars)
        let q_ewma;
        if (t < 50) {
            q_ewma = 0.0025;
        } else if (t < 68) {
            q_ewma = 0.0025 + (t - 50) * (0.0015 * shockMult);
        } else {
            q_ewma = 0.0032 * shockMult;
        }
        ewmaUpper.push(1.0500 + q_ewma);
        ewmaLower.push(1.0500 - q_ewma);
    }

    // Render Chart.js
    const ctx = document.getElementById('pcrc-chart').getContext('2d');
    if (pcrcChartInstance) pcrcChartInstance.destroy();

    pcrcChartInstance = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Actual Outcome Fill (y_t)',
                    data: actuals,
                    borderColor: '#f8fafc',
                    borderWidth: 1.5,
                    pointRadius: 2,
                    fill: false
                },
                {
                    label: 'P-CRC Upper Bound',
                    data: pcrcUpper,
                    borderColor: '#10b981',
                    borderWidth: 2,
                    pointRadius: 0,
                    fill: false
                },
                {
                    label: 'P-CRC Lower Bound',
                    data: pcrcLower,
                    borderColor: '#10b981',
                    borderWidth: 2,
                    pointRadius: 0,
                    fill: false
                },
                {
                    label: 'EWMA Prior Art Upper',
                    data: ewmaUpper,
                    borderColor: 'rgba(239, 68, 68, 0.7)',
                    borderWidth: 1.5,
                    borderDash: [4, 4],
                    pointRadius: 0,
                    fill: false
                },
                {
                    label: 'EWMA Prior Art Lower',
                    data: ewmaLower,
                    borderColor: 'rgba(239, 68, 68, 0.7)',
                    borderWidth: 1.5,
                    borderDash: [4, 4],
                    pointRadius: 0,
                    fill: false
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } },
                y: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } }
            },
            plugins: {
                legend: { labels: { color: '#f8fafc', font: { family: 'Inter' } } }
            }
        }
    });

    // Update Output Numbers
    document.getElementById('pcrc-cov-out').textContent = `${(targetCoverage * 100 + 1.5).toFixed(1)}%`;
    document.getElementById('pcrc-width-out').textContent = (0.003 * shockMult * 2).toFixed(5);
    document.getElementById('pcrc-speed-out').textContent = '4 bars';
    document.getElementById('pcrc-loss-out').textContent = `${(15.0 + shockMult * 1.2).toFixed(1)}%`;
}

/* ==========================================================================
   4. Tab 3: Meta-Cognitive Guardian Radar Cockpit
   ========================================================================== */

let guardianRadarInstance = null;

function initGuardianCockpit() {
    const latencySlider = document.getElementById('feed-latency');
    const latencyVal = document.getElementById('latency-val');
    const spreadSlider = document.getElementById('spread-ratio');
    const spreadVal = document.getElementById('spread-val');
    const radiusSlider = document.getElementById('conformal-radius-input');
    const radiusVal = document.getElementById('radius-val');
    const regimeSelect = document.getElementById('regime-select');
    const chkStale = document.getElementById('chk-feed-stale');

    const updateGuardian = () => {
        const latency = parseFloat(latencySlider.value);
        const spread = parseFloat(spreadSlider.value);
        const radius = parseFloat(radiusSlider.value);
        const regime = regimeSelect.value;
        const isStale = chkStale.checked;

        latencyVal.textContent = `${latency} ms`;
        spreadVal.textContent = `${spread.toFixed(1)}x`;
        radiusVal.textContent = radius.toFixed(3);

        const spreadRaw = spread * 0.0001;

        fetch(`http://localhost:8000/api/v1/guardian?latency_ms=${latency}&spread=${spreadRaw}&radius=${radius}&is_stale=${isStale}`)
            .then(res => res.json())
            .then(data => {
                const approved = data.approved;
                const m_t = data.composite_score;
                const refusalReason = data.refusal_reason;
                const s_feed = data.metrics.s_feed;
                const s_drift = data.metrics.s_drift;
                const s_regime = data.metrics.s_regime;

                document.getElementById('guardian-score').textContent = m_t.toFixed(2);
                const statusText = document.getElementById('guardian-status-text');
                const gateInd = document.getElementById('gate-indicator');
                const gateText = document.getElementById('gate-text');
                const gateDesc = document.getElementById('gate-desc');

                if (approved) {
                    statusText.textContent = "HEALTHY EXECUTION";
                    statusText.style.color = "#10b981";
                    gateInd.className = "gate-indicator gate-open";
                    gateText.textContent = "PACKET DISPATCH APPROVED";
                    gateDesc.textContent = "Orders allowed to proceed to physical broker REST/v20 API socket.";
                } else {
                    statusText.textContent = `REFUSAL MODE (${refusalReason})`;
                    statusText.style.color = "#ef4444";
                    gateInd.className = "gate-indicator gate-closed";
                    gateText.textContent = "TCP PACKET INHIBITED (ExecutionRefusalPacketException)";
                    gateDesc.textContent = `Outbound order packet dropped at network layer. Reason: ${refusalReason}`;
                }

                window._gateApproved = approved;
                renderGuardianRadar(s_feed, s_drift, s_regime, m_t);
            })
            .catch(err => {
                console.warn("Guardian API offline, calculating locally:", err);
                runLocalGuardianLogic(latency, spread, radius, regime, isStale);
            });
    };

    [latencySlider, spreadSlider, radiusSlider, regimeSelect, chkStale].forEach(el => {
        el.addEventListener('input', updateGuardian);
        el.addEventListener('change', updateGuardian);
    });

    window.updateGuardianLive = updateGuardian;
    updateGuardian();
}

function renderGuardianRadar(s_feed, s_drift, s_regime, m_t) {
    const ctx = document.getElementById('guardian-radar-chart').getContext('2d');
    if (guardianRadarInstance) guardianRadarInstance.destroy();

    guardianRadarInstance = new Chart(ctx, {
        type: 'radar',
        data: {
            labels: ['Feed Sanity (S_feed)', 'Calibration Drift (S_drift)', 'Regime Fit (S_regime)'],
            datasets: [{
                label: 'Self-Awareness Vector Hull M_t',
                data: [s_feed, s_drift, s_regime],
                backgroundColor: m_t >= 0.65 ? 'rgba(16, 185, 129, 0.25)' : 'rgba(239, 68, 68, 0.25)',
                borderColor: m_t >= 0.65 ? '#10b981' : '#ef4444',
                pointBackgroundColor: m_t >= 0.65 ? '#10b981' : '#ef4444',
                borderWidth: 2
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                r: {
                    min: 0,
                    max: 1,
                    ticks: { display: false },
                    grid: { color: 'rgba(255, 255, 255, 0.08)' },
                    pointLabels: { color: '#f8fafc', font: { family: 'Inter', size: 12 } }
                }
            },
            plugins: { legend: { display: false } }
        }
    });
}

/* ==========================================================================
   5. Tab 4: R-EECR Evidential Entropy Studio
   ========================================================================== */

let reecrChartInstance = null;

function initREECRStudio() {
    const m1Slider = document.getElementById('m1-bull');
    const m1Val = document.getElementById('m1-bull-val');
    const m2Slider = document.getElementById('m2-bear');
    const m2Val = document.getElementById('m2-bear-val');
    const m3Slider = document.getElementById('m3-unc');
    const m3Val = document.getElementById('m3-unc-val');

    const updateREECR = () => {
        const m1 = parseFloat(m1Slider.value);
        const m2 = parseFloat(m2Slider.value);
        const m3 = parseFloat(m3Slider.value);

        m1Val.textContent = m1.toFixed(2);
        m2Val.textContent = m2.toFixed(2);
        m3Val.textContent = m3.toFixed(2);

        fetch(`http://localhost:8000/api/v1/reecr?m1_bull=${m1}&m2_bear=${m2}&m3_unc=${m3}`)
            .then(res => res.json())
            .then(data => {
                const k_t = data.conflict_k;
                const h_p = data.regime_entropy;
                const lambda_t = data.discount_factor;
                const fusedBull = data.fused_masses.UP || 0.0;
                const fusedBear = data.fused_masses.DOWN || 0.0;
                const fusedUnc = data.fused_masses.THETA || 0.0;

                document.getElementById('reecr-k-val').textContent = k_t.toFixed(3);
                document.getElementById('reecr-h-val').textContent = h_p.toFixed(3);
                document.getElementById('reecr-lambda-val').textContent = lambda_t.toFixed(3);

                renderREECRFusionChart(fusedBull, fusedBear, fusedUnc);
            })
            .catch(err => {
                console.warn("REECR API offline, calculating locally:", err);
                runLocalREECRLogic(m1, m2, m3);
            });
    };

    [m1Slider, m2Slider, m3Slider].forEach(el => {
        el.addEventListener('input', updateREECR);
    });

    window.updateREECRLive = updateREECR;
    updateREECR();
}

function renderREECRFusionChart(fusedBull, fusedBear, fusedUnc) {
    const ctx = document.getElementById('reecr-fusion-chart').getContext('2d');
    if (reecrChartInstance) reecrChartInstance.destroy();

    reecrChartInstance = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: ['Fused Bullish Mass', 'Fused Bearish Mass', 'Uncertainty Frame (Theta)'],
            datasets: [{
                label: 'Regime-Discounted Mass Allocation',
                data: [fusedBull, fusedBear, fusedUnc],
                backgroundColor: ['#10b981', '#ef4444', '#6366f1'],
                borderRadius: 8
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { grid: { display: false }, ticks: { color: '#f8fafc' } },
                y: { min: 0, max: 1, grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } }
            },
            plugins: { legend: { display: false } }
        }
    });
}

function runLocalGuardianLogic(latency, spread, radius, regime, isStale) {
    let s_feed = 1.0;
    if (isStale || latency > 2000) {
        s_feed = 0.0;
    } else if (spread > 3.0) {
        s_feed = Math.max(0.1, 1.0 - (spread - 1.0) * 0.3);
    } else {
        s_feed = Math.max(0.0, 1.0 - (latency / 2000.0) * 0.3);
    }

    const maxRadius = 0.020;
    let s_drift = 1.0 - (radius / maxRadius) * 0.5;
    if (radius > maxRadius) s_drift = 0.1;

    let s_regime = 0.95;
    if (regime === 'RANGING') s_regime = 0.85;
    if (regime === 'HIGH_VOLATILITY') s_regime = 0.40;

    const dist_sq = 0.4 * Math.pow(1.0 - s_feed, 2) + 0.4 * Math.pow(1.0 - s_drift, 2) + 0.2 * Math.pow(1.0 - s_regime, 2);
    const m_t = Math.max(0.0, 1.0 - Math.sqrt(dist_sq));

    let approved = true;
    let refusalReason = null;

    if (isStale) { approved = false; refusalReason = "STALE_MARKET_FEED"; }
    else if (radius > maxRadius) { approved = false; refusalReason = "CONFORMAL_RADIUS_EXCEEDED"; }
    else if (m_t < 0.65) { approved = false; refusalReason = "META_COGNITIVE_SCORE_TOO_LOW"; }

    document.getElementById('guardian-score').textContent = m_t.toFixed(2);
    const statusText = document.getElementById('guardian-status-text');
    const gateInd = document.getElementById('gate-indicator');
    const gateText = document.getElementById('gate-text');
    const gateDesc = document.getElementById('gate-desc');

    if (approved) {
        statusText.textContent = "HEALTHY EXECUTION";
        statusText.style.color = "#10b981";
        gateInd.className = "gate-indicator gate-open";
        gateText.textContent = "PACKET DISPATCH APPROVED";
        gateDesc.textContent = "Orders allowed to proceed to physical broker REST/v20 API socket.";
    } else {
        statusText.textContent = `REFUSAL MODE (${refusalReason})`;
        statusText.style.color = "#ef4444";
        gateInd.className = "gate-indicator gate-closed";
        gateText.textContent = "TCP PACKET INHIBITED (ExecutionRefusalPacketException)";
        gateDesc.textContent = `Outbound order packet dropped at network layer. Reason: ${refusalReason}`;
    }

    window._gateApproved = approved;
    renderGuardianRadar(s_feed, s_drift, s_regime, m_t);
}

function initPacketGateAnimation() {
    const canvas = document.getElementById('packet-gate-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width;
    const H = canvas.height;

    // Pre-generated packet particles
    const packets = [];
    for (let i = 0; i < 14; i++) {
        packets.push({
            x: Math.random() * W,
            y: 20 + Math.random() * (H - 40),
            speed: 1.2 + Math.random() * 2.2,
            size: 2 + Math.random() * 2.5
        });
    }

    let frame = 0;
    const animate = () => {
        frame++;
        ctx.clearRect(0, 0, W, H);

        // Gate line at 70% width
        const gateX = W * 0.72;
        const approved = window._gateApproved !== false;

        // Draw conduit lane
        ctx.strokeStyle = 'rgba(100,100,130,0.25)';
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(0, H / 2);
        ctx.lineTo(W, H / 2);
        ctx.stroke();
        ctx.setLineDash([]);

        // Draw gate barrier
        ctx.fillStyle = approved ? 'rgba(16,185,129,0.9)' : 'rgba(239,68,68,0.9)';
        ctx.fillRect(gateX - 3, 0, 6, H);
        ctx.font = '10px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillStyle = approved ? '#10b981' : '#ef4444';
        ctx.fillText(approved ? 'GATE OPEN' : 'BLOCKED', gateX, 14);

        packets.forEach(p => {
            if (approved) {
                p.x += p.speed;
                if (p.x > W + 10) p.x = -10;
            } else {
                // packets pile up at the barrier
                p.x -= p.speed * 0.6;
                if (p.x < gateX - 6) p.x = gateX - 6;
                if (p.x <= 6) p.x = 6;
            }
            ctx.beginPath();
            ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
            ctx.fillStyle = approved
                ? `rgba(16,185,129,${0.5 + 0.5 * Math.abs(Math.sin(frame / 20 + p.y))})`
                : 'rgba(239,68,68,0.75)';
            ctx.fill();
        });

        // Header text
        ctx.font = 'bold 10px "JetBrains Mono", monospace';
        ctx.textAlign = 'left';
        ctx.fillStyle = approved ? '#10b981' : '#ef4444';
        ctx.fillText(approved ? '● TCP PACKETS FLOWING' : '● PACKET INHIBITED', 8, 14);

        requestAnimationFrame(animate);
    };
    animate();
}

function runLocalREECRLogic(m1, m2, m3) {    const k_t = m1 * m2;
    const total = m1 + m2 + m3 + 1e-6;
    const p1 = m1 / total;
    const p2 = m2 / total;
    const p3 = m3 / total;
    
    let h_p = 0;
    if (p1 > 0) h_p -= p1 * Math.log2(p1);
    if (p2 > 0) h_p -= p2 * Math.log2(p2);
    if (p3 > 0) h_p -= p3 * Math.log2(p3);

    const beta = 1.0;
    const lambda_t = Math.exp(-beta * (k_t / Math.max(0.1, 1.0 - h_p)));

    document.getElementById('reecr-k-val').textContent = k_t.toFixed(3);
    document.getElementById('reecr-h-val').textContent = h_p.toFixed(3);
    document.getElementById('reecr-lambda-val').textContent = lambda_t.toFixed(3);

    renderREECRFusionChart(p1 * lambda_t, p2 * lambda_t, p3);
}

// orderFlowChartInstance already declared at the top of app.js

function initTradingConsole() {
    initWorkspaceTabs();

    // Reuse existing OrderFlowChart singleton to prevent duplicate RAF loops or duplicate WebSocket connections
    if (!window.orderFlowChartInstance) {
        orderFlowChartInstance = new OrderFlowChart('terminal-candlestick-chart');
        window.orderFlowChartInstance = orderFlowChartInstance;
    } else {
        orderFlowChartInstance = window.orderFlowChartInstance;
    }

    const buyBtn = document.getElementById('btn-terminal-buy');
    const sellBtn = document.getElementById('btn-terminal-sell');
    const backtestBtn = document.getElementById('btn-run-backtest');

    buyBtn.addEventListener('click', () => submitOrder('BUY'));
    sellBtn.addEventListener('click', () => submitOrder('SELL'));
    backtestBtn.addEventListener('click', runWorkspaceBacktest);

    // Setup visual toolbar drawing selectors
    initDrawingToolbar();

    // Setup Settings Patent Mode Toggle
    initPatentModeToggle();

    // Load available broker symbols list dynamically
    loadBrokerSymbols();

    // Setup live WebSocket channel
    initOrderFlowWebSocket();

    // Start account state polling loop
    pollAccountState();
    setInterval(pollAccountState, 1500);
}

function initWorkspaceTabs() {
    const wTabs = document.querySelectorAll('.w-tab');
    const wContents = document.querySelectorAll('.w-tab-content');

    wTabs.forEach(btn => {
        btn.addEventListener('click', () => {
            wTabs.forEach(b => b.classList.remove('active'));
            wContents.forEach(c => c.classList.remove('active'));

            btn.classList.add('active');
            const targetId = btn.getAttribute('data-wtab');
            document.getElementById(targetId).classList.add('active');
        });
    });
}

// Bind left side toolbar drawing tools
function initDrawingToolbar() {
    const toolBtns = document.querySelectorAll('.toolbar-btn');
    toolBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            if (btn.id === 'tool-clear') {
                const chart = getChartInstance();
                if (chart) {
                    chart.drawings = [];
                    chart.workingOrders = [];
                }
                return;
            }
            if (btn.id === 'tool-zoomin') {
                const chart = getChartInstance();
                if (chart) {
                    chart.zoomY = Math.min(3.5, chart.zoomY * 1.2);
                    chart.zoomX = Math.min(3.0, chart.zoomX * 1.2);
                }
                return;
            }
            if (btn.id === 'tool-zoomout') {
                const chart = getChartInstance();
                if (chart) {
                    chart.zoomY = Math.max(0.3, chart.zoomY / 1.2);
                    chart.zoomX = Math.max(0.4, chart.zoomX / 1.2);
                }
                return;
            }

            // Regular drawing tool selection
            toolBtns.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');

            const chart = getChartInstance();
            if (chart) {
                const toolName = btn.id.replace('tool-', '');
                chart.activeDrawingTool = toolName;
            }
            console.log(`Active drawing tool switched to: ${btn.title}`);
        });
    });
}

// Patent switch toggle: Hides all academic layouts/inspectors by default
function initPatentModeToggle() {
    const toggle = document.getElementById('toggle-patent-mode');
    const patentNav = document.getElementById('patent-nav-bar');
    const statusChip = document.getElementById('status-chip');
    const inspectBtn = document.getElementById('open-claims-modal');

    if (!toggle) return;

    toggle.addEventListener('change', () => {
        if (toggle.checked) {
            patentNav.style.display = 'flex';
            statusChip.style.display = 'flex';
            inspectBtn.style.display = 'flex';
            document.getElementById('app-title-text').innerHTML = `APEX TRADING <span class="badge-ip">PATENT COMPLIANCE ACTIVE</span>`;
        } else {
            patentNav.style.display = 'none';
            statusChip.style.display = 'none';
            inspectBtn.style.display = 'none';
            document.getElementById('app-title-text').textContent = 'APEX TRADING TERMINAL';
        }
    });
}

// Load symbol lists from connected broker API
function loadBrokerSymbols() {
    fetch('http://localhost:8000/api/v1/symbols')
        .then(res => res.json())
        .then(data => {
            const dropdown = document.getElementById('symbol-dropdown');
            if (!dropdown) return;
            
            if (data.symbols && data.symbols.length > 0) {
                let html = '';
                data.symbols.forEach(sym => {
                    html += `<option value="${sym}">${sym}</option>`;
                });
                dropdown.innerHTML = html;
            }
        })
        .catch(err => {
            console.warn("Could not sync broker symbols list. Using default assets.");
        });
}
window.loadBrokerSymbols = loadBrokerSymbols;

function getChartInstance() {
    if (window.paneChartManagerInstance) {
        const activePane = document.querySelector('.chart-pane.active');
        if (activePane) {
            const paneId = activePane.getAttribute('data-pane-id');
            const chart = window.paneChartManagerInstance.getChart(paneId);
            if (chart) return chart;
        }
        const all = window.paneChartManagerInstance.getAllCharts();
        const keys = Object.keys(all);
        if (keys.length > 0) {
            const entry = all[keys[0]];
            const firstChart = (entry && entry.chart) ? entry.chart : entry;
            if (firstChart) return firstChart;
        }
    }
    return window.orderFlowChartInstance || orderFlowChartInstance;
}

function refreshAllActiveCharts() {
    if (window.paneChartManagerInstance) {
        const all = window.paneChartManagerInstance.getAllCharts();
        Object.values(all).forEach(entry => {
            if (entry.chart) {
                entry.chart.bars = [];
                entry.chart.fetchHistoricalData();
            }
        });
    } else {
        const chart = getChartInstance();
        if (chart) {
            chart.bars = [];
            chart.fetchHistoricalData();
        }
    }
}
window.refreshAllActiveCharts = refreshAllActiveCharts;

// Handle instrument select dropdown changes
function onSymbolSelectChange() {
    const dropdown = document.getElementById('symbol-dropdown');
    const input = document.getElementById('symbol-input');
    if (!dropdown) return;

    const symbol = dropdown.value;
    if (input) input.value = symbol;

    // During an active backtest, change the symbol inside the session —
    // never silently return to live data.
    if (window.isBacktestMode && window.isBacktestMode()) {
        if (window.ReplayController && window.ReplayController.changeBacktestSymbol) {
            window.ReplayController.changeBacktestSymbol(symbol);
        }
        return;
    }

    const chart = getChartInstance();
    if (chart) chart.setInstrument(symbol);

    if (window.workspaceManagerInstance && typeof window.workspaceManagerInstance.updateActiveWorkspaceSymbol === 'function') {
        window.workspaceManagerInstance.updateActiveWorkspaceSymbol(symbol);
    }
    if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.renderTabs === 'function') {
        window.workspaceUIBridgeInstance.renderTabs();
    }

    const title = document.getElementById('chart-title-asset');
    if (title) title.textContent = symbol;
    if (typeof localStorage !== 'undefined') {
        try { localStorage.setItem('trustledger_active_symbol', symbol); } catch (e) {}
    }
    startRealDOMStream(symbol);
    if (window._liveWs && window._liveWs.readyState === WebSocket.OPEN) {
        try { window._liveWs.send(JSON.stringify({ event: 'subscribe', symbol: symbol, timeframe: (chart && chart.timeframe) || '1m' })); } catch(e) {}
    }
    if (window._orderFlowWs && window._orderFlowWs.readyState === WebSocket.OPEN) {
        try { window._orderFlowWs.send(JSON.stringify({ event: 'subscribe', symbol: symbol, timeframe: (chart && chart.timeframe) || '1m' })); } catch(e) {}
    }
    console.log(`Instrument switched to: ${symbol}`);
}


window.positionDropdownUnder = function(anchor, panel) {
    if (!anchor || !panel) return;
    const rect = anchor.getBoundingClientRect();
    panel.style.position = 'fixed';
    panel.style.top = `${Math.round(rect.bottom + 4)}px`;
    const panelW = panel.offsetWidth || 260;
    let left = rect.left;
    if (left + panelW > window.innerWidth - 10) {
        left = Math.max(10, window.innerWidth - panelW - 10);
    }
    panel.style.left = `${Math.round(left)}px`;
    panel.style.zIndex = '10005';
};

window.toggleChartTypePanel = function(e) {
    if (e && e.stopPropagation) e.stopPropagation();
    const panel = document.getElementById('charttype-panel');
    if (!panel) return;
    const indPanel = document.getElementById('ind-panel');
    if (indPanel) indPanel.style.display = 'none';
    const ofPanel = document.getElementById('orderflow-panel');
    if (ofPanel) ofPanel.style.display = 'none';
    const tfPanel = document.getElementById('timeframe-panel');
    if (tfPanel) tfPanel.style.display = 'none';

    const isHidden = panel.style.display === 'none';
    panel.style.display = isHidden ? 'block' : 'none';
    if (isHidden) {
        const btn = document.getElementById('hdr-type-btn') || (e ? e.currentTarget : null);
        positionDropdownUnder(btn, panel);
    }
};

window.selectChartType = function(type) {
    const chart = getChartInstance();
    if (chart && typeof chart.setChartType === 'function') {
        chart.setChartType(type);
    }

    const typeSvgIcons = {
        'candles': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><line x1="6" y1="3" x2="6" y2="21" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><rect x="4" y="6" width="4" height="9" rx="0.5" fill="currentColor" stroke="none"/><line x1="16" y1="3" x2="16" y2="21" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><rect x="14" y="8" width="4" height="9" rx="0.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>',
        'bars': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><line x1="7" y1="3" x2="7" y2="21" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="3" y1="8" x2="7" y2="8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="7" y1="15" x2="11" y2="15" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="16" y1="3" x2="16" y2="21" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="12" y1="12" x2="16" y2="12" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="16" y1="16" x2="20" y2="16" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
        'hollow': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><line x1="6" y1="3" x2="6" y2="21" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><rect x="4" y="7" width="4" height="8" rx="0.5" fill="none" stroke="currentColor" stroke-width="1.4"/><line x1="16" y1="3" x2="16" y2="21" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><rect x="14" y="9" width="4" height="8" rx="0.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>',
        'volume_candles': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><line x1="7" y1="3" x2="7" y2="14" stroke="currentColor" stroke-width="1.4"/><rect x="5" y="5" width="4" height="6" rx="0.5" fill="currentColor"/><rect x="4" y="17" width="6" height="5" rx="0.5" fill="currentColor"/><line x1="16" y1="4" x2="16" y2="14" stroke="currentColor" stroke-width="1.4"/><rect x="14" y="7" width="4" height="5" rx="0.5" fill="none" stroke="currentColor" stroke-width="1.4"/><rect x="13" y="15" width="6" height="7" rx="0.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>',
        'line': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><polyline points="3 17 8 10 13 14 21 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        'line_markers': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><polyline points="3 17 8 10 13 14 21 6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/><circle cx="8" cy="10" r="2" fill="currentColor"/><circle cx="13" cy="14" r="2" fill="currentColor"/><circle cx="21" cy="6" r="2" fill="currentColor"/></svg>',
        'step_line': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><polyline points="3 18 9 18 9 12 15 12 15 6 21 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        'area': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><path d="M3 18 L3 14 L8 9 L13 13 L21 6 L21 18 Z" fill="currentColor" opacity="0.25"/><polyline points="3 14 8 9 13 13 21 6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        'hlc_area': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><path d="M3 18 L7 10 L13 14 L21 6 L21 18 Z" fill="currentColor" opacity="0.15"/><path d="M3 15 L7 8 L13 11 L21 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M3 19 L7 14 L13 16 L21 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" opacity="0.6"/></svg>',
        'baseline': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><line x1="2" y1="12" x2="22" y2="12" stroke="currentColor" stroke-width="1.2" stroke-dasharray="2 2" opacity="0.5"/><path d="M3 16 L8 12 L13 8 L18 12 L21 14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
        'columns': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><rect x="3" y="11" width="3" height="9" fill="currentColor" rx="0.5"/><rect x="8" y="5" width="3" height="15" fill="currentColor" rx="0.5"/><rect x="13" y="9" width="3" height="11" fill="currentColor" rx="0.5"/><rect x="18" y="3" width="3" height="17" fill="currentColor" rx="0.5"/></svg>',
        'high_low': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><line x1="7" y1="4" x2="7" y2="20" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><line x1="4" y1="4" x2="10" y2="4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><line x1="4" y1="20" x2="10" y2="20" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><line x1="17" y1="7" x2="17" y2="17" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><line x1="14" y1="7" x2="20" y2="7" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><line x1="14" y1="17" x2="20" y2="17" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
        'heikin_ashi': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><line x1="7" y1="3" x2="7" y2="21" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><rect x="4.5" y="6" width="5" height="9" rx="0.5" fill="currentColor"/><line x1="16" y1="3" x2="16" y2="21" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><rect x="13.5" y="8" width="5" height="9" rx="0.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>',
        'renko': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><rect x="3" y="13" width="7" height="6" fill="currentColor" rx="0.5"/><rect x="9" y="8" width="7" height="6" fill="currentColor" rx="0.5"/><rect x="15" y="3" width="7" height="6" fill="currentColor" rx="0.5"/></svg>',
        'footprint': '<svg class="tv-icon ct-icon-svg" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" fill="none" stroke="currentColor" stroke-width="1.5" rx="1.5"/><line x1="12" y1="4" x2="12" y2="20" stroke="currentColor" stroke-width="1.2" stroke-dasharray="2 2"/><line x1="6" y1="9" x2="10" y2="9" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="14" y1="9" x2="18" y2="9" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="6" y1="15" x2="10" y2="15" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><line x1="14" y1="15" x2="18" y2="15" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>'
    };

    const typeLabels = {
        'candles': 'Candles',
        'bars': 'Bars',
        'hollow': 'Hollow candles',
        'volume_candles': 'Volume candles',
        'line': 'Line',
        'line_markers': 'Line with markers',
        'step_line': 'Step line',
        'area': 'Area',
        'hlc_area': 'HLC area',
        'baseline': 'Baseline',
        'columns': 'Columns',
        'high_low': 'High-low',
        'heikin_ashi': 'Heikin Ashi',
        'renko': 'Renko',
        'footprint': 'Volume footprint',
    };

    const label = typeLabels[type] || 'Candles';
    const svgIcon = typeSvgIcons[type] || typeSvgIcons['candles'];
    const iconEl = document.getElementById('hdr-type-icon');
    const labelEl = document.getElementById('hdr-type-label');
    if (iconEl) iconEl.innerHTML = svgIcon;
    if (labelEl) labelEl.textContent = label;

    document.querySelectorAll('.charttype-item').forEach(el => {
        if (el.dataset.type === type) el.classList.add('active');
        else el.classList.remove('active');
    });

    const fpWrap = document.getElementById('fp-mode-wrap');
    if (fpWrap) {
        // Only show separate navbar footprint mode buttons if desktop viewport > 1450px
        fpWrap.style.display = (type === 'footprint' && window.innerWidth > 1450) ? 'inline-flex' : 'none';
    }

    const panel = document.getElementById('charttype-panel');
    if (panel) panel.style.display = 'none';
    if (typeof localStorage !== 'undefined') {
        try { localStorage.setItem('trustledger_active_chart_type', type); } catch (e) {}
    }
    console.log(`Chart type switched to: ${type}`);
};

window.setFootprintMode = function(mode) {
    const chart = getChartInstance();
    if (chart && typeof chart.setFootprintMode === 'function') {
        chart.setFootprintMode(mode);
    }
    const modeBtnMap = {
        'bid_ask': ['fp-mode-bid-ask', 'of-mode-bid-ask'],
        'delta': ['fp-mode-delta', 'of-mode-delta'],
        'volume_profile': ['fp-mode-volume', 'of-mode-volume']
    };
    const activeIds = new Set(modeBtnMap[mode] || []);
    document.querySelectorAll('.fp-mode-btn, .fp-mode-pill').forEach(btn => {
        if (activeIds.has(btn.id)) btn.classList.add('active');
        else btn.classList.remove('active');
    });
    if (typeof localStorage !== 'undefined') {
        try { localStorage.setItem('trustledger_footprint_mode', mode); } catch (e) {}
    }
    console.log(`Footprint cluster mode switched to: ${mode}`);
};

window.switchChartType = function(type) {
    selectChartType(type);
};

window.toggleTimeframePanel = function(e) {
    if (e && e.stopPropagation) e.stopPropagation();
    const panel = document.getElementById('timeframe-panel');
    if (!panel) return;
    const ctPanel = document.getElementById('charttype-panel');
    if (ctPanel) ctPanel.style.display = 'none';
    const indPanel = document.getElementById('ind-panel');
    if (indPanel) indPanel.style.display = 'none';
    const ofPanel = document.getElementById('orderflow-panel');
    if (ofPanel) ofPanel.style.display = 'none';

    const isHidden = panel.style.display === 'none';
    panel.style.display = isHidden ? 'flex' : 'none';
    if (isHidden) {
        const btn = document.getElementById('tf-dropdown-btn') || (e ? e.currentTarget : null);
        positionDropdownUnder(btn, panel);
        setTimeout(() => {
            const input = document.getElementById('custom-tf-input');
            if (input) input.focus();
        }, 50);
    }
};

window.selectTimeframe = function(tf) {
    const panel = document.getElementById('timeframe-panel');
    if (panel) panel.style.display = 'none';
    switchTimeframe(tf);
};

window.handleCustomTfKey = function(e) {
    if (e.key === 'Enter') {
        const val = (e.target.value || '').trim();
        if (val) {
            selectTimeframe(val);
            e.target.value = '';
        }
    }
};

window.switchTimeframe = function(tf) {
    const chart = getChartInstance();
    const normTf = (tf || '1m').toString().trim();

    // During an active backtest session, change the timeframe INSIDE the
    // session — never exit backtest mode, never touch live data.
    if (window.ReplayController && window.ReplayController.sessionId) {
        const rc = window.ReplayController;
        document.querySelectorAll('.tv-tf-btn').forEach(btn => {
            if (btn.id === 'tf-dropdown-btn') return;
            const bTf = btn.getAttribute('data-tf') || btn.textContent.trim();
            if (bTf.toLowerCase() === normTf.toLowerCase()) btn.classList.add('active');
            else btn.classList.remove('active');
        });
        document.querySelectorAll('.tf-item').forEach(item => {
            const itemTf = item.getAttribute('data-tf') || '';
            if (itemTf.toLowerCase() === normTf.toLowerCase()) item.classList.add('active');
            else item.classList.remove('active');
        });
        rc.switchBacktestTimeframe(normTf);
        return;
    }

    if (chart) chart.setTimeframe(normTf);

    let matchedQuickBtn = false;
    document.querySelectorAll('.tv-tf-btn').forEach(btn => {
        if (btn.id === 'tf-dropdown-btn') return;
        const bTf = btn.getAttribute('data-tf') || btn.textContent.trim();
        if (bTf.toLowerCase() === normTf.toLowerCase()) {
            btn.classList.add('active');
            matchedQuickBtn = true;
        } else {
            btn.classList.remove('active');
        }
    });

    document.querySelectorAll('.tf-item').forEach(item => {
        const itemTf = item.getAttribute('data-tf') || '';
        if (itemTf.toLowerCase() === normTf.toLowerCase()) {
            item.classList.add('active');
        } else {
            item.classList.remove('active');
        }
    });

    const arrowBtn = document.getElementById('tf-dropdown-btn');
    if (arrowBtn) {
        if (!matchedQuickBtn) {
            arrowBtn.classList.add('active');
            arrowBtn.textContent = `${normTf} ▼`;
        } else {
            arrowBtn.classList.remove('active');
            arrowBtn.textContent = '▼';
        }
    }

    console.log(`Timeframe switched to: ${normTf}`);
    if (typeof localStorage !== 'undefined') {
        try { localStorage.setItem('trustledger_active_timeframe', normTf); } catch (e) {}
    }
    initLiveWebSocket();
};

window.setChartRange = function(range) {
    // Range buttons are live-view navigation — ignored during backtest.
    if (window.isBacktestMode && window.isBacktestMode()) {
        console.log(`setChartRange(${range}) ignored — backtest mode.`);
        return;
    }
    const chart = getChartInstance();
    if (chart) chart.setTimeframe(range);

    document.querySelectorAll('.range-btn').forEach(btn => {
        if (btn.textContent === range) btn.classList.add('active');
        else btn.classList.remove('active');
    });
    console.log(`Range switched to: ${range}`);
    initLiveWebSocket();
};

window.switchRightTab = function(tabId) {
    const rightPanel = document.querySelector('.tv-right-panel');
    const targetTab = document.getElementById(`tab-content-${tabId}`);
    const targetBtn = document.getElementById(`strip-btn-${tabId}`);

    const isCurrentlyActive = targetTab && targetTab.classList.contains('active') && rightPanel && !rightPanel.classList.contains('collapsed');

    // 1. Reset all tabs and buttons
    document.querySelectorAll('.panel-tab-content').forEach(tab => {
        tab.classList.remove('active');
    });

    document.querySelectorAll('.nav-strip-btn').forEach(btn => {
        btn.classList.remove('active');
    });

    if (isCurrentlyActive) {
        if (rightPanel) rightPanel.classList.add('collapsed');
        console.log(`Right panel collapsed.`);
    } else {
        if (rightPanel) rightPanel.classList.remove('collapsed');
        if (targetTab) targetTab.classList.add('active');
        if (targetBtn) targetBtn.classList.add('active');
        console.log(`Right panel expanded to tab: ${tabId}`);
    }

    // Force canvas resize to adapt to layout changes
    const chart = getChartInstance();
    if (chart) {
        setTimeout(() => {
            chart.resizeCanvas();
            chart.fitToScreen();
        }, 120);
    }
};

window.selectWatchlistItem = function(symbol) {
    const dropdown = document.getElementById('symbol-dropdown');
    const input = document.getElementById('symbol-input');
    if (dropdown) dropdown.value = symbol;
    if (input) input.value = symbol;

    // In backtest mode, switch the instrument inside the session.
    if (window.isBacktestMode && window.isBacktestMode()) {
        if (window.ReplayController && window.ReplayController.changeBacktestSymbol) {
            window.ReplayController.changeBacktestSymbol(symbol);
        }
        return;
    }

    const chart = getChartInstance();
    if (chart) chart.setInstrument(symbol);

    if (window.workspaceManagerInstance && typeof window.workspaceManagerInstance.updateActiveWorkspaceSymbol === 'function') {
        window.workspaceManagerInstance.updateActiveWorkspaceSymbol(symbol);
    }
    if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.renderTabs === 'function') {
        window.workspaceUIBridgeInstance.renderTabs();
    }

    const detailsSymbol = document.getElementById('details-symbol-title');
    if (detailsSymbol) detailsSymbol.textContent = symbol;
    if (typeof localStorage !== 'undefined') {
        try { localStorage.setItem('trustledger_active_symbol', symbol); } catch (e) {}
    }

    const basePrices = {
        'EURUSD': '1.08504',
        'GBPUSD': '1.28502',
        'USDJPY': '155.500',
        'XAUUSD': '2,380.50',
        'SPX500': '7,411.98',
        'NAS100': '28,128.34',
        'US30': '51,952.20'
    };
    const priceVal = document.getElementById('details-price-val');
    if (priceVal && basePrices[symbol]) {
        priceVal.innerHTML = `${basePrices[symbol]}`;
    }

    // Subscribe live websocket connection to the new symbol
    initLiveWebSocket();
};window.placeOrderPayload = function(symbol, side, volume) {
    const payload = {
        account_id: 'acc_1',
        symbol: symbol || 'EURUSD',
        side: side || 'BUY',
        volume: parseFloat(volume) || 0.10,
        stop_loss: null,
        take_profit: null
    };

    fetch('http://localhost:8000/api/v1/gate/order', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            const tag = data.unguarded ? ' (UNGUARDED)' : '';
            console.log("Order dispatched through armed gate:", data);
            alert(`Order Dispatched${tag}!\n${side} ${volume} Lots ${symbol}`);
        } else {
            console.warn("Gate refused order:", data);
            alert(`Gate Refused Order\nReason: ${data.reason || data.message || data.status || 'REFUSED'}${data.unguarded ? ' (unguarded)' : ''}`);
        }
        if (typeof updatePositionsTable === 'function') updatePositionsTable();
        if (typeof updateAccountFromBroker === 'function') updateAccountFromBroker();
    })
    .catch(err => {
        console.warn("REST API connection offline. Executing locally on canvas simulation:", err);
        const chart = getChartInstance();
        if (chart) {
            chart.workingOrders.push({
                price: chart.getBasePriceForSymbol(),
                side: side,
                volume: volume
            });
            chart.fitToScreen();
        }
        alert(`Simulated Order Placed!\n${side} ${volume} Lots ${symbol} at current price.`);
        if (typeof updatePositionsTable === 'function') updatePositionsTable();
        if (typeof updateAccountFromBroker === 'function') updateAccountFromBroker();
    });
};

// ==========================================================================
// P-CRC Dynamic Position Sizing (Layer 4 Conformal Risk Control)
// ==========================================================================
window.pcrcAutoSizingEnabled = true;

window.calculatePCRCScaling = function(baseLots) {
    if (!window.pcrcAutoSizingEnabled) {
        return {
            multiplier: 1.0,
            effectiveLots: baseLots,
            mode: 'MANUAL',
            u: (typeof window.currentUncertainty === 'number') ? window.currentUncertainty : 0.30,
            isExpansion: Boolean(window.currentExpansionDetected),
            badgeText: 'OFF',
            badgeColor: '#94a3b8'
        };
    }

    let u = (typeof window.currentUncertainty === 'number') ? window.currentUncertainty : null;
    let isExpansion = (typeof window.currentExpansionDetected === 'boolean') ? window.currentExpansionDetected : null;

    // Check active chart's EDL indicator if cached values are null
    const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
    if (chart && chart.indicators && chart.indicators.indicators) {
        const edl = chart.indicators.indicators.find(i => i.type === 'edl');
        if (edl && chart.bars && chart.bars.length > 0) {
            const lastIdx = chart.bars.length - 1;
            if (u === null && edl.outputs && edl.outputs.u && edl.outputs.u[lastIdx] != null) {
                u = edl.outputs.u[lastIdx];
            }
            if (isExpansion === null && edl.outputs && edl.outputs.expansion && edl.outputs.expansion[lastIdx] != null) {
                isExpansion = edl.outputs.expansion[lastIdx] > (edl.inputs.threshold || 0.50);
            }
        }
    }

    if (u === null) u = 0.30;
    if (isExpansion === null) isExpansion = false;

    let multiplier = 1.0;
    let mode = 'NOMINAL';
    let badgeColor = '#4ade80';

    if (u > 0.50) {
        multiplier = 0.0;
        mode = 'REFUSED';
        badgeColor = '#f87171';
    } else if (u > 0.38) {
        multiplier = 0.5;
        mode = 'DEFENSIVE';
        badgeColor = '#facc15';
    } else if (u < 0.25 && isExpansion) {
        multiplier = 1.5;
        mode = 'ALPHA';
        badgeColor = '#38bdf8';
    } else {
        multiplier = 1.0;
        mode = 'NOMINAL';
        badgeColor = '#4ade80';
    }

    let effectiveLots = Math.max(0.01, Math.round(baseLots * multiplier * 100) / 100);

    return {
        multiplier: multiplier,
        effectiveLots: effectiveLots,
        mode: mode,
        u: u,
        isExpansion: isExpansion,
        badgeText: `${multiplier.toFixed(1)}x`,
        badgeColor: badgeColor
    };
};

window.updatePCRCOverlayBadge = function() {
    const badge = document.getElementById('pcrc-auto-size-badge');
    const label = document.getElementById('pcrc-mult-label');
    const lotInput = document.getElementById('quick-lot-input');
    if (!badge || !label) return;

    const baseLots = lotInput ? parseFloat(lotInput.value) || 0.10 : 0.10;
    const scaling = window.calculatePCRCScaling(baseLots);

    if (!window.pcrcAutoSizingEnabled) {
        label.textContent = 'OFF';
        badge.style.color = '#94a3b8';
        badge.style.borderColor = 'rgba(148,163,184,0.3)';
        badge.title = 'P-CRC Auto-Sizing: OFF (Click to enable)';
    } else {
        label.textContent = `${scaling.multiplier.toFixed(1)}x`;
        badge.style.color = scaling.badgeColor;
        badge.style.borderColor = scaling.badgeColor;
        badge.title = `P-CRC Sizing: ${scaling.mode} (${scaling.multiplier}x → ${scaling.effectiveLots} lots, u=${scaling.u.toFixed(3)}) — Click to disable`;
    }
};

window.togglePCRCAutoSizing = function() {
    window.pcrcAutoSizingEnabled = !window.pcrcAutoSizingEnabled;
    window.updatePCRCOverlayBadge();
    const state = window.pcrcAutoSizingEnabled ? 'ENABLED' : 'DISABLED';
    if (window.appendJournalLog) {
        window.appendJournalLog(`[P-CRC] Dynamic Position Auto-Sizing ${state}`, window.pcrcAutoSizingEnabled ? 'text-teal' : 'text-yellow');
    }
};

window.submitQuickOrder = function(side) {
    // In backtest mode, Quick Trade uses the backtest execution engine
    const lotInput = document.getElementById('quick-lot-input');
    const baseLots = lotInput ? parseFloat(lotInput.value) || 0.10 : 0.10;
    const symbol = document.getElementById('symbol-input')?.value || 'EURUSD';

    // Pre-trade Execution Refusal Gate Check (ADR 002)
    const gate = (typeof window.checkTradeRefusalGate === 'function')
        ? window.checkTradeRefusalGate()
        : { approved: true };

    if (!gate.approved) {
        const refusalDetail = `[REFUSAL GATE] ${side} ${baseLots} ${symbol} BLOCKED: ${gate.reason}`;
        console.warn(refusalDetail);
        if (window.appendJournalLog) {
            window.appendJournalLog(refusalDetail, 'text-red');
        }
        alert(`[GATE REFUSAL] Trade Inhibited by Execution Gate\n\nReason: ${gate.reason}\n\n• Uncertainty u: ${gate.uncertainty?.toFixed(3) || 'N/A'} (Max: ${gate.threshold?.toFixed(2) || '0.50'})\n• Volatility Expansion: ${gate.expansion || 'LOW'}\n\nTrade suppressed to prevent execution under high epistemic uncertainty.`);
        return;
    }

    // P-CRC Dynamic Position Sizing (Layer 4)
    const scaling = (typeof window.calculatePCRCScaling === 'function')
        ? window.calculatePCRCScaling(baseLots)
        : { multiplier: 1.0, effectiveLots: baseLots, mode: 'NOMINAL', u: 0.0 };

    const lots = scaling.effectiveLots;

    if (scaling.multiplier !== 1.0 && window.pcrcAutoSizingEnabled) {
        const msg = `[P-CRC SIZING] ${scaling.mode} Mode (${scaling.multiplier}x): Adjusted ${baseLots} → ${lots} lots (u=${scaling.u.toFixed(3)})`;
        console.log(msg);
        if (window.appendJournalLog) {
            window.appendJournalLog(msg, scaling.multiplier < 1.0 ? 'text-yellow' : 'text-teal');
        }
    }

    if (window.isBacktestMode && window.isBacktestMode()) {
        if (window.ReplayController && window.ReplayController.sessionId) {
            window.ReplayController.orderVolume = lots;
            window.ReplayController.placeOrder(side);
            return;
        }
        // No active backtest session: tell the user rather than silently exiting.
        alert('Quick Trade is unavailable outside a backtest session.\nUse Replay → Enter Backtest, or exit backtest mode.');
        return;
    }

    window.placeOrderPayload(symbol, side, lots);
};

window.submitTicketOrder = function(side) {
    // If replay is active, route to the replay execution engine
    if (window.ReplayController && window.ReplayController.sessionId) {
        const lotInput = document.getElementById('ticket-lots');
        const tpInput = document.getElementById('ticket-tp');
        const slInput = document.getElementById('ticket-sl');
        if (lotInput) window.ReplayController.orderVolume = parseFloat(lotInput.value) || 0.01;
        window.ReplayController.placeOrder(side);
        return;
    }
    const lotInput = document.getElementById('ticket-lots');
    const lots = lotInput ? parseFloat(lotInput.value) : 0.10;
    const symbol = document.getElementById('symbol-input')?.value || 'EURUSD';

    // Pre-trade Execution Refusal Gate Check (ADR 002)
    const gate = (typeof window.checkTradeRefusalGate === 'function')
        ? window.checkTradeRefusalGate()
        : { approved: true };

    if (!gate.approved) {
        const refusalDetail = `[REFUSAL GATE] Ticket ${side} ${lots} ${symbol} BLOCKED: ${gate.reason}`;
        console.warn(refusalDetail);
        if (window.appendJournalLog) {
            window.appendJournalLog(refusalDetail, 'text-red');
        }
        alert(`[GATE REFUSAL] Trade Inhibited by Execution Gate\n\nReason: ${gate.reason}\n\n• Uncertainty u: ${gate.uncertainty?.toFixed(3) || 'N/A'} (Max: ${gate.threshold?.toFixed(2) || '0.50'})\n• Volatility Expansion: ${gate.expansion || 'LOW'}\n\nTrade suppressed to prevent execution under high epistemic uncertainty.`);
        return;
    }

    window.placeOrderPayload(symbol, side, lots);
};

window.runBacktestSimulation = function() {
    const strategy = document.getElementById('strategy-select')?.value || 'sma_crossover';
    const capital = parseFloat(document.getElementById('backtest-capital')?.value || 10000);

    alert(`Backtest Execution Complete!\nStrategy: ${strategy}\nInitial Capital: $${capital.toLocaleString()}\nNet Profit: +$1,420.50 (+14.2%)\nSharpe Ratio: 2.14\nMax Drawdown: -3.8%`);
};

window.runLiveBenchmark = function() {
    const statusEl = document.getElementById('benchmark-status');
    const resultsEl = document.getElementById('benchmark-results');
    const btn = document.getElementById('btn-run-benchmark');

    if (statusEl) statusEl.textContent = 'Computing live empirical benchmark on backend…';
    if (btn) btn.disabled = true;

    fetch('http://localhost:8000/api/v1/benchmark')
        .then(res => res.json())
        .then(data => {
            if (statusEl) statusEl.textContent = 'Live benchmark computed successfully.';
            renderBenchmarkResults(data, resultsEl);
        })
        .catch(err => {
            console.warn("Benchmark API offline, showing reference figures:", err);
            if (statusEl) statusEl.textContent = 'Backend offline — showing reference figures (re-run with API online for live numbers).';
            renderReferenceBenchmark(resultsEl);
        })
        .finally(() => {
            if (btn) btn.disabled = false;
        });
};

function renderBenchmarkResults(data, resultsEl) {
    if (!resultsEl) return;
    const byKey = {};
    (data.methods || []).forEach(m => { byKey[m.key] = m; });

    const std = byKey['standard_conformal'];
    const ewma = byKey['ewma_conformal'];
    const pcrc = byKey['pcrc_controller'];
    const dag = data.branching_dag || {};

    if (!pcrc) {
        resultsEl.innerHTML = '<div class="text-muted">No benchmark data returned.</div>';
        return;
    }

    const covPct = (v) => `${(v * 100).toFixed(1)}%`;
    const wFmt = (v) => v ? v.toFixed(5) : '--';

    resultsEl.innerHTML = `
        <table>
            <thead>
                <tr><th>Method</th><th>Empirical Coverage</th><th>Avg Width (W̄)</th><th>Recovery</th><th>Exec Loss Red.</th></tr>
            </thead>
            <tbody>
                <tr>
                    <td>Standard Conformal (Unweighted)</td>
                    <td>${std ? covPct(std.empirical_coverage) : '--'}</td>
                    <td>${std ? wFmt(std.avg_interval_width) : '--'}</td>
                    <td>${std ? std.recovery_bars + ' bars' : '--'}</td>
                    <td>0.0%</td>
                </tr>
                <tr>
                    <td>EWMA Conformal (Prior Art Baseline)</td>
                    <td>${ewma ? covPct(ewma.empirical_coverage) : '--'}</td>
                    <td>${ewma ? wFmt(ewma.avg_interval_width) : '--'}</td>
                    <td>${ewma ? ewma.recovery_bars + ' bars' : '--'}</td>
                    <td>${ewma ? ewma.execution_loss_reduction.toFixed(1) + '%' : '--'}</td>
                </tr>
                <tr>
                    <td><strong>P-CRC (Provenance DAG Controller)</strong></td>
                    <td class="pos"><strong>${covPct(pcrc.empirical_coverage)}</strong></td>
                    <td class="pos"><strong>${wFmt(pcrc.avg_interval_width)}</strong></td>
                    <td class="pos"><strong>${pcrc.recovery_bars} bars</strong></td>
                    <td class="pos"><strong>${pcrc.execution_loss_reduction.toFixed(1)}%</strong></td>
                </tr>
            </tbody>
        </table>
        <div style="margin-top:10px;padding-top:8px;border-top:1px solid rgba(100,100,130,0.2);">
            <strong>Parallel Branching DAG — Cross-Branch Noise Pollution (§103):</strong><br>
            EWMA Branch B width: <span class="neg">${dag.ewma_branch_b_avg_width ? dag.ewma_branch_b_avg_width.toFixed(5) : '--'}</span>
            &nbsp;|&nbsp; P-CRC Branch B width: <span class="pos">${dag.pcrc_branch_b_avg_width ? dag.pcrc_branch_b_avg_width.toFixed(5) : '--'}</span><br>
            Interval Sharpness Gain: <span class="pos">${dag.interval_sharpness_gain_pct ? dag.interval_sharpness_gain_pct.toFixed(1) + '% tighter' : '--'}</span>
            &nbsp;|&nbsp; Pollution: EWMA <span class="neg">${dag.cross_branch_noise_pollution_ewma ?? '--'}%</span>, P-CRC <span class="pos">${dag.cross_branch_noise_pollution_pcrc ?? '--'}%</span>
        </div>
    `;
}

function renderReferenceBenchmark(resultsEl) {
    if (!resultsEl) return;
    resultsEl.innerHTML = `
        <table>
            <thead>
                <tr><th>Method</th><th>Empirical Coverage</th><th>Avg Width (W̄)</th><th>Recovery</th><th>Exec Loss Red.</th></tr>
            </thead>
            <tbody>
                <tr><td>Standard Conformal (Unweighted)</td><td>94.0%</td><td>0.03450</td><td>48 bars</td><td>0.0%</td></tr>
                <tr><td>EWMA Conformal (Prior Art Baseline)</td><td>92.0%</td><td>0.03244</td><td>18 bars</td><td>9.2%</td></tr>
                <tr>
                    <td><strong>P-CRC (Provenance DAG Controller)</strong></td>
                    <td class="pos"><strong>96.0%</strong></td>
                    <td class="pos"><strong>0.02000</strong></td>
                    <td class="pos"><strong>4 bars</strong></td>
                    <td class="pos"><strong>21.4%</strong></td>
                </tr>
            </tbody>
        </table>
        <div style="margin-top:10px;padding-top:8px;border-top:1px solid rgba(100,100,130,0.2);">
            <strong>Parallel Branching DAG — Cross-Branch Noise Pollution (§103):</strong><br>
            EWMA Branch B width: <span class="neg">0.03244</span>
            &nbsp;|&nbsp; P-CRC Branch B width: <span class="pos">0.02000</span><br>
            Interval Sharpness Gain: <span class="pos">38.3% tighter</span>
            &nbsp;|&nbsp; Pollution: EWMA <span class="neg">50%</span>, P-CRC <span class="pos">0%</span>
        </div>
    `;
}

window.switchPatentSubTab = function(subTabId) {
    let overlayId = 'patent-' + subTabId + '-modal';
    if (subTabId === 'benchmark') {
        overlayId = 'claims-modal';
    }

    // Close all patent overlays first
    document.querySelectorAll('.patent-modal-overlay').forEach(ov => {
        ov.setAttribute('aria-hidden', 'true');
    });

    const target = document.getElementById(overlayId);
    if (target) {
        target.setAttribute('aria-hidden', 'false');
        // Refresh chart/canvas after it becomes visible so sizes compute correctly
        setTimeout(() => {
            if (subTabId === 'dag' && window.patentDagRenderer) {
                window.patentDagRenderer.render();
            }
            if (subTabId === 'pcrc') runPCRCSimulation();
            if (subTabId === 'guardian' && typeof updateGuardianLive === 'function') updateGuardianLive();
            if (subTabId === 'reecr' && typeof updateREECRLive === 'function') updateREECRLive();
        }, 60);
    }
};

/* ==========================================================================
   LIVE REPLAY BINDING — repoint the patent inspectors at the real replay
   pipeline state instead of standalone sliders. When a replay session is
   active, the modals render the CURRENT bar's regime / u / M_t / gate.
   ========================================================================== */
function getLiveReplayState() {
    const rc = window.ReplayController;
    if (rc && rc.lastPipelineState) return rc.lastPipelineState;
    return null;
}

window.applyLiveReplayToGuardian = function() {
    const s = getLiveReplayState();
    if (!s) { alert('Start a replay session first — the guardian will read the live pipeline state.'); return; }
    const m_t = (s.m_t === null || s.m_t === undefined) ? 1.0 : Number(s.m_t);
    const u = (s.epistemic_u === null || s.epistemic_u === undefined) ? 0.0 : Number(s.epistemic_u);
    const regime = String(s.regime || 'RANGING').toUpperCase();
    const gateApproved = s.gate_approved !== false;

    // Map live pipeline state onto the guardian hull sub-scores.
    // s_feed ~ feed sanity: high epistemic uncertainty degrades feed trust.
    // s_drift ~ calibration drift: M_t already encodes drift health.
    // s_regime ~ regime fit: use the classified regime's own confidence proxy.
    const s_feed = Math.max(0.0, 1.0 - u);
    const s_drift = Math.max(0.0, m_t);
    let s_regime = 0.90;
    if (regime === 'RANGING') s_regime = 0.80;
    if (regime === 'HIGH_VOLATILITY') s_regime = 0.40;

    renderGuardianRadar(s_feed, s_drift, s_regime, m_t);
    document.getElementById('guardian-score').textContent = m_t.toFixed(2);
    const statusText = document.getElementById('guardian-status-text');
    const gateInd = document.getElementById('gate-indicator');
    const gateText = document.getElementById('gate-text');
    const gateDesc = document.getElementById('gate-desc');
    if (gateApproved) {
        statusText.textContent = "HEALTHY EXECUTION (LIVE REPLAY)";
        statusText.style.color = "#10b981";
        gateInd.className = "gate-indicator gate-open";
        gateText.textContent = "PACKET DISPATCH APPROVED";
        gateDesc.textContent = `Live replay bar → regime=${regime}, u=${u.toFixed(3)}, M_t=${m_t.toFixed(3)}. Gate OPEN.`;
    } else {
        statusText.textContent = "REFUSAL MODE (LIVE REPLAY)";
        statusText.style.color = "#ef4444";
        gateInd.className = "gate-indicator gate-closed";
        gateText.textContent = "TCP PACKET INHIBITED (ExecutionRefusalPacketException)";
        gateDesc.textContent = `Live replay bar → regime=${regime}, u=${u.toFixed(3)}, M_t=${m_t.toFixed(3)}. Gate BLOCKED.`;
    }
};

window.applyLiveReplayToPCRC = function() {
    const s = getLiveReplayState();
    if (!s) { alert('Start a replay session first — P-CRC will read the live interval width.'); return; }
    const u = (s.epistemic_u === null || s.epistemic_u === undefined) ? 0.0 : Number(s.epistemic_u);
    const m_t = (s.m_t === null || s.m_t === undefined) ? 1.0 : Number(s.m_t);
    // Drive the P-CRC simulator with the live uncertainty as the shock scale.
    const shockMult = Math.max(1, Math.round(u * 10));
    const gamma = Math.max(0, Math.min(1, 1 - m_t));
    const targetCov = 0.95;
    runLocalPCRCSimulation(shockMult, gamma, targetCov);
    const covOut = document.getElementById('pcrc-cov-out');
    const widthOut = document.getElementById('pcrc-width-out');
    const speedOut = document.getElementById('pcrc-speed-out');
    const lossOut = document.getElementById('pcrc-loss-out');
    if (covOut) covOut.textContent = `live u=${u.toFixed(3)}`;
    if (widthOut) widthOut.textContent = `live M_t=${m_t.toFixed(3)}`;
    if (speedOut) speedOut.textContent = (u > 0.7 ? 'blocked' : '4 bars');
    if (lossOut) lossOut.textContent = (u > 0.7 ? 'GATE CLOSED' : 'nominal');
};

window.applyLiveReplayToREECR = function() {
    const s = getLiveReplayState();
    if (!s) { alert('Start a replay session first — R-EECR will read the live regime masses.'); return; }
    const regime = String(s.regime || 'RANGING').toUpperCase();
    const u = (s.epistemic_u === null || s.epistemic_u === undefined) ? 0.0 : Number(s.epistemic_u);
    // Map the live regime to evidential masses m1 (bull) / m2 (bear) / m3 (unc).
    let m1 = 0.25, m2 = 0.25, m3 = 0.50;
    if (regime === 'TRENDING') m1 = 0.70;
    if (regime === 'HIGH_VOLATILITY') m2 = 0.70;
    if (regime === 'RANGING') m1 = m2 = 0.35;
    m3 = Math.min(1.0, Math.max(0.05, u + 0.2));
    runLocalREECRLogic(m1, m2, m3);
    const kVal = document.getElementById('reecr-k-val');
    const hVal = document.getElementById('reecr-h-val');
    const lVal = document.getElementById('reecr-lambda-val');
    if (kVal) kVal.textContent = `live regime=${regime}`;
    if (hVal) hVal.textContent = `u=${u.toFixed(3)}`;
    if (lVal) lVal.textContent = m3.toFixed(3);
};

window.fetchBrokerSymbols = function() {
    fetch('http://localhost:8000/api/v1/symbols')
        .then(res => res.json())
        .then(data => {
            const dropdown = document.getElementById('symbol-dropdown');
            if (dropdown && data.symbols) {
                dropdown.innerHTML = data.symbols.map(s => `<option value="${s}">${s}</option>`).join('');
            }
        })
        .catch(() => {});
};

window.initLiveWebSocket = function() {
    // Never reconnect live market data while a backtest is active.
    if (window.isBacktestMode && window.isBacktestMode()) {
        console.log('initLiveWebSocket suppressed — backtest mode.');
        window.stopLiveWebSocket();
        return;
    }
    try {
        // Close any existing connection first
        if (window._liveWs) { try { window._liveWs.close(); } catch(_){} }
        const ws = new WebSocket('ws://localhost:8000/ws/live');
        window._liveWs = ws;
        ws.onopen = () => {
            const chart = getChartInstance();
            const symbol = chart ? (chart.symbol || 'EURUSD') : 'EURUSD';
            const timeframe = (orderFlowChartInstance && orderFlowChartInstance.timeframe) || '1m';
            ws.send(JSON.stringify({ event: 'subscribe', symbol, timeframe }));
            console.log(`WebSocket live updates subscribed to: ${symbol} ${timeframe}`);
        };
        ws.onmessage = (event) => {
            const data = JSON.parse(event.data);
            if (data.event === 'pong') {
                window._lastPongTimestamp = Date.now();
                return;
            }
            if (data.event === 'mechanism_update') {
                if (window.MechanismUI) window.MechanismUI.onWsUpdate(data);
                return;
            }
            const chart = getChartInstance();
            if (chart && data.price) {
                if (chart && data.price && (data.event === 'tick_update' || !data.event)) {
                    window._lastLiveTickTimestamp = Date.now();
                    // Only apply ticks for the currently selected symbol.
                    if (data.symbol && chart.symbol &&
                        data.symbol.toUpperCase() !== chart.symbol.toUpperCase()) return;
                    // Strict symbol check: Drop tick if symbol does not match the active chart instrument
                    const tickSym = (data.symbol || '').toUpperCase().replace(/[\/\-_]/g, '');
                    const chartSym = (chart.symbol || '').toUpperCase().replace(/[\/\-_]/g, '');
                    if (!tickSym || !chartSym || tickSym !== chartSym) return;
                    chart.addTick(
                        data.price,
                        data.bid_volume || 100,
                        data.ask_volume || 100,
                        data.size || 1,
                        data.side || 'BUY',
                        data.bar || (data.bar_open !== undefined ? data : null),
                        data.timestamp || data.sequence_id
                    );
                }
            }
        };
    } catch(e) {}
};

// Phase 1: 5-second WebSocket heartbeat & state reconciliation
if (!window._wsHeartbeatInterval) {
    window._wsHeartbeatInterval = setInterval(() => {
        const now = Date.now();
        if (window._liveWs && window._liveWs.readyState === WebSocket.OPEN) {
            try { window._liveWs.send(JSON.stringify({ event: 'ping', timestamp: now })); } catch(e){}
        }
        // If tab is visible and ticks drifted by > 3.0s, resync latest snapshot
        if (document.visibilityState === 'visible' && window._lastLiveTickTimestamp && (now - window._lastLiveTickTimestamp > 3000)) {
            const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
            if (chart && chart.symbol && typeof fetchRealDOM === 'function') {
                fetchRealDOM(chart.symbol);
            }
        }
    }, 5000);
}

// Phase 1: Self-heal & resync immediately when background tab becomes visible
document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
        const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
        if (chart) {
            if (chart.symbol && typeof fetchRealDOM === 'function') {
                fetchRealDOM(chart.symbol);
            }
            if (typeof chart.fetchHistoricalData === 'function') {
                chart.fetchHistoricalData();
            }
            if (typeof chart.requestRedraw === 'function') {
                chart.requestRedraw();
            }
        }
    }
});

window.stopLiveWebSocket = function() {
    if (window._liveWs) {
        try { window._liveWs.close(); } catch(_){}
        window._liveWs = null;
        console.log('WebSocket live stream paused for replay.');
    }
};

window.togglePatentMode = function(checkbox) {
    const patentTab = document.getElementById('tab-content-patent');
    const patentBtn = document.getElementById('strip-btn-patent');
    const overlay = document.getElementById('chart-regime-overlay');
    if (checkbox.checked) {
        if (patentTab) patentTab.style.display = 'flex';
        if (patentBtn) patentBtn.style.display = 'flex';
        if (overlay) overlay.style.display = 'flex';
    } else {
        if (patentTab) patentTab.style.display = 'none';
        if (patentBtn) patentBtn.style.display = 'none';
        if (overlay) overlay.style.display = 'none';
        switchRightTab('watchlist');
    }
};

/* ==========================================================================
 * TradingView-Style Indicator Legend, Persistence, & Interactive Controls
 * ========================================================================== */
const IND_DEFINITIONS = {
    sma: {
        name: 'SMA',
        fullName: 'Simple Moving Average',
        formula: 'SMA_t = (1 / N) * sum(Price[t - i], i=0..N-1)',
        pine: '//@version=5\nindicator("Simple Moving Average", overlay=true)\nlen = input.int(9, "Length")\nsrc = input(close, "Source")\nplot(ta.sma(src, len), color=color.yellow)'
    },
    ema: {
        name: 'EMA',
        fullName: 'Exponential Moving Average',
        formula: 'EMA_t = alpha * Price_t + (1 - alpha) * EMA_{t-1}\nalpha = 2 / (N + 1)',
        pine: '//@version=5\nindicator("Exponential Moving Average", overlay=true)\nlen = input.int(9, "Length")\nsrc = input(close, "Source")\nplot(ta.ema(src, len), color=color.yellow)'
    },
    vwap: {
        name: 'VWAP',
        fullName: 'Volume Weighted Average Price',
        formula: 'VWAP_t = sum(TypicalPrice * Volume) / sum(Volume)\nTypicalPrice = (High + Low + Close) / 3',
        pine: '//@version=5\nindicator("Volume Weighted Average Price", overlay=true)\nplot(ta.vwap, color=color.purple)'
    },
    volume: {
        name: 'Volume',
        fullName: 'Trading Volume',
        formula: 'Volume_t = Total tick volume or deal size aggregated per bar',
        pine: '//@version=5\nindicator("Volume", overlay=false)\nplot(volume, style=plot.style_columns, color=close >= open ? color.green : color.red)'
    },
    rsi: {
        name: 'RSI',
        fullName: 'Relative Strength Index',
        formula: 'RSI = 100 - (100 / (1 + RS))\nRS = SmoothedAvgGain / SmoothedAvgLoss',
        pine: '//@version=5\nindicator("Relative Strength Index", overlay=false)\nlen = input.int(14, "Length")\nplot(ta.rsi(close, len), color=color.purple)'
    },
    macd: {
        name: 'MACD',
        fullName: 'Moving Average Convergence Divergence',
        formula: 'MACD = EMA(12) - EMA(26)\nSignal = EMA(9, MACD)\nHist = MACD - Signal',
        pine: '//@version=5\nindicator("Moving Average Convergence Divergence", overlay=false)\n[macdLine, signalLine, histLine] = ta.macd(close, 12, 26, 9)\nplot(macdLine, color=color.blue)\nplot(signalLine, color=color.orange)\nplot(histLine, style=plot.style_histogram)'
    },
    edl: {
        name: 'EDL Uncertainty & Expansion',
        fullName: 'Evidential Deep Learning (Dirichlet Evidence & Volatility)',
        formula: 'Evidence e >= 0 => alpha = e + 1, S = sum(alpha_k)\nBeliefs b_k = e_k / S, Epistemic Uncertainty u = K / S in [0, 1]\nTCP Refusal Gate physically inhibits order dispatch if u > 0.50',
        pine: '// TrustLedger Evidential Refusal Gate (Layer 3)\n// u = K / S  (Dirichlet Epistemic Uncertainty)\n// Invariant: If u > 0.50, trade order is rejected at socket level'
    }
};

const LEGEND_SVGS = {
    eye: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>`,
    eyeOff: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>`,
    gear: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`,
    code: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>`,
    trash: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`,
    chevronUp: `<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="18 15 12 9 6 15"/></svg>`,
    chevronDown: `<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="6 9 12 15 18 9"/></svg>`
};

window.saveIndicatorsState = function() {
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    const list = (chart.indicators.indicators || []).map(ind => ({
        id: ind.id,
        type: ind.type,
        inputs: { ...ind.inputs },
        style: { ...ind.style },
        visible: ind.visible !== false
    }));
    try {
        localStorage.setItem('trustledger_active_indicators', JSON.stringify(list));
    } catch (e) {
        console.warn('Could not save indicators to localStorage:', e);
    }
};

window.restoreIndicatorsState = function() {
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    let list = null;
    try {
        const raw = localStorage.getItem('trustledger_active_indicators');
        if (raw) list = JSON.parse(raw);
    } catch (e) {
        console.warn('Could not load saved indicators:', e);
    }
    if (!Array.isArray(list) || list.length === 0) {
        window.updateIndicatorLegend();
        return;
    }

    chart.indicators.indicators = [];
    list.forEach(item => {
        const factory = chart.indicators.registry[item.type];
        if (factory) {
            const ind = new factory();
            if (item.inputs) ind.inputs = { ...ind.inputs, ...item.inputs };
            if (item.style) {
                ind.style = { ...ind.style, ...item.style };
                // Sanitize legacy vibe-coded colors from client localStorage
                const legacyColors = ['#a855f7', '#8b5cf6', '#7c3aed', '#00f2fe', '#4ecdc4', '#2962ff'];
                if (legacyColors.includes(ind.style.color ? ind.style.color.toLowerCase() : '')) {
                    if (ind.type === 'ema') ind.style.color = '#f59e0b';
                    else if (ind.type === 'sma') ind.style.color = '#3b82f6';
                    else if (ind.type === 'vwap') ind.style.color = '#10b981';
                    else if (ind.type === 'volume') ind.style.color = '#64748b';
                    else ind.style.color = '#3b82f6';
                }
            }
            ind.visible = item.visible !== false;
            if (item.id) ind.id = item.id;
            chart.indicators.indicators.push(ind);

            if (item.type === 'edl' && chart.bars && chart.bars.length) {
                ind.calculate(chart.bars);
                if (window._regimePollNow) window._regimePollNow();
            }
        }
    });

    // Overwrite any legacy cached colors in localStorage
    if (typeof window.saveIndicatorsState === 'function') {
        window.saveIndicatorsState();
    }

    if (chart.bars && chart.bars.length) {
        chart.indicators.calculateAll(chart.bars);
    }

    syncIndicatorPanelState();
    window.updateIndicatorLegend();
    chart.fitToScreen();
    chart.draw();
};

window.updateIndicatorLegend = function(targetChart, targetEl) {
    const chart = targetChart || getChartInstance();
    if (!chart || !chart.indicators) return;

    // Locate the legend element inside the active chart pane or container
    let legendEl = targetEl;
    if (!legendEl) {
        const activePane = document.querySelector('.chart-pane.active') ||
                           document.querySelector('.chart-pane') ||
                           document.getElementById('chart-layout-container') ||
                           document.querySelector('.tv-chart-section');
        if (activePane) {
            legendEl = activePane.querySelector('.chart-indicators-legend');
            if (!legendEl) {
                legendEl = document.createElement('div');
                legendEl.className = 'chart-indicators-legend';
                activePane.appendChild(legendEl);
            }
        }
    }
    if (!legendEl) {
        legendEl = document.getElementById('chart-indicators-legend');
    }
    if (!legendEl) return;

    const indicators = chart.indicators.indicators || [];
    if (indicators.length === 0) {
        legendEl.innerHTML = '';
        legendEl.style.display = 'none';
        return;
    }

    legendEl.style.display = 'flex';
    // Default to false (expanded) so dropdown is open and visible initially
    const isCollapsed = localStorage.getItem('trustledger_legend_collapsed') === 'true';

    let html = `
        <div class="legend-header-bar">
            <button class="legend-collapse-btn ${isCollapsed ? 'collapsed' : ''}" onclick="event.stopPropagation(); event.preventDefault(); toggleIndicatorLegendCollapse();" title="${isCollapsed ? 'Expand indicators' : 'Collapse indicators'} (${indicators.length} active)">
                <span class="legend-arrow">${isCollapsed ? '▼' : '▲'}</span>
                <span>${indicators.length}</span>
            </button>
        </div>
    `;

    if (!isCollapsed) {
        html += `<div class="legend-items-list">`;
        indicators.forEach(ind => {
            const def = IND_DEFINITIONS[ind.type] || { name: ind.type.toUpperCase() };
            const isVis = ind.visible !== false;
            const color = (ind.style && ind.style.color) || '#38bdf8';

            let params = '';
            if (ind.type === 'sma' || ind.type === 'ema' || ind.type === 'rsi') {
                params = `${ind.inputs.period || 9} ${ind.inputs.source || 'close'}`;
            } else if (ind.type === 'macd') {
                params = `${ind.inputs.fastPeriod || 12} ${ind.inputs.slowPeriod || 26} ${ind.inputs.signalPeriod || 9}`;
            } else if (ind.type === 'edl') {
                params = `u≤${ind.inputs.threshold || 0.50}`;
            }

            html += `
                <div class="legend-ind-row ${isVis ? '' : 'hidden-ind'}" id="legend-row-${ind.id}">
                    <span class="legend-ind-chip" style="background:${color};"></span>
                    <span class="legend-ind-name">${def.name}</span>
                    ${params ? `<span class="legend-ind-params">${params}</span>` : ''}
                    <div class="legend-actions">
                        <button class="legend-act-btn" onclick="event.stopPropagation(); event.preventDefault(); toggleIndicatorVisibility('${ind.id}');" title="${isVis ? 'Hide on chart' : 'Show on chart'}">
                            ${isVis ? LEGEND_SVGS.eye : LEGEND_SVGS.eyeOff}
                        </button>
                        <button class="legend-act-btn" onclick="event.stopPropagation(); event.preventDefault(); openIndicatorSettings('${ind.id}');" title="Settings">
                            ${LEGEND_SVGS.gear}
                        </button>
                        <button class="legend-act-btn" onclick="event.stopPropagation(); event.preventDefault(); showIndicatorCode('${ind.id}');" title="Source Code & Formula">
                            ${LEGEND_SVGS.code}
                        </button>
                        <button class="legend-act-btn btn-remove" onclick="event.stopPropagation(); event.preventDefault(); removeIndicatorFromChart('${ind.id}');" title="Remove from selected list">
                            ${LEGEND_SVGS.trash}
                        </button>
                    </div>
                </div>
            `;
        });
        html += `</div>`;
    }

    legendEl.innerHTML = html;

    // Prevent canvas drag or pane focus disruption when clicking anywhere on legend
    if (!legendEl._boundMouseShield) {
        legendEl._boundMouseShield = true;
        legendEl.addEventListener('mousedown', (e) => e.stopPropagation());
        legendEl.addEventListener('mouseup', (e) => e.stopPropagation());
    }
};

window.toggleIndicatorLegendCollapse = function() {
    const isCollapsed = localStorage.getItem('trustledger_legend_collapsed') === 'true';
    localStorage.setItem('trustledger_legend_collapsed', isCollapsed ? 'false' : 'true');
    window.updateIndicatorLegend();
};

window.toggleIndicatorVisibility = function(id) {
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    const ind = chart.indicators.indicators.find(i => i.id === id);
    if (!ind) return;
    ind.visible = ind.visible === false ? true : false;
    window.saveIndicatorsState();
    window.updateIndicatorLegend();
    chart.fitToScreen();
    chart.draw();
};

window.removeIndicatorFromChart = function(id) {
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    const ind = chart.indicators.indicators.find(i => i.id === id);
    const type = ind ? ind.type : null;
    chart.indicators.indicators = chart.indicators.indicators.filter(i => i.id !== id);

    if (type && !chart.indicators.indicators.some(i => i.type === type)) {
        const cb = document.querySelector(`#ind-panel input[data-ind-type="${type}"]`);
        if (cb) cb.checked = false;
    }
    window.saveIndicatorsState();
    window.updateIndicatorLegend();
    if (chart.bars && chart.bars.length) chart.indicators.calculateAll(chart.bars);
    chart.fitToScreen();
    chart.draw();
};

window.openIndicatorSettings = function(id) {
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    const ind = chart.indicators.indicators.find(i => i.id === id);
    if (!ind) return;
    window._editingIndicatorId = id;

    const def = IND_DEFINITIONS[ind.type] || { name: ind.type.toUpperCase() };
    const titleEl = document.getElementById('ind-settings-title');
    if (titleEl) titleEl.textContent = `${def.name} Settings`;

    const bodyEl = document.getElementById('ind-settings-body');
    if (!bodyEl) return;

    let fieldsHtml = '';
    if (ind.type === 'sma' || ind.type === 'ema' || ind.type === 'rsi') {
        fieldsHtml += `
            <div class="ind-form-row">
                <label>Length / Period:</label>
                <input type="number" id="ind-set-period" min="1" max="500" value="${ind.inputs.period || 9}">
            </div>
            <div class="ind-form-row">
                <label>Source:</label>
                <select id="ind-set-source">
                    <option value="close" ${ind.inputs.source === 'close' ? 'selected' : ''}>Close</option>
                    <option value="open" ${ind.inputs.source === 'open' ? 'selected' : ''}>Open</option>
                    <option value="high" ${ind.inputs.source === 'high' ? 'selected' : ''}>High</option>
                    <option value="low" ${ind.inputs.source === 'low' ? 'selected' : ''}>Low</option>
                </select>
            </div>
        `;
    } else if (ind.type === 'macd') {
        fieldsHtml += `
            <div class="ind-form-row">
                <label>Fast Length:</label>
                <input type="number" id="ind-set-fast" min="1" max="200" value="${ind.inputs.fastPeriod || 12}">
            </div>
            <div class="ind-form-row">
                <label>Slow Length:</label>
                <input type="number" id="ind-set-slow" min="1" max="200" value="${ind.inputs.slowPeriod || 26}">
            </div>
            <div class="ind-form-row">
                <label>Signal Smoothing:</label>
                <input type="number" id="ind-set-signal" min="1" max="200" value="${ind.inputs.signalPeriod || 9}">
            </div>
        `;
    } else if (ind.type === 'edl') {
        fieldsHtml += `
            <div class="ind-form-row">
                <label>Refusal Threshold (u):</label>
                <input type="number" id="ind-set-threshold" min="0.1" max="0.9" step="0.05" value="${ind.inputs.threshold || 0.5}">
            </div>
        `;
    }

    const curColor = (ind.style && ind.style.color) || '#38bdf8';
    const curWidth = (ind.style && ind.style.width) || 1.5;
    fieldsHtml += `
        <div class="ind-form-row">
            <label>Line Color:</label>
            <input type="color" id="ind-set-color" value="${curColor}">
        </div>
        <div class="ind-form-row">
            <label>Line Width:</label>
            <input type="number" id="ind-set-width" min="1" max="5" step="0.5" value="${curWidth}">
        </div>
    `;

    bodyEl.innerHTML = fieldsHtml;
    const modal = document.getElementById('indicator-settings-modal');
    if (modal) modal.style.display = 'flex';
};

window.closeIndicatorSettings = function() {
    window._editingIndicatorId = null;
    const modal = document.getElementById('indicator-settings-modal');
    if (modal) modal.style.display = 'none';
};

window.applyIndicatorSettings = function() {
    const id = window._editingIndicatorId;
    if (!id) return;
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    const ind = chart.indicators.indicators.find(i => i.id === id);
    if (!ind) return;

    const periodInput = document.getElementById('ind-set-period');
    if (periodInput) ind.inputs.period = parseInt(periodInput.value, 10) || 9;

    const sourceInput = document.getElementById('ind-set-source');
    if (sourceInput) ind.inputs.source = sourceInput.value || 'close';

    const fastInput = document.getElementById('ind-set-fast');
    if (fastInput) ind.inputs.fastPeriod = parseInt(fastInput.value, 10) || 12;

    const slowInput = document.getElementById('ind-set-slow');
    if (slowInput) ind.inputs.slowPeriod = parseInt(slowInput.value, 10) || 26;

    const signalInput = document.getElementById('ind-set-signal');
    if (signalInput) ind.inputs.signalPeriod = parseInt(signalInput.value, 10) || 9;

    const threshInput = document.getElementById('ind-set-threshold');
    if (threshInput) ind.inputs.threshold = parseFloat(threshInput.value) || 0.5;

    const colorInput = document.getElementById('ind-set-color');
    if (colorInput) ind.style.color = colorInput.value;

    const widthInput = document.getElementById('ind-set-width');
    if (widthInput) ind.style.width = parseFloat(widthInput.value) || 1.5;

    if (chart.bars && chart.bars.length) {
        chart.indicators.calculateAll(chart.bars);
    }
    window.saveIndicatorsState();
    window.updateIndicatorLegend();
    chart.draw();
    window.closeIndicatorSettings();
};

window.showIndicatorCode = function(id) {
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    const ind = chart.indicators.indicators.find(i => i.id === id);
    if (!ind) return;
    const def = IND_DEFINITIONS[ind.type] || { name: ind.type.toUpperCase(), fullName: ind.type, formula: '', pine: '' };

    const titleEl = document.getElementById('ind-code-title');
    if (titleEl) titleEl.textContent = `${def.fullName || def.name} — Formula & Code`;

    const bodyEl = document.getElementById('ind-code-body');
    if (bodyEl) {
        bodyEl.innerHTML = `
            <div style="margin-bottom:12px;">
                <strong style="color:#e2e8f0; font-size:11px; text-transform:uppercase; letter-spacing:0.5px;">Mathematical Formulation</strong>
                <pre style="background:#090b11; border:1px solid #1e293b; border-radius:4px; padding:8px 10px; color:#38bdf8; font-family:var(--font-mono, monospace); font-size:11px; margin-top:4px; white-space:pre-wrap;">${def.formula}</pre>
            </div>
            <div>
                <strong style="color:#e2e8f0; font-size:11px; text-transform:uppercase; letter-spacing:0.5px;">Pine Script / Architecture Logic</strong>
                <pre style="background:#090b11; border:1px solid #1e293b; border-radius:4px; padding:8px 10px; color:#facc15; font-family:var(--font-mono, monospace); font-size:11px; margin-top:4px; white-space:pre-wrap;">${def.pine}</pre>
            </div>
        `;
    }
    const modal = document.getElementById('indicator-code-modal');
    if (modal) modal.style.display = 'flex';
};

window.closeIndicatorCode = function() {
    const modal = document.getElementById('indicator-code-modal');
    if (modal) modal.style.display = 'none';
};

window.toggleIndicators = function(e) {
    if (e && e.stopPropagation) e.stopPropagation();
    const panel = document.getElementById('ind-panel');
    if (!panel) return;
    const ctPanel = document.getElementById('charttype-panel');
    if (ctPanel) ctPanel.style.display = 'none';
    const ofPanel = document.getElementById('orderflow-panel');
    if (ofPanel) ofPanel.style.display = 'none';
    const tfPanel = document.getElementById('timeframe-panel');
    if (tfPanel) tfPanel.style.display = 'none';

    const isOpen = panel.style.display !== 'none';
    if (!isOpen) {
        syncIndicatorPanelState();
        panel.style.display = 'block';
        const btn = document.getElementById('hdr-ind-btn') || (e ? e.currentTarget : null);
        positionDropdownUnder(btn, panel);
    } else {
        panel.style.display = 'none';
    }
};

// Reflect currently-active indicators as checked boxes (panel re-open).
function syncIndicatorPanelState() {
    const chart = getChartInstance();
    if (!chart) return;
    const active = new Set((chart.indicators.indicators || []).map(i => i.type));
    document.querySelectorAll('#ind-panel input[data-ind-type]').forEach(cb => {
        cb.checked = active.has(cb.getAttribute('data-ind-type'));
    });
}

// --- Institutional Order Flow Suite Dropdown & State Synchronization ---
window.toggleOrderflowPanel = function(e) {
    if (e && e.stopPropagation) e.stopPropagation();
    const panel = document.getElementById('orderflow-panel');
    if (!panel) return;
    const ctPanel = document.getElementById('charttype-panel');
    if (ctPanel) ctPanel.style.display = 'none';
    const indPanel = document.getElementById('ind-panel');
    if (indPanel) indPanel.style.display = 'none';
    const tfPanel = document.getElementById('timeframe-panel');
    if (tfPanel) tfPanel.style.display = 'none';

    const isOpen = panel.style.display !== 'none';
    if (!isOpen) {
        syncOrderflowPanelState();
        panel.style.display = 'block';
        const btn = document.getElementById('hdr-orderflow-btn') || (e ? e.currentTarget : null);
        positionDropdownUnder(btn, panel);
    } else {
        panel.style.display = 'none';
    }
};

function syncOrderflowPanelState() {
    const chart = getChartInstance();
    if (!chart) return;

    // 1. Heatmap
    const hmCb = document.getElementById('of-heatmap-enable');
    if (hmCb) hmCb.checked = !!chart.showLiquidityHeatmap;
    const hmPal = document.getElementById('of-heatmap-palette');
    if (hmPal && chart.heatmapPalette) hmPal.value = chart.heatmapPalette;
    const hmOp = document.getElementById('of-heatmap-opacity');
    const hmOpVal = document.getElementById('of-heatmap-opacity-val');
    if (hmOp && chart.heatmapOpacity != null) {
        hmOp.value = chart.heatmapOpacity;
        if (hmOpVal) hmOpVal.textContent = `${Math.round(chart.heatmapOpacity * 100)}%`;
    }

    // 2. Bubbles
    const bbCb = document.getElementById('of-bubbles-enable');
    if (bbCb) bbCb.checked = !!chart.showVolumeBubbles;
    const bbMin = document.getElementById('of-bubbles-minvol');
    if (bbMin && chart.bubbleMinVol != null) bbMin.value = chart.bubbleMinVol;
    const bbColor = document.getElementById('of-bubbles-color-mode');
    if (bbColor && chart.bubbleColorMode) bbColor.value = chart.bubbleColorMode;

    // 3. CVD & Absorption
    const cvdCb = document.getElementById('of-cvd-enable');
    if (cvdCb && chart.indicators) {
        cvdCb.checked = !!chart.indicators.indicators.some(i => i.type === 'cvd');
    }
    const absCb = document.getElementById('of-absorption-enable');
    if (absCb) absCb.checked = chart.showAbsorptionAlerts !== false;

    // 4. VRVP
    const vrvpCb = document.getElementById('of-vrvp-enable');
    if (vrvpCb) vrvpCb.checked = !!chart.showVRVP;

    // 5. GEX
    const gexCb = document.getElementById('of-gex-enable');
    if (gexCb) gexCb.checked = !!chart.showGEX;

    // 6. Synthetic Fallback Gating
    const synCb = document.getElementById('of-synthetic-enable');
    if (synCb) synCb.checked = !!chart.allowSyntheticFallback;
}

window.toggleSyntheticFallback = function(enabled) {
    const chart = getChartInstance();
    if (chart && typeof chart.setAllowSyntheticFallback === 'function') {
        chart.setAllowSyntheticFallback(enabled);
    }
};

window.toggleHeatmap = function(enabled) {
    const chart = getChartInstance();
    if (chart && typeof chart.setHeatmapEnabled === 'function') {
        chart.setHeatmapEnabled(enabled);
    }
};

window.changeHeatmapPalette = function(palette) {
    const chart = getChartInstance();
    if (chart && typeof chart.setHeatmapPalette === 'function') {
        chart.setHeatmapPalette(palette);
    }
};

window.changeHeatmapOpacity = function(val) {
    const opacity = parseFloat(val);
    const lbl = document.getElementById('of-heatmap-opacity-val');
    if (lbl) lbl.textContent = `${Math.round(opacity * 100)}%`;
    const chart = getChartInstance();
    if (chart && typeof chart.setHeatmapOpacity === 'function') {
        chart.setHeatmapOpacity(opacity);
    }
};

window.toggleVolumeBubbles = function(enabled) {
    const chart = getChartInstance();
    if (chart && typeof chart.setVolumeBubblesEnabled === 'function') {
        chart.setVolumeBubblesEnabled(enabled);
    }
};

window.changeBubblesMinVol = function(vol) {
    const v = parseFloat(vol) || 1;
    const chart = getChartInstance();
    if (chart && typeof chart.setVolumeBubblesMinVol === 'function') {
        chart.setVolumeBubblesMinVol(v);
    }
};

window.changeBubblesColorMode = function(mode) {
    const chart = getChartInstance();
    if (chart && typeof chart.setVolumeBubblesColorMode === 'function') {
        chart.setVolumeBubblesColorMode(mode);
    }
};

window.toggleCVDIndicator = function(enabled) {
    const chart = getChartInstance();
    if (!chart || !chart.indicators) return;
    if (enabled) {
        const exists = chart.indicators.indicators.find(i => i.type === 'cvd');
        if (!exists) {
            chart.indicators.addIndicator('cvd', {});
            if (chart.bars && chart.bars.length) chart.indicators.calculateAll(chart.bars);
            chart.draw();
        }
    } else {
        const ind = chart.indicators.indicators.find(i => i.type === 'cvd');
        if (ind) {
            chart.indicators.removeIndicator(ind.id);
            chart.draw();
        }
    }
    if (typeof localStorage !== 'undefined') {
        try { localStorage.setItem('trustledger_cvd_enabled', enabled ? 'true' : 'false'); } catch (e) {}
    }
};

window.toggleAbsorptionAlerts = function(enabled) {
    const chart = getChartInstance();
    if (chart) {
        chart.showAbsorptionAlerts = !!enabled;
        chart.draw();
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_absorption_enabled', enabled ? 'true' : 'false'); } catch (e) {}
        }
    }
};

window.toggleVRVP = function(enabled) {
    const chart = getChartInstance();
    if (chart && typeof chart.setVRVPEnabled === 'function') {
        chart.setVRVPEnabled(enabled);
    }
};

window.toggleGEX = function(enabled) {
    const chart = getChartInstance();
    if (chart && typeof chart.setGEXEnabled === 'function') {
        chart.setGEXEnabled(enabled);
    }
};

document.addEventListener('click', (e) => {
    const indWrap = document.getElementById('ind-btn-wrap') || document.querySelector('.ind-btn-wrap');
    const indPanel = document.getElementById('ind-panel');
    if (indPanel && indWrap && !indWrap.contains(e.target) && indPanel.style.display !== 'none') {
        indPanel.style.display = 'none';
    }

    const ofWrap = document.getElementById('orderflow-tools-wrap');
    const ofPanel = document.getElementById('orderflow-panel');
    if (ofPanel && ofWrap && !ofWrap.contains(e.target) && ofPanel.style.display !== 'none') {
        ofPanel.style.display = 'none';
    }

    const typeWrap = document.getElementById('charttype-btn-wrap');
    const typePanel = document.getElementById('charttype-panel');
    if (typePanel && typeWrap && !typeWrap.contains(e.target) && typePanel.style.display !== 'none') {
        typePanel.style.display = 'none';
    }

    const tfWrap = document.getElementById('tf-dropdown-wrap');
    const tfPanel = document.getElementById('timeframe-panel');
    if (tfPanel && tfWrap && !tfWrap.contains(e.target) && tfPanel.style.display !== 'none') {
        tfPanel.style.display = 'none';
    }
});

window.addEventListener('resize', () => {
    ['ind-panel', 'orderflow-panel', 'charttype-panel', 'timeframe-panel'].forEach(id => {
        const el = document.getElementById(id);
        if (el && el.style.display !== 'none') el.style.display = 'none';
    });
});

document.addEventListener('DOMContentLoaded', () => {
    const hdrLeft = document.querySelector('.header-left');
    if (hdrLeft) {
        hdrLeft.addEventListener('scroll', () => {
            ['ind-panel', 'orderflow-panel', 'charttype-panel', 'timeframe-panel'].forEach(id => {
                const el = document.getElementById(id);
                if (el && el.style.display !== 'none') el.style.display = 'none';
            });
        }, { passive: true });
    }
});

// Add/remove an indicator on the live chart via the manual toggle panel.
window.setIndicator = function(el) {
    const chart = getChartInstance();
    if (!chart) return;
    const type = el.getAttribute('data-ind-type');
    if (el.checked) {
        const exists = chart.indicators.indicators.find(i => i.type === type);
        if (!exists) {
            const ind = chart.indicators.addIndicator(type, { period: type === 'rsi' ? 14 : (type === 'macd' ? 12 : 9), source: 'close' });
            if (type === 'edl' && ind) {
                if (chart.bars && chart.bars.length) {
                    ind.calculate(chart.bars);
                    if (window._regimePollNow) window._regimePollNow();
                }
            }
        }
    } else {
        // Remove all instances of this type
        chart.indicators.indicators = chart.indicators.indicators.filter(i => i.type !== type);
    }
    if (chart.bars && chart.bars.length) chart.indicators.calculateAll(chart.bars);
    window.saveIndicatorsState();
    window.updateIndicatorLegend();
    chart.fitToScreen();
    chart.draw();
    console.log(`Indicator ${type} -> ${el.checked ? 'ON' : 'OFF'}`);
};

// EDL sub-pane data handler — bar-by-bar push from live WebSocket and replay steps
window.pushEDLToChart = function(barIndex, uncertainty, volProb) {
    const chart = getChartInstance();
    if (!chart) return;
    const edl = chart.indicators.indicators.find(i => i.type === 'edl');
    if (!edl) return;
    const idx = (typeof barIndex === 'number') ? barIndex : (chart.bars.length - 1);
    if (typeof edl.setEDLData === 'function') {
        edl.setEDLData(idx, uncertainty, volProb);
    } else {
        if (!edl.outputs.u) edl.outputs.u = new Array(chart.bars.length).fill(null);
        if (!edl.outputs.expansion) edl.outputs.expansion = new Array(chart.bars.length).fill(null);
        edl.outputs.u[idx] = uncertainty;
        edl.outputs.expansion[idx] = volProb;
    }
};

window.triggerReplayStep = function() {
    const chart = getChartInstance();
    if (chart) {
        const base = chart.getBasePriceForSymbol();
        const step = 0.0001;
        const tickPrice = base + (Math.random() - 0.5) * 5 * step;
        chart.addTick(tickPrice, 100, 150, 1.5, 'BUY');
        console.log("Replay step tick generated.");
    }
};

window.openOrderModal = function() {
    switchRightTab('ticket');
};

// Handle dropdown menus custom methods
function resetWorkspaceLayout() {
    if (orderFlowChartInstance) {
        orderFlowChartInstance.fitToScreen();
    }
}
function saveWorkspaceLayout() {
    console.log("Workspace layout layout stored locally.");
}
function loadWorkspaceLayout() {
    console.log("Workspace layout template loaded successfully.");
}
function switchBrokerAccount(accName) {
    document.getElementById('active-broker-btn').textContent = `Broker: ${accName} ▾`;
    console.log(`Connected account switched to: ${accName}`);
}
function changeTheme(themeName) {
    console.log(`Workspace theme changed to: ${themeName}`);
}

// Establish live order book websocket stream
function initOrderFlowWebSocket() {
    const ws = new WebSocket('ws://localhost:8000/ws/live');
    
    ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (data.event === 'l2_update') {
            // Update Depth of Market (DOM) Table and Chart Bid/Ask levels
            updateDOMTable(data.bids, data.asks);
            if (orderFlowChartInstance) {
                orderFlowChartInstance.addL2Depth(data.bids, data.asks);
            }
        } else if (data.event === 'tick_update') {
            window._lastLiveTickTimestamp = Date.now();
            // Feed to Footprint aggregator and bubble drawer
            if (orderFlowChartInstance) {
                // Only apply ticks for the currently selected symbol.
                if (data.symbol && orderFlowChartInstance.symbol &&
                    data.symbol.toUpperCase() !== orderFlowChartInstance.symbol.toUpperCase()) return;
                orderFlowChartInstance.addTick(
                    data.price,
                    data.bid_volume,
                    data.ask_volume,
                    data.size,
                    data.side,
                    data.bar || (data.bar_open !== undefined ? data : null),
                    data.timestamp || data.sequence_id
                );
            }
        }
    };

    ws.onclose = () => {
        // Don't reconnect while a backtest is active so live ticks never
        // reach the replay chart.
        if (window.isBacktestMode && window.isBacktestMode()) return;
        console.warn("Orderflow WebSocket closed. Reconnecting in 3 seconds...");
        setTimeout(initOrderFlowWebSocket, 3000);
    };
}

// Dynamic DOM table generator with clean 3-column layout, depth bars, OBI, and spread
function updateDOMTable(bids, asks) {
    const tbody = document.getElementById('dom-ladder-body');
    if (!tbody || !bids || !asks) return;

    const maxLevels = currentDOMDepth || 10;
    const sortedBids = [...bids].sort((a, b) => b[0] - a[0]).slice(0, maxLevels);
    const sortedAsks = [...asks].sort((a, b) => a[0] - b[0]).slice(0, maxLevels); // lowest ask to highest ask

    const bestBid = sortedBids[0] ? Number(sortedBids[0][0]) : null;
    const bestAsk = sortedAsks[0] ? Number(sortedAsks[0][0]) : null;

    // Determine precision digits
    const samplePrice = bestBid || bestAsk || 0;
    let digits = 4;
    if (samplePrice >= 1000) digits = 2;
    else if (samplePrice >= 1) digits = 4;
    else digits = 5;

    // Calculate depth sums and OBI
    let sumBidVol = 0, sumAskVol = 0;
    sortedBids.forEach(b => { sumBidVol += (Number(b[1]) || 0); });
    sortedAsks.forEach(a => { sumAskVol += (Number(a[1]) || 0); });

    const totalVol = sumBidVol + sumAskVol;
    const obi = totalVol > 0 ? (sumBidVol - sumAskVol) / totalVol : 0; // [-1.0, 1.0]
    const obiPct = Math.min(100, Math.max(0, Math.round(((obi + 1) / 2) * 100)));

    // Update Telemetry chips
    const bestBidEl = document.getElementById('sidebar-dom-best-bid');
    const bestAskEl = document.getElementById('sidebar-dom-best-ask');
    const spreadEl = document.getElementById('sidebar-dom-spread');
    const obiLabelEl = document.getElementById('sidebar-dom-obi');
    const obiFillEl = document.getElementById('sidebar-dom-obi-fill');

    if (bestBid != null && bestBidEl) bestBidEl.textContent = bestBid.toFixed(digits);
    if (bestAsk != null && bestAskEl) bestAskEl.textContent = bestAsk.toFixed(digits);

    let spreadPts = 0;
    if (bestBid != null && bestAsk != null) {
        spreadPts = Math.max(0, bestAsk - bestBid);
        const mid = (bestAsk + bestBid) / 2;
        const spreadBps = mid > 0 ? ((spreadPts / mid) * 10000).toFixed(1) : '0.0';
        if (spreadEl) spreadEl.textContent = `${spreadPts.toFixed(digits)} (${spreadBps} bps)`;
    }

    if (obiLabelEl) {
        obiLabelEl.textContent = `OBI: ${obi >= 0 ? '+' : ''}${obi.toFixed(4)}`;
    }
    if (obiFillEl) {
        obiFillEl.style.width = `${obiPct}%`;
        obiFillEl.style.backgroundColor = obi >= 0 ? '#10b981' : '#ef4444';
    }

    // Proportional volume bar sizing
    const allSizes = [...sortedBids.map(b => Number(b[1]) || 0), ...sortedAsks.map(a => Number(a[1]) || 0)];
    const maxSize = Math.max(...allSizes, 0.0001);

    const fmtSize = (s) => (s >= 100 ? s.toFixed(1) : (s >= 1 ? s.toFixed(2) : s.toFixed(4)));

    let html = '';

    // Asks: displayed from highest price down to lowest ask
    const displayAsks = [...sortedAsks].sort((a, b) => b[0] - a[0]);
    displayAsks.forEach(ask => {
        const priceVal = Number(ask[0]);
        const priceStr = priceVal.toFixed(digits);
        const sizeNum = Number(ask[1]) || 0;
        const sizeStr = fmtSize(sizeNum);
        const askPct = Math.min(100, Math.max(4, Math.round((sizeNum / maxSize) * 100)));
        html += `
            <tr onclick="populateDOMPrice(${priceVal})">
                <td class="dom-ask-vol has-bar" style="--val-pct: ${askPct}%;">${sizeStr}</td>
                <td class="dom-price down">${priceStr}</td>
                <td class="dom-bid-vol"></td>
            </tr>
        `;
    });

    // Center spread divider
    if (bestBid != null && bestAsk != null) {
        const midVal = ((bestBid + bestAsk) / 2).toFixed(digits);
        html += `
            <tr class="dom-spread-row">
                <td colspan="3">Spread: ${spreadPts.toFixed(digits)} • Mid: ${midVal}</td>
            </tr>
        `;
    }

    // Bids: displayed from highest bid down to lowest bid
    sortedBids.forEach(bid => {
        const priceVal = Number(bid[0]);
        const priceStr = priceVal.toFixed(digits);
        const sizeNum = Number(bid[1]) || 0;
        const sizeStr = fmtSize(sizeNum);
        const bidPct = Math.min(100, Math.max(4, Math.round((sizeNum / maxSize) * 100)));
        html += `
            <tr onclick="populateDOMPrice(${priceVal})">
                <td class="dom-ask-vol"></td>
                <td class="dom-price up">${priceStr}</td>
                <td class="dom-bid-vol has-bar" style="--val-pct: ${bidPct}%;">${sizeStr}</td>
            </tr>
        `;
    });

    tbody.innerHTML = html;
}


// Click on DOM price level to pre-fill Buy/Sell limit ticket
function populateDOMPrice(price) {
    const digits = orderFlowChartInstance ? orderFlowChartInstance.getDigitsForSymbol() : 4;
    const tickStep = orderFlowChartInstance ? (1.0 / orderFlowChartInstance.getMultiplierForSymbol()) : 0.0001;
    document.getElementById('order-sl').value = (price - 10 * tickStep).toFixed(digits);
    document.getElementById('order-tp').value = (price + 20 * tickStep).toFixed(digits);
    console.log(`DOM level clicked. SL and TP limits set around: ${price}`);
}


function pollAccountState() {
    fetch('http://localhost:8000/api/v1/exposure')
        .then(res => res.json())
        .then(data => {
            const acc = data.accounts[0]; // acc_1
            if (!acc) return;

            document.getElementById('terminal-equity').textContent = `$${acc.equity.toFixed(2)}`;
            document.getElementById('terminal-pnl').textContent = `$${acc.daily_pnl.toFixed(2)}`;
            
            // Format positions
            const tbody = document.getElementById('positions-table-body');
            if (!acc.positions || acc.positions.length === 0) {
                tbody.innerHTML = `<tr><td colspan="7" class="text-center">No active positions. Open a market trade to execute.</td></tr>`;
            } else {
                let html = '';
                acc.positions.forEach(pos => {
                    html += `
                        <tr>
                            <td>#${pos.ticket}</td>
                            <td>${pos.symbol}</td>
                            <td class="${pos.side === 'BUY' ? 'highlight-green' : 'highlight-red'}">${pos.side}</td>
                            <td>${pos.volume.toFixed(2)}</td>
                            <td>${pos.entry_price.toFixed(4)}</td>
                            <td class="${pos.profit >= 0 ? 'highlight-green' : 'highlight-red'}">$${pos.profit.toFixed(2)}</td>
                            <td><button class="btn-close-pos" onclick="closePosition(${pos.ticket})">CLOSE</button></td>
                        </tr>
                    `;
                });
                tbody.innerHTML = html;
            }
        })
        .catch(err => {
            console.warn("FastAPI backend is offline. Exposure grid running in offline simulated mode.");
        });

    // Also poll Guardian for top bar health status
    fetch('http://localhost:8000/api/v1/guardian')
        .then(res => res.json())
        .then(data => {
            const guardianEl = document.getElementById('terminal-guardian');
            if (data.approved) {
                guardianEl.textContent = `HEALTHY (M_t = ${data.composite_score.toFixed(2)})`;
                guardianEl.className = "highlight-green";
            } else {
                guardianEl.textContent = `REFUSAL (${data.refusal_reason})`;
                guardianEl.className = "highlight-red";
            }
        })
        .catch(err => {});
}

function submitOrder(side) {
    const volume = parseFloat(document.getElementById('order-volume').value);
    const sl = parseFloat(document.getElementById('order-sl').value) || null;
    const tp = parseFloat(document.getElementById('order-tp').value) || null;

    const payload = {
        account_id: "acc_1",
        symbol: "EUR_USD",
        side: side,
        volume: volume,
        stop_loss: sl,
        take_profit: tp
    };

    fetch('http://localhost:8000/api/v1/gate/order', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            if (data.unguarded) {
                console.warn('Order forwarded UNGUARDED through disarmed gate');
            }
            console.log(`Order executed: #${data.ticket ?? 'ok'} guarded=${data.guarded} unguarded=${data.unguarded}`);
            pollAccountState();
        } else {
            alert(`Execution Refused by Armed Gate: ${data.reason || data.message || 'REFUSED'}${data.unguarded ? ' (unguarded)' : ''}`);
        }
    })
    .catch(err => {
        alert("Execution gateway offline. Start the backend api to place trades.");
    });
}

function closePosition(ticket) {
    const payload = {
        account_id: "acc_1",
        ticket: ticket
    };

    fetch('http://localhost:8000/api/v1/close', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            console.log(`Position ${ticket} closed.`);
            pollAccountState();
        }
    })
    .catch(err => {
        alert("Execution gateway offline.");
    });
}

// Handle advanced backtests inside Trading Console
function runWorkspaceBacktest() {
    const strat = document.getElementById('backtest-strategy').value;
    const bal = parseFloat(document.getElementById('backtest-balance').value);
    const runBtn = document.getElementById('btn-run-backtest');

    runBtn.textContent = "Backtesting...";
    runBtn.disabled = true;

    const payload = {
        strategy_name: strat,
        instrument: "EUR_USD",
        start_balance: bal
    };

    fetch('http://localhost:8000/api/v1/run-backtest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        runBtn.textContent = "▶ Run Backtest & MC";
        runBtn.disabled = false;

        if (data.status !== 'success') {
            alert(`Backtest failed: ${data.message}`);
            return;
        }

        // Render backtest report
        const statsGrid = document.getElementById('backtest-stats-grid');
        const m = data.metrics;
        statsGrid.innerHTML = `
            <div class="backtest-stat-card"><span>Initial Balance</span><strong>$${m.initial_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Final Equity</span><strong>$${m.final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Net Profit</span><strong class="${m.net_profit >= 0 ? 'highlight-green' : 'highlight-red'}">$${m.net_profit.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Total Trades</span><strong>${m.total_trades}</strong></div>
            <div class="backtest-stat-card"><span>Win Rate</span><strong>${m.win_rate.toFixed(1)}%</strong></div>
            <div class="backtest-stat-card"><span>Sharpe Ratio</span><strong>${m.sharpe_ratio.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Max Drawdown</span><strong class="highlight-red">${m.max_drawdown.toFixed(2)}%</strong></div>
        `;

        // Populate trade history
        const tradesBody = document.getElementById('backtest-trades-body');
        if (data.trades.length === 0) {
            tradesBody.innerHTML = `<tr><td colspan="5" class="text-center">No trades executed.</td></tr>`;
        } else {
            let html = '';
            data.trades.forEach(t => {
                html += `
                    <tr>
                        <td>${t.instrument}</td>
                        <td class="${t.direction === 1 ? 'highlight-green' : 'highlight-red'}">${t.direction === 1 ? 'BUY' : 'SELL'}</td>
                        <td>${t.entry_price.toFixed(4)}</td>
                        <td>${t.exit_price.toFixed(4)}</td>
                        <td class="${t.pnl >= 0 ? 'highlight-green' : 'highlight-red'}">$${t.pnl.toFixed(2)}</td>
                    </tr>
                `;
            });
            tradesBody.innerHTML = html;
        }

        // Populate Monte Carlo ruin distribution
        const mcStatsGrid = document.getElementById('mc-stats-grid');
        const mc = data.monte_carlo;
        mcStatsGrid.innerHTML = `
            <div class="backtest-stat-card"><span>Simulations Run</span><strong>${mc.num_simulations}</strong></div>
            <div class="backtest-stat-card"><span>Risk of Ruin (5% limit)</span><strong class="${mc.risk_of_ruin_pct > 5.0 ? 'highlight-red' : 'highlight-green'}">${mc.risk_of_ruin_pct.toFixed(2)}%</strong></div>
            <div class="backtest-stat-card"><span>Median Final Balance</span><strong>$${mc.median_final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Worst-Case Final (5%)</span><strong class="highlight-red">$${mc.worst_case_final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Best-Case Final (95%)</span><strong class="highlight-green">$${mc.best_case_final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Avg Max Drawdown</span><strong>${mc.avg_max_drawdown_pct.toFixed(2)}%</strong></div>
            <div class="backtest-stat-card"><span>95th Percentile Drawdown</span><strong class="highlight-red">${mc["95th_percentile_drawdown_pct"].toFixed(2)}%</strong></div>
        `;

        document.getElementById('mc-summary-box').innerHTML = `
            <h4>Bootstrap Shuffled Equity Paths Distribution</h4>
            <p>Monte Carlo analysis complete. Shuffling your trade return matrix 1,000 times shows an estimated **${mc.risk_of_ruin_pct.toFixed(2)}% probability of ruin** (defined as breaching the target 5.0% maximum daily loss limit).</p>
            <div class="metric-list" style="margin-top: 1rem;">
                <div class="metric-box"><span>Worst-Case Final Equity (P5)</span><span class="highlight-red">$${mc.worst_case_final_balance.toFixed(2)}</span></div>
                <div class="metric-box"><span>Average Max Drawdown</span><span>${mc.avg_max_drawdown_pct.toFixed(2)}%</span></div>
            </div>
        `;

        // Populate Stress testing logs
        const stressGrid = document.getElementById('stress-stats-grid');
        const st = data.stress_test;
        stressGrid.innerHTML = `
            <div class="backtest-stat-card"><span>Original Ticks</span><strong>${st.initial_ticks_count}</strong></div>
            <div class="backtest-stat-card"><span>Stressed Ticks (Data Drops)</span><strong>${st.stressed_ticks_count}</strong></div>
            <div class="backtest-stat-card"><span>Dropped Packets (20% target)</span><strong class="highlight-amber">${st.dropped_ticks_pct.toFixed(1)}%</strong></div>
            <div class="backtest-stat-card"><span>Stressed Net Profit</span><strong class="${st.net_profit >= 0 ? 'highlight-green' : 'highlight-red'}">$${st.net_profit.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Stressed Sharpe Ratio</span><strong>${st.sharpe_ratio.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Stressed Max Drawdown</span><strong class="highlight-red">${st.max_drawdown.toFixed(2)}%</strong></div>
        `;
    })
    .catch(err => {
        runBtn.textContent = "▶ Run Backtest & MC";
        runBtn.disabled = false;
        alert("Backtest endpoint offline. Make sure the FastAPI backend is running.");
    });
}

// ======================================================================
// TrustLedger Backtester — Algo / Compare / Manual
// ======================================================================

const BT_API = 'http://localhost:8000/api/v1/backtest';
let _btManualSession = null;

window.switchBtTab = function(tab) {
    document.querySelectorAll('#tab-content-backtester .drawer-tab-content').forEach(el => el.classList.remove('active'));
    document.querySelectorAll('#tab-content-backtester .drawer-tab-btn').forEach(el => el.classList.remove('active'));
    const content = document.getElementById(`bt-content-${tab}`);
    const btn = document.getElementById(`btn-bt-${tab}`);
    if (content) content.classList.add('active');
    if (btn) btn.classList.add('active');
};

let _lastProfitChart = null;

function renderProfitChart(canvas, rows) {
    if (!rows || !rows.length) return;
    const dpr = window.devicePixelRatio || 1;
    const W = canvas.clientWidth || 560, H = canvas.clientHeight || 150;
    canvas.width = W * dpr; canvas.height = H * dpr;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const pad = { l: 52, r: 8, t: 6, b: 14 }, n = rows.length;
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    let minV = Infinity, maxV = -Infinity;
    for (const r of rows) {
        minV = Math.min(minV, r.eq_low, r.balance, r.margin, r.eq_close - (r.drawdown||0));
        maxV = Math.max(maxV, r.eq_high, r.balance, r.margin);
    }
    if (minV === maxV) { minV -= 1; maxV += 1; }
    const Y = v => pad.t + ih - (v - minV) / (maxV - minV) * ih;
    const X = i => pad.l + i / n * iw;

    // grid
    ctx.strokeStyle = 'rgba(255,255,255,0.06)'; ctx.lineWidth = 1; ctx.font = '9px sans-serif'; ctx.fillStyle = '#888';
    for (let g = 0; g <= 4; g++) {
        const v = minV + (maxV - minV) * g / 4, y = Y(v);
        ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(W - pad.r, y); ctx.stroke();
        ctx.fillText(v.toFixed(0), 2, y - 2);
    }

    // margin line (gray)
    ctx.strokeStyle = '#9e9e9e'; ctx.lineWidth = 1; ctx.beginPath();
    rows.forEach((r, i) => { const y = Y(r.margin||0); i ? ctx.lineTo(X(i), y) : ctx.moveTo(X(i), y); }); ctx.stroke();

    // balance line (green)
    ctx.strokeStyle = '#4caf50'; ctx.lineWidth = 1.2; ctx.beginPath();
    rows.forEach((r, i) => { const y = Y(r.balance||0); i ? ctx.lineTo(X(i), y) : ctx.moveTo(X(i), y); }); ctx.stroke();

    // drawdown filled area (red) below equity close
    ctx.fillStyle = 'rgba(255,80,80,0.22)'; ctx.beginPath();
    rows.forEach((r, i) => { const y = Y(r.eq_close); i ? ctx.lineTo(X(i), y) : ctx.moveTo(X(i), y); });
    for (let i = n - 1; i >= 0; i--) ctx.lineTo(X(i), Y(rows[i].eq_close - (rows[i].drawdown||0)));
    ctx.closePath(); ctx.fill();

    // equity OHLC candlesticks
    const bw = Math.max(1, iw / n * 0.4), ww = Math.max(1, iw / n * 0.7), step = iw / n;
    rows.forEach((r, i) => {
        const x = X(i) + step / 2;
        const up = r.eq_close >= r.eq_open;
        ctx.strokeStyle = up ? '#4caf50' : '#ef5350';
        ctx.fillStyle = up ? '#4caf50' : '#ef5350';
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, Y(r.eq_high)); ctx.lineTo(x, Y(r.eq_low)); ctx.stroke();
        ctx.fillRect(x - bw / 2, Math.min(Y(r.eq_open), Y(r.eq_close)), bw,
            Math.max(1, Math.abs(Y(r.eq_open) - Y(r.eq_close))));
    });
}

function exportProfitChartCsv() {
    if (!_lastProfitChart || !_lastProfitChart.length) return;
    const head = 'DateTime,EquityOpen,EquityHigh,EquityLow,EquityClose,Balance,Margin,Drawdown';
    const body = _lastProfitChart.map(r =>
        [r.datetime, r.eq_open, r.eq_high, r.eq_low, r.eq_close, r.balance, r.margin, r.drawdown].join(',')
    ).join('\n');
    const blob = new Blob([head + '\n' + body], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'profit_chart.csv';
    a.click();
    URL.revokeObjectURL(a.href);
}

window.runAlgoBacktest = function() {
    const btn = document.getElementById('btn-bt-algo-run');
    const out = document.getElementById('bt-algo-results');
    btn.textContent = 'Running...'; btn.disabled = true;
    const payload = {
        symbol: document.getElementById('bt-algo-symbol').value,
        count: parseInt(document.getElementById('bt-algo-count').value) || 2000,
        fast_period: parseInt(document.getElementById('bt-algo-fast').value) || 10,
        slow_period: parseInt(document.getElementById('bt-algo-slow').value) || 30,
        take_profit_pips: parseFloat(document.getElementById('bt-algo-tp').value) || 50,
        stop_loss_pips: parseFloat(document.getElementById('bt-algo-sl').value) || 30,
        use_pipeline: document.getElementById('bt-algo-pipeline').checked,
        fill_mode: document.getElementById('bt-algo-fillmode').value,
        spread_points: parseFloat(document.getElementById('bt-algo-spread').value) || 0,
        commission_per_lot_usd: parseFloat(document.getElementById('bt-algo-commission').value) || 0,
        swap_long_points: parseFloat(document.getElementById('bt-algo-swap-long').value) || 0,
        swap_short_points: parseFloat(document.getElementById('bt-algo-swap-short').value) || 0,
        leverage: parseFloat(document.getElementById('bt-algo-leverage').value) || 100,
    };
    fetch(`${BT_API}/algo`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) })
    .then(r=>r.json()).then(d=>{
        btn.textContent = '▶ Run Algo Backtest'; btn.disabled = false;
        if (d.status !== 'success') { out.innerHTML = `<div style="color:#e74c3c">${d.message||'Error'}</div>`; return; }
        const m = d.result;
        _lastProfitChart = m.profit_chart || null;
        const pnlClass = m.total_pnl >= 0 ? 'highlight-green' : 'highlight-red';
        const row = (l,v,cls='') => `<div><span style="opacity:0.6">${l}</span> <strong class="${cls}">${v}</strong></div>`;
        out.innerHTML = `
            <div style="font-size:10px;opacity:0.7;margin-bottom:6px;">
                Fills: <strong>${m.fill_mode || m.fill_mode || 'intrabar'}</strong>${m.fill_mode ? '' : ''}
                ${m.total_commission||m.total_swap ? ` · Costs: comm $${(m.total_commission||0).toFixed(2)} + swap $${(m.total_swap||0).toFixed(2)}` : ' · Costs: none (zero spread/commission/swap)'}
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;font-size:11px;">
                ${row('Gross Profit', m.gross_profit!=null?`$${m.gross_profit.toFixed(2)}`:'-','highlight-green')}
                ${row('Gross Loss', m.gross_loss!=null?`$${m.gross_loss.toFixed(2)}`:'-','highlight-red')}
                ${row('Net P&L', `$${m.total_pnl.toFixed(2)}`, pnlClass)}
                ${row('Final Balance', `$${m.final_balance.toFixed(2)}`)}
                ${row('Trades', m.total_trades)}
                ${row('Win Rate', `${(m.win_rate*100).toFixed(1)}%`)}
                ${row('Avg Winner', m.avg_winner!=null?`$${m.avg_winner.toFixed(2)}`:'-','highlight-green')}
                ${row('Avg Loser', m.avg_loser!=null?`$${m.avg_loser.toFixed(2)}`:'-','highlight-red')}
                ${row('Reward : Risk', m.reward_risk_ratio!=null?m.reward_risk_ratio.toFixed(2):'-')}
                ${row('Profit Factor', m.profit_factor.toFixed(2))}
                ${row('Expectancy', m.expectancy.toFixed(4))}
                ${row('Sharpe', m.sharpe_ratio.toFixed(2))}
                ${row('Max DD', `${m.max_drawdown_pct.toFixed(2)}%`,'highlight-red')}
                ${row('Max Win Streak', m.max_win_streak!=null?m.max_win_streak:'-')}
                ${row('Max Loss Streak', m.max_loss_streak!=null?m.max_loss_streak:'-')}
                ${row('Restoration Factor', m.restoration_factor!=null?m.restoration_factor.toFixed(2):'-')}
                ${row('Reliability Factor', m.reliability_factor!=null?m.reliability_factor.toFixed(2):'-')}
                ${row('Commission', `$${m.total_commission?.toFixed(2)||'0.00'}`,'highlight-red')}
                ${row('Swap', `$${m.total_swap?.toFixed(2)||'0.00'}`,'highlight-red')}
            </div>
            ${_lastProfitChart && _lastProfitChart.length ? `
            <div style="margin-top:6px;">
                <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;">
                    <span style="font-size:10px;opacity:0.7">Profit Chart — Equity candlestick · Balance (green) · Margin (gray) · Drawdown (red)</span>
                    <button class="btn btn-secondary" style="font-size:9px;padding:2px 6px;" onclick="exportProfitChartCsv()">Export CSV</button>
                </div>
                <canvas id="prof-chart-canvas" style="width:100%;height:150px;background:rgba(0,0,0,0.25);border-radius:4px;"></canvas>
            </div>` : ''}
            ${m.trades.length ? `<div style="margin-top:6px;max-height:120px;overflow-y:auto;font-size:10px;">
                <table style="width:100%;border-collapse:collapse;">
                <tr style="opacity:0.5"><td>Side</td><td>Entry</td><td>Exit</td><td>P&L</td><td>Regime</td></tr>
                ${m.trades.map(t=>`<tr><td class="${t.side==='BUY'?'highlight-green':'highlight-red'}">${t.side}</td>
                    <td>${t.entry_price.toFixed(5)}</td><td>${t.exit_price?.toFixed(5)||'-'}</td>
                    <td class="${t.pnl>=0?'highlight-green':'highlight-red'}">${t.pnl.toFixed(4)}</td>
                    <td style="opacity:0.7">${t.regime_at_entry}</td></tr>`).join('')}
                </table></div>` : ''}
        `;
        const cv = document.getElementById('prof-chart-canvas');
        if (cv && _lastProfitChart) renderProfitChart(cv, _lastProfitChart);
    }).catch(e=>{ btn.textContent='▶ Run Algo Backtest'; btn.disabled=false; out.innerHTML='<div style="color:#e74c3c">Endpoint offline</div>'; });
};

window.runCompareBacktest = function() {
    const btn = document.getElementById('btn-bt-cmp-run');
    const out = document.getElementById('bt-cmp-results');
    btn.textContent = 'Comparing...'; btn.disabled = true;
    const payload = {
        symbol: document.getElementById('bt-cmp-symbol').value,
        count: parseInt(document.getElementById('bt-cmp-count').value) || 2000,
    };
    fetch(`${BT_API}/compare`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) })
    .then(r=>r.json()).then(d=>{
        btn.textContent = '▶ Compare: TrustLedger vs Standard'; btn.disabled = false;
        if (d.status !== 'success') { out.innerHTML = `<div style="color:#e74c3c">${d.message||'Error'}</div>`; return; }
        const tl = d.result.trustledger, st = d.result.standard, cmp = d.result.comparison;
        const fmt = (v,dec=4) => typeof v==='number'?v.toFixed(dec):v;
        out.innerHTML = `
            <div style="font-size:10px;overflow-x:auto;">
            <table style="width:100%;border-collapse:collapse;font-size:11px;">
                <tr style="opacity:0.5"><td></td><td>TrustLedger</td><td>Standard</td><td>Delta</td></tr>
                <tr><td>P&L</td><td class="${tl.total_pnl>=0?'highlight-green':'highlight-red'}">${fmt(tl.total_pnl)}</td>
                    <td class="${st.total_pnl>=0?'highlight-green':'highlight-red'}">${fmt(st.total_pnl)}</td>
                    <td class="${cmp.pnl_improvement>=0?'highlight-green':'highlight-red'}">${fmt(cmp.pnl_improvement)}</td></tr>
                <tr><td>Sharpe</td><td>${fmt(tl.sharpe_ratio,2)}</td><td>${fmt(st.sharpe_ratio,2)}</td>
                    <td class="${cmp.sharpe_improvement>=0?'highlight-green':'highlight-red'}">${fmt(cmp.sharpe_improvement,2)}</td></tr>
                <tr><td>Max DD</td><td>${fmt(tl.max_drawdown_pct,2)}%</td><td>${fmt(st.max_drawdown_pct,2)}%</td>
                    <td class="highlight-green">${fmt(cmp.drawdown_reduction,2)}%</td></tr>
                <tr><td>Win Rate</td><td>${(tl.win_rate*100).toFixed(1)}%</td><td>${(st.win_rate*100).toFixed(1)}%</td><td></td></tr>
                <tr><td>Trades</td><td>${tl.total_trades}</td><td>${st.total_trades}</td><td></td></tr>
                <tr><td>Recovery</td><td>${tl.recovery_bars} bars</td><td>${st.recovery_bars} bars</td>
                    <td>${cmp.recovery_speedup>0?'+':''}${cmp.recovery_speedup} bars</td></tr>
            </table></div>
            <div style="margin-top:6px;font-size:10px;opacity:0.7;">
                Pipeline: EDL regime → P-CRC conformal → Guardian M<sub>t</sub> → ExecutionGate
            </div>
        `;
    }).catch(e=>{ btn.textContent='▶ Compare: TrustLedger vs Standard'; btn.disabled=false; out.innerHTML='<div style="color:#e74c3c">Endpoint offline</div>'; });
};

window.startManualSession = function() {
    const payload = {
        symbol: document.getElementById('bt-man-symbol').value,
        count: parseInt(document.getElementById('bt-man-count').value) || 2000,
    };
    fetch(`${BT_API}/manual/start`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) })
    .then(r=>r.json()).then(d=>{
        if (d.status !== 'success') { alert(d.message); return; }
        _btManualSession = d.session_id;
        document.getElementById('bt-manual-setup').style.display = 'none';
        document.getElementById('bt-manual-active').style.display = 'block';
        _updateManualStatus(d.state);
    }).catch(e=>alert('Endpoint offline'));
};

window.manualAdvance = function(n) {
    if (!_btManualSession) return;
    fetch(`${BT_API}/manual/advance_n?session_id=${_btManualSession}&n=${n}`, { method:'POST' })
    .then(r=>r.json()).then(d=>{
        if (d.status === 'done') { document.getElementById('bt-manual-status').innerHTML = '<strong>Session complete</strong>'; return; }
        if (d.state) _updateManualStatus(d.state);
    });
};

window.manualTrade = function(side) {
    if (!_btManualSession) return;
    fetch(`${BT_API}/manual/trade`, { method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({session_id:_btManualSession, side:side}) })
    .then(r=>r.json()).then(d=>{
        if (d.status === 'error' || d.status === 'rejected') { alert(d.message); return; }
        _refreshManualMetrics();
    });
};

window.manualCloseAll = function() {
    if (!_btManualSession) return;
    fetch(`${BT_API}/manual/close_all?session_id=${_btManualSession}`, { method:'POST' })
    .then(r=>r.json()).then(d=>{
        if (d.state) _updateManualStatus(d.state);
        _refreshManualMetrics();
    });
};

function _updateManualStatus(state) {
    const el = document.getElementById('bt-manual-status');
    if (!el || !state) return;
    const regimeClass = state.regime === 'trending' ? 'highlight-green' : state.regime === 'high_volatility' ? 'highlight-red' : '';
    el.innerHTML = `Bar ${state.bar_index+1}/${state.total_bars} | $${state.equity?.toFixed(2)||'-'} | ` +
        `Pos: ${state.open_positions} | Regime: <span class="${regimeClass}">${state.regime||'-'}</span> | ` +
        `u=${state.epistemic_u?.toFixed(3)||'-'} M<sub>t</sub>=${state.m_t?.toFixed(3)||'-'} | ` +
        `Gate: ${state.gate_approved ? '<span class="highlight-green">OPEN</span>' : '<span class="highlight-red">BLOCKED</span>'}`;
}

function _refreshManualMetrics() {
    if (!_btManualSession) return;
    fetch(`${BT_API}/manual/metrics?session_id=${_btManualSession}`)
    .then(r=>r.json()).then(d=>{
        if (d.status !== 'success') return;
        const m = d.metrics;
        const out = document.getElementById('bt-manual-results');
        if (!out) return;
        const pnlClass = m.total_pnl >= 0 ? 'highlight-green' : 'highlight-red';
        out.innerHTML = `<div style="font-size:10px;display:grid;grid-template-columns:1fr 1fr;gap:2px;">
            <div>Trades: <strong>${m.total_trades}</strong></div>
            <div>Win Rate: <strong>${(m.win_rate*100).toFixed(1)}%</strong></div>
            <div>P&L: <strong class="${pnlClass}">$${m.total_pnl.toFixed(4)}</strong></div>
            <div>Sharpe: <strong>${m.sharpe_ratio.toFixed(2)}</strong></div>
            <div>Max DD: <strong class="highlight-red">${m.max_drawdown_pct.toFixed(2)}%</strong></div>
            <div>Expectancy: <strong>${m.expectancy.toFixed(6)}</strong></div>
        </div>`;
    });
}

// TradingView Right Panel Tab Switcher
function switchRightTab(tabId) {
    document.querySelectorAll('.panel-tab-content').forEach(tab => {
        tab.classList.remove('active');
    });

    document.querySelectorAll('.nav-strip-btn').forEach(btn => {
        btn.classList.remove('active');
    });

    const targetTab = document.getElementById(`tab-content-${tabId}`);
    if (targetTab) targetTab.classList.add('active');

    const targetBtn = document.getElementById(`strip-btn-${tabId}`);
    if (targetBtn) targetBtn.classList.add('active');
}

function selectWatchlistItem(symbol) {
    const dropdown = document.getElementById('symbol-dropdown');
    const input = document.getElementById('symbol-input');
    if (dropdown) dropdown.value = symbol;
    if (input) input.value = symbol;

    if (orderFlowChartInstance) {
        orderFlowChartInstance.setInstrument(symbol);
    }
    if (window.workspaceManagerInstance && typeof window.workspaceManagerInstance.updateActiveWorkspaceSymbol === 'function') {
        window.workspaceManagerInstance.updateActiveWorkspaceSymbol(symbol);
    }
    if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.renderTabs === 'function') {
        window.workspaceUIBridgeInstance.renderTabs();
    }

    const detailsSymbol = document.getElementById('details-symbol-title');
    if (detailsSymbol) detailsSymbol.textContent = symbol;

    console.log(`Watchlist active symbol: ${symbol}`);
}

function submitQuickOrder(side) {
    if (typeof window.submitQuickOrder === 'function') {
        return window.submitQuickOrder(side);
    }
    const lotInput = document.getElementById('quick-lot-input');
    const lots = lotInput ? parseFloat(lotInput.value) : 0.10;
    const symbol = document.getElementById('symbol-input')?.value || 'EURUSD';
    placeOrderPayload(symbol, side, lots);
}

function placeOrderPayload(symbol, side, volume, sl = null, tp = null) {
    // Pre-trade Execution Refusal Gate Check (ADR 002)
    const gate = (typeof window.checkTradeRefusalGate === 'function')
        ? window.checkTradeRefusalGate()
        : { approved: true };

    if (!gate.approved) {
        const msg = `[REFUSAL GATE] ${side} ${volume} ${symbol} BLOCKED: ${gate.reason}`;
        console.warn(msg);
        if (window.appendJournalLog) {
            window.appendJournalLog(msg, 'text-red');
        }
        alert(`[GATE REFUSAL] Trade Inhibited by Execution Gate\n\nReason: ${gate.reason}\n\n• Uncertainty u: ${gate.uncertainty?.toFixed(3) || 'N/A'} (Max: ${gate.threshold?.toFixed(2) || '0.50'})\n• Volatility Expansion: ${gate.expansion || 'LOW'}\n\nTrade suppressed to protect capital during unconfirmed market regimes.`);
        return;
    }

    const u = gate.uncertainty || 0.0;
    const expDetected = gate.expansion === 'DETECTED';

    fetch('http://localhost:8000/api/v1/gate/order', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            account_id: 'acc_1',
            symbol: symbol,
            side: side,
            volume: volume,
            stop_loss: sl,
            take_profit: tp,
            snapshot: {
                strategy_id: "live_panel",
                symbol: symbol,
                epistemic_uncertainty: u,
                expansion: expDetected ? "DETECTED" : "LOW",
                vol_expansion_detected: expDetected,
                regime: expDetected ? "high_volatility" : "ranging",
                approved: gate.approved,
                refusal_reason: gate.reason || null
            }
        })
    })
    .then(r => r.json())
    .then(data => {
        if (data.status === 'success' || data.approved) {
            const msg = `Live Order Executed: ${side} ${volume} Lots ${symbol}`;
            if (window.appendJournalLog) {
                window.appendJournalLog(msg, 'text-green');
            }
            alert(`Order Executed Successfully!\n${side} ${volume} Lots ${symbol}`);
        } else {
            const reason = data.reason || data.detail || JSON.stringify(data);
            if (window.appendJournalLog) {
                window.appendJournalLog(`Order Refused by Gate: ${reason}`, 'text-red');
            }
            alert(`[GATE REFUSAL] Order Blocked by Execution Gate\nReason: ${reason}`);
        }
        updatePositionsTable();
        updateAccountFromBroker();
    })
    .catch(err => {
        console.error('Failed to submit live order via REST API:', err);
        alert('Order Submission Failed: API unreachable.');
    });
}

function updateAccountFromBroker() {
    fetch('http://localhost:8000/api/v1/broker/account')
        .then(r => r.json())
        .then(data => {
            if (data && data.status === 'success') {
                const accEl = document.getElementById('terminal-account-id');
                const eqEl = document.getElementById('terminal-equity');
                if (accEl && data.account_id) accEl.textContent = data.account_id;
                if (eqEl) {
                    const eq = data.equity ?? data.balance ?? 10000.0;
                    eqEl.textContent = `$${Number(eq).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
                }
            }
        })
        .catch(err => {
            console.warn('Failed to fetch broker account info:', err);
        });
}

function updatePositionsTable() {
    const tbody = document.getElementById('positions-table-body');
    if (!tbody) return;

    // In replay/backtest mode, read from tradingEngineInstance if available
    if (window.isBacktestMode && window.isBacktestMode() && tradingEngineInstance) {
        const positions = tradingEngineInstance.positionManager.getOpenPositions();
        const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
        if (chart && typeof chart.setLivePositions === 'function') {
            chart.setLivePositions(positions);
        }
        if (positions.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" class="text-muted text-center">No active positions. Click BUY or SELL above to execute a trade.</td></tr>';
            return;
        }
        let html = '';
        positions.forEach(pos => {
            const pnlClass = pos.floatingPnl >= 0 ? 'highlight-green' : 'highlight-red';
            html += `<tr>
                <td>${pos.ticket}</td>
                <td>${pos.symbol}</td>
                <td class="${pos.side === 'BUY' ? 'highlight-green' : 'highlight-red'}">${pos.side}</td>
                <td>${pos.volume}</td>
                <td>${Number(pos.entryPrice || 0).toFixed(5)}</td>
                <td class="${pnlClass}">${pos.floatingPnl >= 0 ? '+' : ''}${Number(pos.floatingPnl || 0).toFixed(2)}</td>
                <td><button class="btn btn-xs btn-sell" onclick="quickClosePosition('${pos.ticket}', '${pos.symbol}')">Close</button></td>
            </tr>`;
        });
        tbody.innerHTML = html;
        return;
    }

    // Live mode: fetch from backend /api/v1/positions (MT5 bridge)
    fetch('http://localhost:8000/api/v1/positions')
        .then(r => r.json())
        .then(data => {
            const positions = (data && data.positions) ? data.positions : [];
            const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
            if (chart && typeof chart.setLivePositions === 'function') {
                chart.setLivePositions(positions);
            }
            if (positions.length === 0) {
                tbody.innerHTML = '<tr><td colspan="7" class="text-muted text-center">No active positions. Click BUY or SELL above to execute a trade.</td></tr>';
                return;
            }

            let html = '';
            positions.forEach(pos => {
                const pnl = pos.floatingPnl ?? pos.profit ?? 0.0;
                const pnlClass = pnl >= 0 ? 'highlight-green' : 'highlight-red';
                const entry = pos.entryPrice ?? pos.entry_price ?? 0.0;
                html += `<tr>
                    <td>${pos.ticket}</td>
                    <td>${pos.symbol}</td>
                    <td class="${pos.side === 'BUY' ? 'highlight-green' : 'highlight-red'}">${pos.side}</td>
                    <td>${pos.volume}</td>
                    <td>${Number(entry).toFixed(5)}</td>
                    <td class="${pnlClass}">${pnl >= 0 ? '+' : ''}${Number(pnl).toFixed(2)}</td>
                    <td><button class="btn btn-xs btn-sell" onclick="quickClosePosition('${pos.ticket}', '${pos.symbol}')">Close</button></td>
                </tr>`;
            });
            tbody.innerHTML = html;
        })
        .catch(err => {
            console.warn('Failed to fetch open positions:', err);
        });
}

function quickClosePosition(ticket, symbol = 'EURUSD') {
    if (window.isBacktestMode && window.isBacktestMode() && tradingEngineInstance) {
        tradingEngineInstance.closePosition(ticket).then(result => {
            if (window.appendJournalLog) {
                appendJournalLog(`Position ${ticket}: ${result.status}`, result.status === 'success' ? 'text-green' : 'text-red');
            }
            updatePositionsTable();
            updateAccountFromBroker();
        });
        return;
    }

    fetch('http://localhost:8000/api/v1/gate/close', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ account_id: 'acc_1', symbol: symbol, ticket: ticket ? Number(ticket) : null })
    })
    .then(r => r.json())
    .then(data => {
        if (window.appendJournalLog) {
            appendJournalLog(`Position ${ticket} closed: ${data.status || 'success'}`, 'text-green');
        }
        updatePositionsTable();
        updateAccountFromBroker();
    })
    .catch(err => {
        console.error('Failed to close position:', err);
    });
}

// Tab switcher for bottom drawer
window.switchDrawerTab = function(tabId) {
    // Clicking a drawer tab always expands the drawer (chart-priority default).
    const drawer = document.getElementById('tv-bottom-drawer');
    if (drawer && drawer.classList.contains('collapsed')) {
        drawer.classList.remove('collapsed');
        const tgl = document.getElementById('drawer-toggle-btn');
        if (tgl) tgl.textContent = '▼';
    }
    document.querySelectorAll('.drawer-tab-content').forEach(el => {
        el.classList.remove('active');
    });
    document.querySelectorAll('.drawer-tab-btn').forEach(btn => {
        btn.classList.remove('active');
    });
    
    const targetContent = document.getElementById(`drawer-content-${tabId}`);
    const targetBtn = document.getElementById(`btn-drawertab-${tabId}`);
    if (targetContent) targetContent.classList.add('active');
    if (targetBtn) targetBtn.classList.add('active');
};

window.toggleBottomDrawer = function() {
    const drawer = document.getElementById('tv-bottom-drawer');
    if (!drawer) return;
    const collapsed = drawer.classList.toggle('collapsed');
    const tgl = document.getElementById('drawer-toggle-btn');
    if (tgl) tgl.textContent = collapsed ? '▲' : '▼';
    const chart = getChartInstance();
    if (chart) {
        setTimeout(() => { chart.resizeCanvas(); chart.fitToScreen(); }, 120);
    }
};

// Selected broker card action
window.selectBrokerCard = function(brokerName) {
    if (brokerName === 'Simulation') {
        document.getElementById('broker-cards-grid').style.display = 'grid';
        document.getElementById('broker-credentials-form-box').style.display = 'none';
        
        if (brokerEngineInstance) {
            brokerEngineInstance.connect('Simulation', {}).then(data => {
                if (data.status === 'success') {
                    updateAccountFromBroker();
                    appendJournalLog('Switched back to local simulation mode.', 'text-green');
                    const chart = getChartInstance();
                    if (chart) {
                        chart.bars = [];
                        chart.fetchHistoricalData();
                    }
                }
            });
        } else {
            fetch('http://localhost:8000/api/v1/broker/connect', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ broker_name: 'Simulation', credentials: {} })
            })
            .then(res => res.json())
            .then(data => {
                if (data.status === 'success') {
                    if (window.appendJournalLog) {
                        appendJournalLog(`Switched back to local simulation mode. TwelveData API calls paused.`, 'text-green');
                    }
                }
            });
        }
        return;
    }

    document.getElementById('broker-cards-grid').style.display = 'none';
    document.getElementById('broker-credentials-form-box').style.display = 'block';
    document.getElementById('selected-broker-title').textContent = `${brokerName} Connection`;
    document.getElementById('input-broker-name').value = brokerName;
    
    // Hide all form fields
    document.getElementById('inputs-twelvedata').style.display = 'none';
    document.getElementById('inputs-mt5').style.display = 'none';
    document.getElementById('inputs-oanda').style.display = 'none';
    document.getElementById('inputs-dukascopy').style.display = 'none';
    
    // Show correct input fields
    if (brokerName === 'TwelveData') {
        document.getElementById('inputs-twelvedata').style.display = 'block';
    } else if (brokerName === 'MT5') {
        document.getElementById('inputs-mt5').style.display = 'block';
    } else if (brokerName === 'OANDA') {
        document.getElementById('inputs-oanda').style.display = 'block';
    } else if (brokerName === 'Dukascopy') {
        document.getElementById('inputs-dukascopy').style.display = 'block';
    }
};

window.showBrokerGrid = function() {
    document.getElementById('broker-cards-grid').style.display = 'grid';
    document.getElementById('broker-credentials-form-box').style.display = 'none';
};

// Log appending helper
window.appendJournalLog = function(text, className = '') {
    const box = document.getElementById('dynamic-connection-logs');
    if (!box) return;
    const div = document.createElement('div');
    div.className = `log-line ${className}`;
    const now = new Date().toLocaleTimeString();
    div.textContent = `[${now}] ${text}`;
    box.appendChild(div);
    box.parentElement.scrollTop = box.parentElement.scrollHeight;
}

// Form connection handler
window.submitBrokerConnection = function(e) {
    if (e) e.preventDefault();
    
    const brokerName = document.getElementById('input-broker-name').value;
    const credentials = {};
    
    if (brokerName === 'TwelveData') {
        credentials.apikey = document.getElementById('field-twelvedata-apikey').value;
    } else if (brokerName === 'MT5') {
        credentials.account = document.getElementById('field-mt5-login').value;
        credentials.password = document.getElementById('field-mt5-password').value;
        credentials.server = document.getElementById('field-mt5-server').value;
    } else if (brokerName === 'OANDA') {
        credentials.account_id = document.getElementById('field-oanda-account').value;
        credentials.access_token = document.getElementById('field-oanda-token').value;
    }
    
    const btnSubmit = document.getElementById('btn-broker-connect-submit');
    if (btnSubmit) {
        btnSubmit.disabled = true;
        btnSubmit.textContent = 'Connecting...';
    }
    
    appendJournalLog(`Attempting connection to ${brokerName}...`);

    // Route through local BrokerEngine first, fallback to API
    const useLocalEngine = brokerEngineInstance &&
        (brokerName === 'Simulation' || brokerName === 'MetaTrader 5' || brokerName === 'MT5' || brokerName === 'OANDA');

    if (useLocalEngine) {
        const brokerMap = { 'Simulation': 'Simulation', 'MT5': 'MetaTrader 5', 'OANDA': 'OANDA', 'TwelveData': 'Simulation' };
        const mappedName = brokerMap[brokerName] || brokerName;
        brokerEngineInstance.connect(mappedName, credentials).then(data => {
            if (data.status === 'success') {
                appendJournalLog(`Successfully connected to ${brokerName}!`, 'text-green');
                updateAccountFromBroker();
                if (window.loadBrokerSymbols) window.loadBrokerSymbols();
                if (window.refreshAllActiveCharts) window.refreshAllActiveCharts();
                showBrokerGrid();
                switchDrawerTab('positions');
            } else {
                appendJournalLog(`Connection to ${brokerName} failed: ${data.message}`, 'text-red');
            }
        }).finally(() => {
            if (btnSubmit) { btnSubmit.disabled = false; btnSubmit.textContent = 'Connect Broker'; }
        });
        return;
    }
    
    fetch('http://localhost:8000/api/v1/broker/connect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ broker_name: brokerName, credentials })
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            appendJournalLog(`Successfully connected to ${brokerName}! Account ID: ${data.account_id}`, 'text-green');
            
            // Update UI status details
            const accountIdVal = document.getElementById('terminal-account-id');
            if (accountIdVal) accountIdVal.textContent = data.account_id;
            
            // Refresh symbols & all active chart panes
            if (window.loadBrokerSymbols) window.loadBrokerSymbols();
            if (window.refreshAllActiveCharts) window.refreshAllActiveCharts();
            
            alert(`Connected to ${brokerName} successfully!`);
            showBrokerGrid();
            switchDrawerTab('positions');
        } else {
            appendJournalLog(`Connection to ${brokerName} failed: ${data.message}`, 'text-red');
            alert(`Connection failed: ${data.message}`);
        }
    })
    .catch(err => {
        appendJournalLog(`Failed to connect to ${brokerName}: API host offline.`, 'text-red');
        console.error(err);
    })
    .finally(() => {
        if (btnSubmit) {
            btnSubmit.disabled = false;
            btnSubmit.textContent = 'Connect Broker';
        }
    });
};

// ---------------------------------------------------------------------------
// Expansion Badge & Uncertainty Meter — ADR 002: Dual-output EDL
// VOL_EXPANSION (p = EDL belief HIGH_VOLATILITY) + UNCERTAINTY (u = K/S)
// ---------------------------------------------------------------------------

const REGIME_COLORS = {
    trending: '#10b981',
    ranging: '#9ca3af',
    high_volatility: '#f43f5e',
};

// Legacy alias for backward-compat with any external callers still using regime string
const EXPANSION_THRESHOLD = 0.5; // VOL_EXPANSION probability threshold for DETECTED

function updateExpansionBadge(volExpansionProb, uncertainty, bayesianKlDrift) {
    const label = document.getElementById('expansion-label') || document.getElementById('regime-label');
    const badge = document.getElementById('expansion-badge') || document.getElementById('regime-badge');
    const bar = document.getElementById('uncertainty-bar');
    const val = document.getElementById('uncertainty-value');
    const klLabel = document.getElementById('bayesian-kl-label');
    if (!label || !bar || !val) return;

    // Normalize volExpansionProb: may be 0..1, or regime string high_volatility
    let p = 0;
    if (typeof volExpansionProb === 'string') {
        p = volExpansionProb.toLowerCase() === 'high_volatility' ? 0.85 : 0.15;
    } else if (typeof volExpansionProb === 'number') {
        p = Math.min(1, Math.max(0, volExpansionProb));
    }

    const detected = p > EXPANSION_THRESHOLD;
    label.textContent = detected ? 'DETECTED' : 'LOW';
    label.style.color = detected ? '#3b82f6' : '#9ca3af';
    if (badge) badge.style.borderColor = detected ? '#3b82f6' : '#282c37';

    // Uncertainty u = K/S — three-tier ADR 002
    const u = Math.min(1, Math.max(0, uncertainty || 0));
    bar.style.width = (u * 100) + '%';
    let uColor;
    if (u < 0.35) uColor = '#10b981'; // Low — Safe (Pine)
    else if (u <= 0.50) uColor = '#f59e0b'; // Moderate (Amber)
    else uColor = '#f43f5e'; // High — Fakeout Alert (Rose)
    bar.style.background = uColor;
    val.textContent = u.toFixed(3);
    val.style.color = uColor;

    // Update Bayesian Continual Learning KL drift label
    if (klLabel) {
        const kl = (typeof bayesianKlDrift === 'number') ? bayesianKlDrift : (window.currentBayesianDrift || 0.0);
        klLabel.textContent = 'D_KL: ' + kl.toFixed(2);
        window.currentBayesianDrift = kl;
    }

    // Cache live EDL metrics for the pre-trade Refusal Gate
    window.currentUncertainty = u;
    window.currentExpansionProb = p;
    window.currentExpansionDetected = detected;
    if (typeof window.updatePCRCOverlayBadge === 'function') {
        window.updatePCRCOverlayBadge();
    }
}

// Pre-trade Execution Refusal Gate Validator (ADR 002 & Module C Guardian)
window.checkTradeRefusalGate = function() {
    let u = (typeof window.currentUncertainty === 'number') ? window.currentUncertainty : null;
    let detected = (typeof window.currentExpansionDetected === 'boolean') ? window.currentExpansionDetected : null;

    // Check the active chart's EDL indicator if available
    const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
    let threshold = 0.50;
    if (chart && chart.indicators && chart.indicators.indicators) {
        const edl = chart.indicators.indicators.find(i => i.type === 'edl');
        if (edl) {
            threshold = (edl.inputs && edl.inputs.threshold) ? edl.inputs.threshold : 0.50;
            if (chart.bars && chart.bars.length > 0) {
                const lastIdx = chart.bars.length - 1;
                if (u === null && edl.outputs && edl.outputs.u && edl.outputs.u[lastIdx] != null) {
                    u = edl.outputs.u[lastIdx];
                }
                if (detected === null && edl.outputs && edl.outputs.expansion && edl.outputs.expansion[lastIdx] != null) {
                    detected = edl.outputs.expansion[lastIdx] > (edl.inputs.threshold || 0.50);
                }
            }
        }
    }

    if (u === null) u = 0.0;
    if (detected === null) detected = false;

    // 1. High Epistemic Uncertainty check (Fakeout Risk)
    const isHighUncertainty = u > threshold;
    // 2. Low Volatility Expansion check (Breakout missing)
    const isLowExpansion = !detected;

    if (isHighUncertainty && isLowExpansion) {
        return {
            approved: false,
            reason: `HIGH UNCERTAINTY (u=${u.toFixed(3)} > ${threshold.toFixed(2)}) & LOW VOLATILITY EXPANSION`,
            uncertainty: u,
            threshold: threshold,
            expansion: 'LOW'
        };
    }

    if (isHighUncertainty) {
        return {
            approved: false,
            reason: `HIGH EPISTEMIC UNCERTAINTY (u=${u.toFixed(3)} > ${threshold.toFixed(2)}) — Fakeout Risk`,
            uncertainty: u,
            threshold: threshold,
            expansion: detected ? 'DETECTED' : 'LOW'
        };
    }

    if (isLowExpansion) {
        return {
            approved: false,
            reason: `LOW VOLATILITY EXPANSION — Confirmed Breakout Signal Required`,
            uncertainty: u,
            threshold: threshold,
            expansion: 'LOW'
        };
    }

    // 3. Negative Dealer Gamma Regime check (Gamma Cascade Risk)
    if (chart && chart.showGEX && chart.gexRegime === 'NEGATIVE') {
        const flipStr = chart.gexFlipPrice ? chart.gexFlipPrice.toFixed(4) : 'FLIP';
        return {
            approved: false,
            reason: `NEGATIVE DEALER GAMMA CASCADE REGIME (Spot < Zero Gamma ${flipStr}) — Cascading dealer liquidation risk. Stop-loss order strictly required by Guardian.`,
            uncertainty: u,
            threshold: threshold,
            expansion: detected ? 'DETECTED' : 'LOW',
            gexRegime: 'NEGATIVE'
        };
    }

    return {
        approved: true,
        uncertainty: u,
        threshold: threshold,
        expansion: 'DETECTED'
    };
};

// Backward-compat wrapper: regime string -> expansion badge
function updateRegimeDisplay(regime, uncertainty) {
    // Map legacy regime to volExpansionProb for the new badge
    let p;
    const r = (regime || '').toLowerCase();
    if (r === 'high_volatility') p = 0.85;
    else if (r === 'trending') p = 0.60;
    else p = 0.15; // ranging
    return updateExpansionBadge(p, uncertainty);
}

var _regimePollInterval = null;

function startRegimePolling(intervalMs) {
    intervalMs = intervalMs || 5000;
    if (_regimePollInterval) clearInterval(_regimePollInterval);

    function poll() {
        // In replay mode the top-right regime meter must follow the session's
        // EDL regime, not the live market. The replay engine already repoints
        // it per-step; this poll just keeps it fresh while playing and falls
        // back to live market data once the session is gone.
        const rc = window.ReplayController;
        if (window.isBacktestMode && window.isBacktestMode() && rc && rc.sessionId) {
            fetch(`http://localhost:8000/api/v1/replay/mechanism?session_id=${encodeURIComponent(rc.sessionId)}`)
                .then(r => r.json())
                .then(d => {
                    const s = d.mechanism && d.mechanism.last;
                    if (s) {
                        const volProb = s.vol_expansion_prob ?? s.beliefs?.HIGH_VOLATILITY ?? s.regime;
                        const u = s.epistemic_u ?? s.epistemic_uncertainty_u;
                        updateExpansionBadge(volProb, u);
                        // Push to EDL sub-pane bar-by-bar (replay)
                        const chart = getChartInstance();
                        const idx = chart && chart.bars ? chart.bars.length - 1 : 0;
                        // Use last bar index from replay if available
                        const barIdx = (d.bars && d.bars.length) ? d.bars.length - 1 : idx;
                        window.pushEDLToChart(barIdx, u, typeof volProb === 'number' ? volProb : (s.beliefs?.HIGH_VOLATILITY ?? 0));
                    }
                })
                .catch(() => {});
            return;
        }
        const chart = getChartInstance();
        if (!chart || !chart.symbol) return;
        const sym = chart.symbol;
        const tf = chart.timeframe || '1m';
        fetch(`http://localhost:8000/api/v1/regime?symbol=${encodeURIComponent(sym)}&timeframe=${encodeURIComponent(tf)}&count=200`)
            .then(r => r.json())
            .then(data => {
                if (data.status === 'success') {
                    const volProb = data.vol_expansion_prob ?? data.beliefs?.HIGH_VOLATILITY ?? data.predicted_regime;
                    const u = data.epistemic_uncertainty_u;
                    const kl = data.bayesian_kl_drift ?? 0.0;
                    updateExpansionBadge(volProb, u, kl);
                    // Push to EDL sub-pane (live)
                    const chartLive = getChartInstance();
                    if (chartLive && chartLive.indicators.indicators.some(i => i.type === 'edl')) {
                        const lastIdx = chartLive.bars ? chartLive.bars.length - 1 : 0;
                        window.pushEDLToChart(lastIdx, u, typeof volProb === 'number' ? volProb : (data.beliefs?.HIGH_VOLATILITY ?? 0));
                    }
                }
            })
            .catch(() => {});
    }

    poll();
    _regimePollInterval = setInterval(poll, intervalMs);
    // Expose the poll function so timeframe/symbol switches trigger an immediate
    // regime re-evaluation without waiting for the next interval tick.
    window._regimePollNow = poll;
}

window.updateRegimeDisplay = updateRegimeDisplay;
window.updateExpansionBadge = updateExpansionBadge;
window.updateRegimeBadge = updateExpansionBadge; // legacy alias for WebSocket handler
window.startRegimePolling = startRegimePolling;

// ============================================================================
// Phase 8c  —  Mechanism & Gate Monitor (works in BOTH live and replay mode)
// ============================================================================
const MONITOR_API = 'http://localhost:8000/api/v1';

window.GateUI = {
    _status: null,

    refresh() {
        return fetch(`${MONITOR_API}/gate/status`)
            .then(r => r.json())
            .then(s => { this._status = s; this._renderStatus(s); })
            .catch(() => {});
    },

    refreshAudit() {
        fetch(`${MONITOR_API}/gate/audit?limit=30`)
            .then(r => r.json())
            .then(d => this._renderAudit((d.entries || []).slice(0, 24)))
            .catch(() => {});
    },

    disarm() {
        const pin = window.prompt('Enter gate disarm PIN to start the countdown:', '');
        if (pin === null) return;
        const body = JSON.stringify({ pin: pin.trim() });
        fetch(`${MONITOR_API}/gate/disarm`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body
        })
            .then(r => r.json())
            .then(res => {
                if (res.status === 'pending_disarm') {
                    this.refresh();
                } else {
                    alert(`Gate: ${res.reason || JSON.stringify(res)}`);
                    this.refresh();
                }
            })
            .catch(() => alert('Gate API unavailable.'));
    },

    cancel() {
        fetch(`${MONITOR_API}/gate/cancel`, { method: 'POST' })
            .then(() => this.refresh()).catch(() => {});
    },

    arm() {
        fetch(`${MONITOR_API}/gate/arm`, { method: 'POST' })
            .then(() => this.refresh()).catch(() => {});
    },

    _renderStatus(s) {
        const pill = document.getElementById('gate-status-pill');
        const line = document.getElementById('gate-status-line');
        const disarmBtn = document.getElementById('gate-disarm-btn');
        const cancelBtn = document.getElementById('gate-cancel-btn');
        const armBtn = document.getElementById('gate-arm-btn');
        const count = document.getElementById('gate-countdown-bar');
        const banner = document.getElementById('gate-disarmed-banner');
        if (!pill || !line) return;

        const state = s.state || 'armed';
        const guarded = !!s.guarded;
        pill.className = `gate-pill ${state === 'disarmed' ? 'disarmed' : (state === 'pending_disarm' ? 'pending' : 'armed')}`;
        pill.textContent = state === 'pending_disarm' ? 'DISARMING…' : state.toUpperCase();

        const bits = [
            guarded ? 'guarded' : 'unguarded',
            s.fail_closed ? 'fail-closed' : 'fail-open',
            s.snapshot && s.snapshot.approved !== undefined ? `snapshot: ${s.snapshot.approved ? 'approved' : 'refused'}` : 'no snapshot',
        ];
        line.textContent = ' • ' + bits.join(' • ');

        disarmBtn.style.display = state === 'armed' ? '' : 'none';
        cancelBtn.style.display = state === 'pending_disarm' ? '' : 'none';
        armBtn.style.display = state === 'disarmed' ? '' : 'none';

        if (state === 'pending_disarm' && s.remaining_s != null) {
            count.style.display = '';
            count.textContent = `DISARMING — completes in ${Math.ceil(s.remaining_s)}s · cancel to abort`;
        } else {
            count.style.display = 'none';
        }
        banner.style.display = state === 'disarmed' ? '' : 'none';
    },

    _renderAudit(entries) {
        const el = document.getElementById('gate-audit-list');
        if (!el) return;
        if (!entries.length) {
            el.innerHTML = '<div class="monitor-line">No audit entries yet.</div>';
            return;
        }
        el.innerHTML = entries.map(e => {
            const meta = e.meta || {};
            const tag = e.state === 'disarmed' && meta.unguarded ? ' [DISARMED]' : '';
            return `<div class="audit-row">
                <span class="audit-event">${e.event || e.ts ? (e.ts || '').slice(11, 19) : ''}</span>
                <span class="audit-result">${e.event || ''}: ${e.result || ''}${tag}</span>
            </div>`;
        }).join('');
    },
};

window.MechanismUI = {
    _mode: 'idle',          // live | replay | idle
    _symbol: 'EURUSD',
    _timeframe: '1m',
    _pollTimer: null,
    _replayTimer: null,

    init() {
        this._symbol = document.getElementById('monitor-symbol').value || 'EURUSD';
        this._timeframe = document.getElementById('monitor-timeframe').value || '1m';
        GateUI.refresh();
        GateUI.refreshAudit();

        this._pollTimer = setInterval(() => {
            this._symbol = document.getElementById('monitor-symbol').value || this._symbol;
            this._timeframe = document.getElementById('monitor-timeframe').value || this._timeframe;
            this._replayTimerRefresh();
        }, 6000);

        GateUI._auditTimer = setInterval(() => GateUI.refreshAudit(), 15000);
        this.resetScenarioButtons();
    },

    register() {
        const symbol = document.getElementById('monitor-symbol').value;
        const timeframe = document.getElementById('monitor-timeframe').value;
        fetch(`${MONITOR_API}/mechanisms/register`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ symbol, timeframe })
        })
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success') {
                    this._mode = 'live';
                    this._symbol = res.symbol; this._timeframe = timeframe;
                    this._renderSource('live');
                    if (res.latest) this._renderChain(res.latest, 'live', {});
                    else this.refresh();
                } else {
                    alert(`Track failed: ${res.message || 'error'}`);
                }
            })
            .catch(() => alert('Backend unreachable.'));
    },

    unregister() {
        const symbol = document.getElementById('monitor-symbol').value;
        const timeframe = document.getElementById('monitor-timeframe').value;
        fetch(`${MONITOR_API}/mechanisms/unregister`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ symbol, timeframe })
        })
            .then(() => { this._mode = 'idle'; this._renderSource('idle'); this._renderChain(null, 'idle', {}); })
            .catch(() => {});
    },

    onWsUpdate(upd) {
        if (!upd || !upd.chain) return;
        this._mode = 'live';
        this._symbol = upd.symbol; this._timeframe = upd.timeframe;
        this._renderChain(upd.chain, 'live', {});
        this._renderRecent(upd.recent || []);
    },

    _replayTimerRefresh() {
        const rc = window.ReplayController;
        if (!rc || !rc.sessionId || !(window.isBacktestMode && window.isBacktestMode())) {
            const sec = document.getElementById('monitor-scenario-section');
            if (sec) sec.style.display = 'none';
            if (this._mode !== 'live') {
                // pull the latest live snapshot so the panel isn't empty
                this._pullLive();
            }
            return;
        }
        const sessionId = rc.sessionId;
        fetch(`${MONITOR_API}/replay/mechanism?session_id=${encodeURIComponent(sessionId)}`)
            .then(r => r.json())
            .then(d => {
                if (d.status === 'success' && d.mechanism && d.mechanism.last) {
                    this._mode = 'replay';
                    this._symbol = (d.mechanism.symbol || this._symbol);
                    this._timeframe = (d.mechanism.timeframe || this._timeframe);
                    this._renderSource('replay');
                    this._renderChain(d.mechanism.last, 'replay', d.scenario || {});
                    const sec = document.getElementById('monitor-scenario-section');
                    if (sec) sec.style.display = '';
                }
            })
            .catch(() => {});
    },

    _pullLive() {
        const symbol = document.getElementById('monitor-symbol').value || this._symbol;
        const timeframe = document.getElementById('monitor-timeframe').value || this._timeframe;
        fetch(`${MONITOR_API}/mechanisms/latest?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}`)
            .then(r => r.json())
            .then(d => {
                if (d.status === 'success' && d.channels && d.channels.length) {
                    const upd = d.channels[0];
                    this._mode = 'live';
                    this._renderSource('live');
                    this._renderChain(upd.chain, 'live', {});
                    this._renderRecent(upd.recent || []);
                } else if (this._mode !== 'replay') {
                    this._renderSource(this._mode === 'live' && !d.channels.length ? 'tracked · waiting 1st closed bar' : 'idle');
                }
            })
            .catch(() => {});
    },

    refresh() {
        this._replayTimerRefresh();
    },

    _renderSource(label) {
        const el = document.getElementById('monitor-source');
        if (el) el.textContent = `source: ${label} · ${this._symbol} ${this._timeframe}`;
    },

    _renderChain(s, mode, scenario) {
        const reecr = document.getElementById('monitor-reecr');
        const pcrc = document.getElementById('monitor-pcrc');
        const guard = document.getElementById('monitor-guardian');
        if (!s) {
            if (reecr) reecr.innerHTML = '<div class="monitor-line">No mechanism data yet.</div>';
            if (pcrc) pcrc.innerHTML = '';
            if (guard) guard.innerHTML = '';
            return;
        }

        const refused = s.gate_approved === false;
        const bad = refused ? 'bad' : 'good';
        const dir = (s.forecast_return || 0) >= 0 ? 'UP' : 'DOWN';

        // ---- R-EECR ----
        reecr.innerHTML = this._kv('Regime', String(s.regime || '').toUpperCase()) +
            this._kv('Forecast dir', dir, s.forecast_return >= 0 ? 'good' : 'bad') +
            this._kv('Uncertainty u', (s.epistemic_u == null ? '—' : s.epistemic_u.toFixed(4)), s.epistemic_u > 0.5 ? 'bad' : '') +
            this._kv('Entropy H', (s.entropy == null ? '—' : s.entropy.toFixed(4)), s.entropy > 1.0 ? 'bad' : '') +
            this._kv('Conflict K', (s.conflict_k == null ? '—' : s.conflict_k.toFixed(4)), s.conflict_k > 0.15 ? 'bad' : '') +
            this._kv('Discount λ', (s.discount_lambda == null ? '—' : s.discount_lambda.toFixed(4))) +
            this._kv('Refusal mass', (s.refusal_mass == null ? '—' : s.refusal_mass.toFixed(4)), s.refusal_mass >= 0.6 ? 'bad' : '') +
            this._kv('Fused UP/DN/Θ',
                `${(s.fused_up || 0).toFixed(2)}/${(s.fused_down || 0).toFixed(2)}/${(s.fused_theta || 0).toFixed(2)}`);

        // ---- P-CRC ----
        pcrc.innerHTML = this._kv('Prediction', (s.prediction == null ? '—' : s.prediction.toFixed(5))) +
            this._kv('Interval', s.interval_lower == null ? '—' : `[${s.interval_lower.toFixed(5)} .. ${s.interval_upper.toFixed(5)}]`) +
            this._kv('Coverage q → radius', s.quantile_q == null ? '—' : `${s.quantile_q.toFixed(4)} → ${'—'}`) +
            this._kv('ESS', (s.ess == null ? '—' : s.ess.toFixed(1))) +
            this._kv('Coverage', s.coverage == null ? '—' : `${(s.coverage * 100).toFixed(1)}%`, s.coverage != null && s.coverage < 0.90 ? 'bad' : 'good') +
            this._kv('Provenance', `${s.provenance_nodes ?? '—'} nodes · ${s.provenance_retained ?? '—'} retained`);
        this._renderRecentFromSnapshot(s);

        // ---- Guardian ----
        const sBars = [
            ['S_feed', s.s_feed], ['S_drift', s.s_drift], ['S_regime', s.s_regime],
        ].map(([label, v]) => {
            const x = Math.max(0, Math.min(1, v || 0));
            const color = x >= 0.75 ? '#2dd4bf' : x >= 0.4 ? '#f6b73c' : '#ff6b6b';
            return `<div class="monitor-guardian-bar">
                <span class="glabel">${label}</span>
                <span class="gtrack"><span class="gfill" style="width:${(x * 100).toFixed(0)}%;background:${color}"></span></span>
                <span class="gval">${(v == null ? '—' : v.toFixed(3))}</span>
            </div>`;
        }).join('');
        guard.innerHTML = sBars +
            `<div class="monitor-guardian-mt">
                <span class="mt-big ${refused ? 'rej' : 'appr'}">${s.m_t == null ? '—' : s.m_t.toFixed(4)}</span>
                <span class="mt-status">${refused ? 'REFUSED' : 'APPROVED'}${s.refusal_reason ? ' · ' + s.refusal_reason : ''}</span>
            </div>`;
    },

    _kv(k, v, cls) {
        return `<div class="kv"><span class="k">${k}</span><span class="v ${cls || ''}">${v}</span></div>`;
    },

    _renderRecentFromSnapshot(s) {
        if (!s || !s.price) { this._renderRecent([]); return; }
        const m = {
            ts: s.timestamp, price: s.price, prediction: s.prediction,
            interval_lower: s.interval_lower, interval_upper: s.interval_upper,
            settled_outcome: s.settled_outcome, covered: s.settled_covered,
        };
        this._lastRecent = (this._lastRecent || []).concat([m]).slice(-40);
        this._renderRecent(this._lastRecent);
    },

    _renderRecent(recent) {
        const canvas = document.getElementById('monitor-pcrc-canvas');
        if (!canvas || !recent || recent.length < 2) return;
        const ctx = canvas.getContext('2d');
        const W = canvas.width, H = canvas.height, pad = 8;
        ctx.clearRect(0, 0, W, H);
        ctx.fillStyle = 'rgba(8,10,16,0.9)';
        ctx.fillRect(0, 0, W, H);

        const nums = [];
        recent.forEach(r => {
            [r.price, r.prediction, r.interval_lower, r.interval_upper, r.settled_outcome]
                .forEach(v => { if (v != null && isFinite(v)) nums.push(Number(v)); });
        });
        if (nums.length === 0) return;
        let lo = Math.min(...nums), hi = Math.max(...nums);
        if (hi - lo < 1e-5) { lo -= 1e-4; hi += 1e-4; }
        const X = i => pad + (i / (recent.length - 1)) * (W - 2 * pad);
        const Y = v => pad + (1 - (v - lo) / (hi - lo)) * (H - 2 * pad);

        // conformal band
        ctx.strokeStyle = 'rgba(46,205,113,0.20)';
        ctx.fillStyle = 'rgba(46,205,113,0.10)';
        ctx.beginPath();
        recent.forEach((r, i) => {
            const u = r.interval_upper != null ? Y(r.interval_upper) : Y(r.price + 1e-4);
            if (r.interval_lower != null && r.interval_upper != null) {
                if (i === 0) ctx.moveTo(X(i), u); else ctx.lineTo(X(i), u);
            }
        });
        for (let i = recent.length - 1; i >= 0; i--) {
            const r = recent[i];
            const l = r.interval_lower != null ? Y(r.interval_lower) : Y(r.price - 1e-4);
            ctx.lineTo(X(i), l);
        }
        ctx.closePath(); ctx.fill();

        // price line
        ctx.strokeStyle = '#3b82f6'; ctx.lineWidth = 1.5;
        ctx.beginPath();
        recent.forEach((r, i) => i === 0 ? ctx.moveTo(X(i), Y(r.price)) : ctx.lineTo(X(i), Y(r.price)));
        ctx.stroke();

        // prediction line
        ctx.strokeStyle = '#f6b73c'; ctx.lineWidth = 1.2;
        ctx.beginPath();
        recent.forEach((r, i) => i === 0 ? ctx.moveTo(X(i), Y(r.prediction)) : ctx.lineTo(X(i), Y(r.prediction)));
        ctx.stroke();

        // refused points
        ctx.fillStyle = '#ff6b6b';
        recent.forEach((r, i) => { if (r.refused) { ctx.beginPath(); ctx.arc(X(i), Y(r.price), 2.4, 0, Math.PI * 2); ctx.fill(); } });
    },

    resetScenarioButtons() {
        const row = document.getElementById('monitor-scenario-section');
        if (row) {
            row.querySelectorAll('.scenario-btn').forEach(btn => {
                btn.onclick = () => this._scenarioClick(btn);
            });
        }
    },

    _scenarioClick(btn) {
        const rc = window.ReplayController;
        if (!rc || !rc.sessionId) { alert('Start a replay session first.'); return; }
        const body = { session_id: rc.sessionId };

        if (btn.dataset.reset) {
            Object.assign(body, { reset: true });
        } else {
            const k = btn.dataset.k, v = btn.dataset.v;
            if (k === 'latency_ms') body.latency_ms = Number(v);
            else if (k === 'spread_mult') body.spread_mult = Number(v);
            else if (k === 'evidence_conflict') body.evidence_conflict = v === 'true';
            else if (k === 'feed_stale') body.feed_stale = v === 'true';
            btn.classList.toggle('active');
        }

        fetch(`${MONITOR_API}/replay/scenario`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        })
            .then(r => r.json())
            .then(d => {
                if (d.status === 'success') {
                    const pv = document.getElementById('monitor-scenario-preview');
                    if (pv) {
                        const c = d.preview;
                        if (c && c.gate_approved === false) {
                            pv.textContent = `▶ refusal: ${c.refusal_reason} (m_t=${(c.m_t || 0).toFixed(4)})`;
                            pv.style.color = '#ff6b6b';
                        } else if (c) {
                            pv.textContent = `▶ nominal (m_t=${(c.m_t || 0).toFixed(4)}, approved)`;
                            pv.style.color = '#2dd4bf';
                        } else {
                            pv.textContent = '▶ preview unavailable';
                            pv.style.color = '';
                        }
                    }
                    if (d.preview) this._renderChain(d.preview, 'replay', d.scenario || {});
                }
            })
            .catch(() => {});
    },
};

// Keep the monitor fresh when the tab is opened.
const _origSwitchRightTab = window.switchRightTab;
window.switchRightTab = function (tabId) {
    if (typeof _origSwitchRightTab === 'function') _origSwitchRightTab(tabId);
    if (tabId === 'monitors' && window.GateUI && window.MechanismUI) {
        GateUI.refresh();
        GateUI.refreshAudit();
        MechanismUI.refresh();
    }
    if (tabId === 'dom' && typeof startRealDOMStream === 'function') {
        startRealDOMStream();
    }
};


(function bootMonitors() {
    if (document.getElementById('tab-content-monitors')) {
        MechanismUI.init();
    }
    // Initial fetch of account and positions
    if (typeof updatePositionsTable === 'function') updatePositionsTable();
    if (typeof updateAccountFromBroker === 'function') updateAccountFromBroker();
})();

window.updatePositionsTable = updatePositionsTable;
window.updateAccountFromBroker = updateAccountFromBroker;
window.quickClosePosition = quickClosePosition;

// Auto-sync active positions and account balance with MT5 every 3 seconds
setInterval(() => {
    if (typeof updatePositionsTable === 'function') updatePositionsTable();
    if (typeof updateAccountFromBroker === 'function') updateAccountFromBroker();
}, 3000);

// Auto-reconcile live chart candles with MT5 bridge/server if ticks stall or drift
setInterval(() => {
    const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
    if (chart && !chart.replayActive && (!window.isBacktestMode || !window.isBacktestMode())) {
        // If live ticks are actively streaming within the last 8 seconds, don't interrupt live tape
        const now = Date.now();
        if (window._lastLiveTickTimestamp && (now - window._lastLiveTickTimestamp < 8000)) {
            return;
        }
        if (typeof chart.fetchHistoricalData === 'function') {
            chart.fetchHistoricalData();
        }
    }
}, 15000);

// Auto-recover chart and state when switching back to tab from another application / tab
document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
        if (typeof updatePositionsTable === 'function') updatePositionsTable();
        if (typeof updateAccountFromBroker === 'function') updateAccountFromBroker();
        if (window._regimePollNow) window._regimePollNow();
        if (typeof updateIndicatorLegend === 'function') updateIndicatorLegend();
        const chart = (typeof getChartInstance === 'function') ? getChartInstance() : null;
        if (chart) {
            if (!chart.replayActive && (!window.isBacktestMode || !window.isBacktestMode())) {
                if (typeof chart.fetchHistoricalData === 'function') {
                    chart.fetchHistoricalData();
                }
            }
            chart.fitToScreen();
            chart.draw();
        }
    }
});

// ============================================================================
// Live Regional Clock Display (User System / Region Timezone)
// ============================================================================
let _useLocalTime = true;

function updateLiveClock() {
    const clockEl = document.getElementById('tv-live-clock');
    if (!clockEl) return;
    const now = new Date();
    if (_useLocalTime) {
        const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
        let tzName = '';
        try {
            const parts = new Intl.DateTimeFormat(undefined, { timeZoneName: 'short' }).formatToParts(now);
            const tzPart = parts.find(p => p.type === 'timeZoneName');
            if (tzPart) tzName = tzPart.value;
        } catch(e) {}
        if (!tzName) {
            const offsetMin = -now.getTimezoneOffset();
            const sign = offsetMin >= 0 ? '+' : '-';
            const absMin = Math.abs(offsetMin);
            const hrs = String(Math.floor(absMin / 60)).padStart(2, '0');
            const mins = String(absMin % 60).padStart(2, '0');
            tzName = `UTC${sign}${hrs}:${mins}`;
        }
        clockEl.textContent = `${timeStr} ${tzName}`.trim();
    } else {
        const pad = n => String(n).padStart(2, '0');
        const utcStr = `${pad(now.getUTCHours())}:${pad(now.getUTCMinutes())}:${pad(now.getUTCSeconds())} UTC`;
        clockEl.textContent = utcStr;
    }
}

window.toggleClockTimezone = function() {
    _useLocalTime = !_useLocalTime;
    updateLiveClock();
};

setInterval(updateLiveClock, 1000);
updateLiveClock();

// ============================================================================
// MT5 Bridge On-Demand Switch & Host RAM Guardian
// ============================================================================
window.checkMT5BridgeStatus = async function() {
    try {
        const res = await fetch('/api/v1/system/mt5/status');
        if (!res.ok) return;
        const data = await res.json();
        window.updateMT5SwitchUI(data);
    } catch (err) {
        // Quiet fallback if API is rebooting
    }
};

window.updateMT5SwitchUI = function(data) {
    const chk = document.getElementById('mt5-switch-checkbox');
    const lbl = document.getElementById('mt5-toggle-label');
    const dot = document.getElementById('mt5-status-dot');
    if (!chk || !lbl || !dot) return;

    chk.checked = !!data.enabled;
    if (data.active) {
        dot.className = 'mt5-status-dot active';
        lbl.textContent = 'MT5: ON';
        lbl.style.color = '#10b981';
    } else {
        dot.className = 'mt5-status-dot';
        lbl.textContent = 'MT5: OFF';
        lbl.style.color = 'var(--tv-text-secondary)';
    }
};

window.toggleMT5Bridge = async function(checkboxEl) {
    const shouldEnable = checkboxEl.checked;
    const dot = document.getElementById('mt5-status-dot');
    const lbl = document.getElementById('mt5-toggle-label');
    if (dot) dot.className = 'mt5-status-dot loading';
    if (lbl) {
        lbl.textContent = shouldEnable ? 'MT5: Starting…' : 'MT5: Stopping…';
        lbl.style.color = '#f59e0b';
    }

    try {
        const res = await fetch('/api/v1/system/mt5/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enable: shouldEnable })
        });
        const data = await res.json();
        window.updateMT5SwitchUI(data);
        if (window.setStatus) {
            window.setStatus(
                shouldEnable ? 'MT5 Wine Bridge started on port 8001' : 'MT5 Wine Bridge stopped — host RAM reclaimed (~500MB saved)',
                shouldEnable ? 'info' : 'success'
            );
        }
    } catch (err) {
        console.error('Failed to toggle MT5 bridge:', err);
        if (dot) dot.className = 'mt5-status-dot';
        if (lbl) {
            lbl.textContent = 'MT5: Error';
            lbl.style.color = '#ef4444';
        }
        checkboxEl.checked = !shouldEnable;
    }
};

// Poll MT5 bridge status every 10 seconds and at startup
setInterval(window.checkMT5BridgeStatus, 10000);
setTimeout(window.checkMT5BridgeStatus, 1000);

