/**
 * Apex Trading Terminal — Workspace Engine (Phase 6)
 * Manages multi-chart workspaces, docking layouts, layout serialization, and crash recovery.
 */

// --- Constants ---
const WORKSPACE_STORAGE_KEY = 'apex_workspaces';
const AUTO_SAVE_INTERVAL_MS = 60000;
const WORKSPACE_VERSION = '1.0.0';
const DEFAULT_SYMBOL = 'EURUSD';
const DEFAULT_TIMEFRAME = '1m';
const MAX_WORKSPACES = 20;

// --- Layout Mode Configurations ---
const LAYOUT_MODES = {
    single: { rows: 1, cols: 1, label: 'Single Chart' },
    horizontal: { rows: 1, cols: 2, label: 'Horizontal Split' },
    vertical: { rows: 2, cols: 1, label: 'Vertical Split' },
    quad: { rows: 2, cols: 2, label: 'Quad Grid' }
};

const _sanitizeCryptoSymbol = (s) => {
    if (!s) return 'BTCUSDT';
    const str = String(s).toUpperCase().trim();
    if (str.includes('BTC') && (str.endsWith('.M') || str.endsWith('.STD') || str === 'BTCUSD')) return 'BTCUSDT';
    if (str.includes('ETH') && (str.endsWith('.M') || str.endsWith('.STD') || str === 'ETHUSD')) return 'ETHUSDT';
    if (str.includes('SOL') && (str.endsWith('.M') || str.endsWith('.STD') || str === 'SOLUSD')) return 'SOLUSDT';
    if (str.includes('XRP') && (str.endsWith('.M') || str.endsWith('.STD') || str === 'XRPUSD')) return 'XRPUSDT';
    if (str.includes('DOGE') && (str.endsWith('.M') || str.endsWith('.STD') || str === 'DOGEUSD')) return 'DOGEUSDT';
    return s;
};

// --- Pane State ---
class PaneState {
    constructor(id, row, col) {
        this.id = id;
        this.symbol = DEFAULT_SYMBOL;
        this.symbol = 'BTCUSDT';
        this.timeframe = DEFAULT_TIMEFRAME;
        this.chartType = 'candles';
        const savedSym = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_symbol') : null;
        const savedTf = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_timeframe') : null;
        const savedType = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_chart_type') : null;
        this.symbol = savedSym || DEFAULT_SYMBOL;
        this.symbol = _sanitizeCryptoSymbol(savedSym || 'BTCUSDT');
        this.timeframe = savedTf || DEFAULT_TIMEFRAME;
        this.chartType = savedType || 'candles';
        this.indicators = [];
        this.drawings = [];
        this.viewport = {
            centerBarIndex: 0,
            pixelsPerBar: 8,
            centerPrice: 1.0850,
            pixelsPerPrice: 500
        };
        this.position = { row, col, widthRatio: 1, heightRatio: 1 };
    }

    serialize() {
        return {
            id: this.id,
            symbol: this.symbol,
            timeframe: this.timeframe,
            chartType: this.chartType,
            indicators: this.indicators.map(ind => ind.serialize ? ind.serialize() : ind),
            drawings: this.drawings.map(d => d.serialize ? d.serialize() : d),
            viewport: { ...this.viewport },
            position: { ...this.position }
        };
    }

    deserialize(data) {
        this.id = data.id || this.id;
        this.symbol = data.symbol || DEFAULT_SYMBOL;
        this.timeframe = data.timeframe || DEFAULT_TIMEFRAME;
        this.chartType = data.chartType || 'candles';
        this.indicators = data.indicators || [];
        this.drawings = data.drawings || [];
        this.viewport = { ...this.viewport, ...data.viewport };
        this.position = { ...this.position, ...data.position };
    }
}

// --- Workspace ---
class Workspace {
    constructor(name, symbol = DEFAULT_SYMBOL) {
        this.id = crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).substring(2, 15);
        this.name = name || symbol || DEFAULT_SYMBOL;
        this.layoutMode = 'single';
        this.panes = this._createPanesForMode('single', symbol);
        this.createdAt = Date.now();
        this.modifiedAt = Date.now();
    }

    _createPanesForMode(mode, symbol = DEFAULT_SYMBOL) {
        const config = LAYOUT_MODES[mode];
        if (!config) return [new PaneState('pane_main', 0, 0)];

        const panes = [];
        let idx = 0;
        for (let r = 0; r < config.rows; r++) {
            for (let c = 0; c < config.cols; c++) {
                const pid = `pane_${idx}`;
                const pane = new PaneState(pid, r, c);
                pane.symbol = symbol || DEFAULT_SYMBOL;
                pane.position.widthRatio = 1 / config.cols;
                pane.position.heightRatio = 1 / config.rows;
                panes.push(pane);
                idx++;
            }
        }
        return panes;
    }

    setLayoutMode(mode) {
        if (mode === this.layoutMode) return;
        this.layoutMode = mode;
        this.panes = this._createPanesForMode(mode);
        this.modifiedAt = Date.now();
    }

    getPane(paneId) {
        return this.panes.find(p => p.id === paneId);
    }

    updatePaneSymbol(paneId, symbol) {
        const pane = this.getPane(paneId);
        if (pane) {
            pane.symbol = symbol;
            this.modifiedAt = Date.now();
        }
    }

    updatePaneTimeframe(paneId, tf) {
        const pane = this.getPane(paneId);
        if (pane) {
            pane.timeframe = tf;
            this.modifiedAt = Date.now();
        }
    }

    rename(name) {
        this.name = name;
        this.modifiedAt = Date.now();
    }

    serialize() {
        return {
            id: this.id,
            name: this.name,
            layoutMode: this.layoutMode,
            panes: this.panes.map(p => p.serialize()),
            createdAt: this.createdAt,
            modifiedAt: this.modifiedAt
        };
    }

    deserialize(data) {
        this.id = data.id || this.id;
        this.name = data.name || 'Untitled';
        this.name = _sanitizeCryptoSymbol(data.name || 'Untitled');
        this.layoutMode = data.layoutMode || 'single';
        this.panes = (data.panes || []).map(pd => {
            const p = new PaneState(pd.id, pd.position?.row || 0, pd.position?.col || 0);
            p.deserialize(pd);
            p.symbol = _sanitizeCryptoSymbol(p.symbol);
            return p;
        });
        if (this.panes.length === 0) {
            this.panes = this._createPanesForMode(this.layoutMode);
        }
        this.createdAt = data.createdAt || Date.now();
        this.modifiedAt = data.modifiedAt || Date.now();
    }
}

// --- WorkspaceManager ---
class WorkspaceManager {
    constructor() {
        this.workspaces = [];
        this.activeWorkspaceId = null;
        this._autoSaveTimer = null;
        this._listeners = [];
        this._initialized = false;
    }

    // --- Events ---
    on(callback) {
        this._listeners.push(callback);
    }

    off(callback) {
        this._listeners = this._listeners.filter(cb => cb !== callback);
    }

    _emit(event, data) {
        this._listeners.forEach(cb => cb(event, data));
    }

    // --- Lifecycle ---
    initialize() {
        if (this._initialized) return;
        this._initialized = true;

        // Try crash recovery first
        const recovered = this._loadCrashRecovery();
        if (recovered) {
            this._emit('recovered', { workspaceId: this.activeWorkspaceId });
        }

        // If no workspaces, create default
        if (this.workspaces.length === 0) {
            this.createWorkspace('EURUSD', 'EURUSD');
            const savedSym = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_symbol') : null;
            const initialSym = savedSym || DEFAULT_SYMBOL;
            const ws = this.createWorkspace(initialSym, initialSym);
            if (ws && ws.panes && ws.panes[0]) {
                const savedTf = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_timeframe') : null;
                if (savedTf) ws.panes[0].timeframe = savedTf;
            }
        }

        // Start auto-save
        this._startAutoSave();
        this._emit('initialized', { workspaceCount: this.workspaces.length });
    }

    dispose() {
        this._stopAutoSave();
        this.saveAllWorkspaces();
        this._initialized = false;
    }

    // --- CRUD ---
    createWorkspace(name, symbol = null) {
        if (this.workspaces.length >= MAX_WORKSPACES) return null;

        const sym = symbol || (name && name !== 'Main Chart' && name !== 'Untitled' ? name : DEFAULT_SYMBOL);
        const ws = new Workspace(name || sym, sym);
        this.workspaces.push(ws);
        this.activeWorkspaceId = ws.id;
        this._emit('created', { workspace: ws });
        this._emit('activated', { workspaceId: ws.id });
        return ws;
    }

    switchWorkspace(workspaceId) {
        if (workspaceId === this.activeWorkspaceId) return;
        const ws = this.workspaces.find(w => w.id === workspaceId);
        if (!ws) return;

        this.activeWorkspaceId = ws.id;
        this._emit('activated', { workspaceId: ws.id });
    }

    renameWorkspace(workspaceId, name) {
        const ws = this.workspaces.find(w => w.id === workspaceId);
        if (!ws) return;
        ws.rename(name);
        if (ws.panes && ws.panes[0]) {
            ws.panes[0].symbol = name;
        }
        this._emit('renamed', { workspaceId: ws.id, name });
    }

    updateActiveWorkspaceSymbol(symbol) {
        const ws = this.getActiveWorkspace();
        if (!ws) return;
        ws.name = symbol;
        if (ws.panes && ws.panes.length > 0) {
            ws.panes[0].symbol = symbol;
        }
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_active_symbol', symbol); } catch (e) {}
        }
        this.modifiedAt = Date.now();
        this._emit('tabUpdated', { workspaceId: ws.id, symbol });
    }

    closeWorkspace(workspaceId) {
        if (this.workspaces.length <= 1) return;

        const idx = this.workspaces.findIndex(w => w.id === workspaceId);
        if (idx === -1) return;

        this.workspaces.splice(idx, 1);

        if (this.activeWorkspaceId === workspaceId) {
            const newIdx = Math.min(idx, this.workspaces.length - 1);
            this.activeWorkspaceId = this.workspaces[newIdx].id;
            this._emit('activated', { workspaceId: this.activeWorkspaceId });

            const activeWs = this.getActiveWorkspace();
            if (activeWs) {
                const targetSym = activeWs.panes[0]?.symbol || activeWs.name || 'EURUSD';
                const dropdown = document.getElementById('symbol-dropdown');
                const input = document.getElementById('symbol-input');
                if (dropdown) dropdown.value = targetSym;
                if (input) input.value = targetSym;
                const title = document.getElementById('chart-title-asset');
                if (title) title.textContent = targetSym;

                if (window.orderFlowChartInstance && typeof window.orderFlowChartInstance.setInstrument === 'function') {
                    window.orderFlowChartInstance.setInstrument(targetSym);
                }
            }
        }

        this._emit('closed', { workspaceId });
    }

    getActiveWorkspace() {
        return this.workspaces.find(w => w.id === this.activeWorkspaceId) || null;
    }

    getWorkspace(workspaceId) {
        return this.workspaces.find(w => w.id === workspaceId);
    }

    // --- Layout ---
    setLayoutMode(mode) {
        const ws = this.getActiveWorkspace();
        if (!ws || !LAYOUT_MODES[mode]) return;

        ws.setLayoutMode(mode);
        this._emit('layoutChanged', { workspaceId: ws.id, mode });
    }

    updatePaneSymbol(paneId, symbol) {
        const ws = this.getActiveWorkspace();
        if (!ws) return;
        ws.updatePaneSymbol(paneId, symbol);
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_active_symbol', symbol); } catch (e) {}
        }
        this._emit('paneUpdated', { workspaceId: ws.id, paneId, symbol });
    }

    updatePaneTimeframe(paneId, tf) {
        const ws = this.getActiveWorkspace();
        if (!ws) return;
        ws.updatePaneTimeframe(paneId, tf);
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_active_timeframe', tf); } catch (e) {}
        }
        this._emit('paneUpdated', { workspaceId: ws.id, paneId, timeframe: tf });
    }

    // --- Persistence ---
    saveAllWorkspaces() {
        try {
            const data = {
                version: WORKSPACE_VERSION,
                activeWorkspaceId: this.activeWorkspaceId,
                workspaces: this.workspaces.map(w => w.serialize()),
                lastAutoSave: Date.now()
            };
            localStorage.setItem(WORKSPACE_STORAGE_KEY, JSON.stringify(data));
        } catch (e) {
            console.warn('Workspace save failed:', e);
        }
    }

    loadAllWorkspaces() {
        try {
            const raw = localStorage.getItem(WORKSPACE_STORAGE_KEY);
            if (!raw) return false;

            const data = JSON.parse(raw);
            if (!data.workspaces || !Array.isArray(data.workspaces)) return false;

            this.workspaces = data.workspaces.map(wd => {
                const ws = new Workspace();
                ws.deserialize(wd);
                if (ws.name === 'Main Chart' || ws.name === 'Untitled') {
                    ws.name = (ws.panes && ws.panes[0] && ws.panes[0].symbol) ? ws.panes[0].symbol : 'EURUSD';
                }
                return ws;
            });

            if (data.activeWorkspaceId) {
                const exists = this.workspaces.some(w => w.id === data.activeWorkspaceId);
                this.activeWorkspaceId = exists ? data.activeWorkspaceId : this.workspaces[0]?.id || null;
            }

            return this.workspaces.length > 0;
        } catch (e) {
            console.warn('Workspace load failed:', e);
            return false;
        }
    }

    // --- Auto-Save ---
    _startAutoSave() {
        this._stopAutoSave();
        this._autoSaveTimer = setInterval(() => {
            this.saveAllWorkspaces();
            this._emit('autoSaved', { timestamp: Date.now() });
        }, AUTO_SAVE_INTERVAL_MS);
    }

    _stopAutoSave() {
        if (this._autoSaveTimer) {
            clearInterval(this._autoSaveTimer);
            this._autoSaveTimer = null;
        }
    }

    // --- Crash Recovery ---
    _loadCrashRecovery() {
        return this.loadAllWorkspaces();
    }

    getCrashRecoverySnapshot() {
        try {
            const raw = localStorage.getItem(WORKSPACE_STORAGE_KEY);
            if (!raw) return null;
            const data = JSON.parse(raw);
            return {
                timestamp: data.lastAutoSave || 0,
                workspaceCount: (data.workspaces || []).length,
                activeWorkspace: data.activeWorkspaceId
            };
        } catch {
            return null;
        }
    }
}

// --- Workspace Renderer (UI bridge) ---
class WorkspaceUIBridge {
    constructor(manager, options = {}) {
        this.manager = manager;
        this.tabBarEl = options.tabBarEl || null;
        this.layoutContainerEl = options.layoutContainerEl || null;
        this.layoutModeSelectorEl = options.layoutModeSelectorEl || null;
        this.paneCanvasMap = new Map();

        this.manager.on((event, data) => this._handleEvent(event, data));
    }

    _handleEvent(event, data) {
        switch (event) {
            case 'initialized':
            case 'created':
            case 'activated':
            case 'layoutChanged':
                this.render();
                break;
            case 'tabUpdated':
            case 'renamed':
                this.renderTabs();
                break;
            case 'paneUpdated':
                this.renderTabs();
                if (data && data.paneId) {
                    const paneEl = this.layoutContainerEl?.querySelector(`[data-pane-id="${data.paneId}"]`);
                    const lbl = paneEl?.querySelector('.pane-symbol-label');
                    const pane = this.manager.getActiveWorkspace()?.getPane(data.paneId);
                    if (lbl && pane) {
                        lbl.textContent = `${pane.symbol} · ${pane.timeframe}`;
                    }
                }
                break;
            case 'closed':
                this.render();
                break;
        }
    }

    render() {
        this.renderTabs();
        this.renderLayout();
    }

    renderTabs() {
        if (!this.tabBarEl) return;

        const ws = this.manager.getActiveWorkspace();
        this.tabBarEl.innerHTML = '';

        this.manager.workspaces.forEach(w => {
            const isActive = (w.id === this.manager.activeWorkspaceId);
            const tab = document.createElement('div');
            tab.className = `workspace-tab ${isActive ? 'active' : ''}`;
            tab.setAttribute('data-workspace-id', w.id);

            const mainPane = w.panes && w.panes[0] ? w.panes[0] : null;
            let sym = _sanitizeCryptoSymbol((mainPane && mainPane.symbol) ? mainPane.symbol : (w.name || 'BTCUSDT'));

            // If this tab is currently active and the chart instance has a symbol, ensure perfect sync
            const chart = window.orderFlowChartInstance;
            if (isActive && chart && chart.symbol) {
                sym = _sanitizeCryptoSymbol(chart.symbol);
                if (mainPane) mainPane.symbol = sym;
                w.name = sym;
            }

            // Format TradingView tab header: Symbol, Price, Net Change
            let lastPriceStr = '';
            let changeStr = '';
            let isPos = true;

            if (chart && chart.bars && chart.bars.length > 0 && (chart.symbol === sym || isActive)) {
                const lastBar = chart.bars[chart.bars.length - 1];
                const digits = typeof chart.priceDigits === 'function' ? chart.priceDigits() : (sym.includes('JPY') ? 3 : (sym.includes('XAU') ? 2 : 5));
                const closeVal = Number(lastBar.close);
                const openVal = Number(lastBar.open);
                lastPriceStr = closeVal.toFixed(digits);
                const chg = closeVal - openVal;
                const pct = openVal ? (chg / openVal) * 100 : 0;
                isPos = chg >= 0;
                changeStr = `${isPos ? '+' : ''}${pct.toFixed(2)}%`;
            }

            const label = document.createElement('span');
            label.className = 'workspace-tab-label';
            label.innerHTML = `
                <span class="tab-icon">📈</span>
                <span class="tab-symbol" id="tab-symbol-${w.id}">${sym}</span>
                <span class="tab-price" id="tab-price-${w.id}">${lastPriceStr}</span>
                <span class="tab-change ${isPos ? 'pos' : 'neg'}" id="tab-chg-${w.id}">${changeStr}</span>
            `;
            label.addEventListener('dblclick', (e) => {
                e.stopPropagation();
                this._startRename(tab, w);
            });

            const closeBtn = document.createElement('span');
            closeBtn.className = 'workspace-tab-close';
            closeBtn.textContent = '×';
            closeBtn.title = 'Close tab';
            closeBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                this.manager.closeWorkspace(w.id);
            });

            tab.appendChild(label);
            tab.appendChild(closeBtn);
            tab.addEventListener('click', () => {
                if (this.manager.activeWorkspaceId !== w.id) {
                    this.manager.switchWorkspace(w.id);
                }
                const activePane = w.panes && w.panes[0] ? w.panes[0] : null;
                const targetSym = _sanitizeCryptoSymbol((activePane && activePane.symbol) ? activePane.symbol : (w.name || 'BTCUSDT'));
                if (typeof localStorage !== 'undefined') {
                    try { localStorage.setItem('trustledger_active_symbol', targetSym); } catch (e) {}
                }

                const dropdown = document.getElementById('symbol-dropdown');
                const input = document.getElementById('symbol-input');
                if (dropdown) dropdown.value = targetSym;
                if (input) input.value = targetSym;
                const title = document.getElementById('chart-title-asset');
                if (title) title.textContent = targetSym;

                const activeChart = window.orderFlowChartInstance;
                if (activeChart && typeof activeChart.setInstrument === 'function') {
                    if (activeChart.symbol !== targetSym) {
                        activeChart.setInstrument(targetSym);
                    }
                }
            });

            this.tabBarEl.appendChild(tab);
        });

        // Add new asset workspace tab button (+)
        const addBtn = document.createElement('div');
        addBtn.className = 'workspace-tab-add';
        addBtn.textContent = '+';
        addBtn.title = 'New Asset Tab';
        addBtn.addEventListener('click', () => {
            const availableSymbols = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD', 'SPX500', 'NAS100', 'AUDUSD', 'USDCAD'];
            const existingSyms = this.manager.workspaces.map(w => w.panes[0]?.symbol || w.name);
            const nextSym = availableSymbols.find(s => !existingSyms.includes(s)) || `EURUSD`;
            const newWs = this.manager.createWorkspace(nextSym, nextSym);
            if (newWs && newWs.panes[0]) {
                newWs.panes[0].symbol = nextSym;
            }

            const dropdown = document.getElementById('symbol-dropdown');
            const input = document.getElementById('symbol-input');
            if (dropdown) dropdown.value = nextSym;
            if (input) input.value = nextSym;
            const title = document.getElementById('chart-title-asset');
            if (title) title.textContent = nextSym;

            const chart = window.orderFlowChartInstance;
            if (chart && typeof chart.setInstrument === 'function') {
                chart.setInstrument(nextSym);
            }
        });
        this.tabBarEl.appendChild(addBtn);
    }

    updateActiveTabMetrics() {
        const ws = this.manager.getActiveWorkspace();
        if (!ws) return;
        const chart = window.orderFlowChartInstance;
        if (!chart || !chart.bars || chart.bars.length === 0) return;

        const sym = chart.symbol || ws.panes[0]?.symbol || 'EURUSD';
        const symEl = document.getElementById(`tab-symbol-${ws.id}`);
        if (symEl && symEl.textContent !== sym) {
            symEl.textContent = sym;
        }

        const priceEl = document.getElementById(`tab-price-${ws.id}`);
        const chgEl = document.getElementById(`tab-chg-${ws.id}`);

        const lastBar = chart.bars[chart.bars.length - 1];
        const digits = typeof chart.priceDigits === 'function' ? chart.priceDigits() : (sym.includes('JPY') ? 3 : (sym.includes('XAU') ? 2 : 5));
        const closeVal = Number(lastBar.close);
        const openVal = Number(lastBar.open);
        const lastPriceStr = closeVal.toFixed(digits);
        const chg = closeVal - openVal;
        const pct = openVal ? (chg / openVal) * 100 : 0;
        const isPos = chg >= 0;
        const changeStr = `${isPos ? '+' : ''}${pct.toFixed(2)}%`;

        if (priceEl) priceEl.textContent = lastPriceStr;
        if (chgEl) {
            chgEl.textContent = changeStr;
            chgEl.className = `tab-change ${isPos ? 'pos' : 'neg'}`;
        }
    }

    _startRename(tabEl, workspace) {
        const labelEl = tabEl.querySelector('.workspace-tab-label');
        if (!labelEl) return;

        const input = document.createElement('input');
        input.type = 'text';
        input.className = 'workspace-tab-rename-input';
        input.value = workspace.name;
        input.select();

        const finishRename = () => {
            const newName = input.value.trim() || workspace.name;
            this.manager.renameWorkspace(workspace.id, newName);
        };

        input.addEventListener('blur', finishRename);
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') { input.blur(); }
            if (e.key === 'Escape') { input.value = workspace.name; input.blur(); }
        });

        labelEl.replaceWith(input);
        input.focus();
    }

    renderLayout() {
        if (!this.layoutContainerEl) return;

        const ws = this.manager.getActiveWorkspace();
        if (!ws) return;

        const config = LAYOUT_MODES[ws.layoutMode];
        if (!config) return;

        this.layoutContainerEl.innerHTML = '';
        this.layoutContainerEl.style.display = 'grid';
        this.layoutContainerEl.style.gridTemplateColumns = `repeat(${config.cols}, 1fr)`;
        this.layoutContainerEl.style.gridTemplateRows = `repeat(${config.rows}, 1fr)`;
        this.layoutContainerEl.style.gap = '2px';
        this.layoutContainerEl.style.height = '100%';
        this.layoutContainerEl.style.width = '100%';

        ws.panes.forEach((pane, idx) => {
            const paneDiv = document.createElement('div');
            paneDiv.className = 'chart-pane';
            if (idx === 0) {
                paneDiv.classList.add('active');
            }
            paneDiv.setAttribute('data-pane-id', pane.id);

            // Select and highlight active chart pane on focus
            paneDiv.addEventListener('mousedown', (e) => {
                if (e.target.closest('.chart-indicators-legend')) {
                    return;
                }
                const alreadyActive = paneDiv.classList.contains('active');
                if (!alreadyActive) {
                    document.querySelectorAll('.chart-pane').forEach(p => p.classList.remove('active'));
                    paneDiv.classList.add('active');
                    if (window.paneChartManagerInstance) {
                        const chart = window.paneChartManagerInstance.getChart(pane.id);
                        if (chart) {
                            window.orderFlowChartInstance = chart;
                            if (typeof window.updateIndicatorLegend === 'function') {
                                window.updateIndicatorLegend();
                            }
                        }
                    }
                }
            });

            const header = document.createElement('div');
            header.className = 'chart-pane-header';

            const symbolLabel = document.createElement('span');
            symbolLabel.className = 'pane-symbol-label';
            symbolLabel.textContent = `${pane.symbol} · ${pane.timeframe}`;
            symbolLabel.addEventListener('dblclick', () => {
                this._showSymbolSearch(pane.id, symbolLabel);
            });

            const tfSelector = document.createElement('select');
            tfSelector.className = 'pane-tf-selector';
            ['1m', '5m', '15m', '1H', '4H', 'D'].forEach(tf => {
                const opt = document.createElement('option');
                opt.value = tf;
                opt.textContent = tf;
                if (tf === pane.timeframe) opt.selected = true;
                tfSelector.appendChild(opt);
            });
            tfSelector.addEventListener('change', (e) => {
                this.manager.updatePaneTimeframe(pane.id, e.target.value);
            });

            const canvas = document.createElement('canvas');
            canvas.className = 'chart-pane-canvas';

            header.appendChild(symbolLabel);
            header.appendChild(tfSelector);
            paneDiv.appendChild(header);
            paneDiv.appendChild(canvas);

            // Create indicator legend container for this chart pane
            const legendDiv = document.createElement('div');
            legendDiv.className = 'chart-indicators-legend';
            legendDiv.addEventListener('mousedown', (e) => e.stopPropagation());
            paneDiv.appendChild(legendDiv);

            this.layoutContainerEl.appendChild(paneDiv);

            this.paneCanvasMap.set(pane.id, canvas);
        });

        // Initialize and bind canvas chart instances via PaneChartManager
        if (window.paneChartManagerInstance) {
            // Destroy obsolete/removed pane charts
            const activePaneIds = ws.panes.map(p => p.id);
            const allCharts = window.paneChartManagerInstance.getAllCharts();
            Object.keys(allCharts).forEach(paneId => {
                if (!activePaneIds.includes(paneId)) {
                    window.paneChartManagerInstance.destroyChart(paneId);
                }
            });

            // Instantiate charts on new canvas elements
            ws.panes.forEach((pane, idx) => {
                const canvas = this.paneCanvasMap.get(pane.id);
                if (canvas) {
                    const chart = window.paneChartManagerInstance.createChart(pane.id, canvas, {
                        symbol: pane.symbol,
                        timeframe: pane.timeframe
                    });
                    // Set active instance to the first chart in the layout by default
                    if (idx === 0 && chart) {
                        window.orderFlowChartInstance = chart;
                    }
                }
            });

            // Re-sync persistent indicators and render TradingView-style legend
            if (typeof window.restoreIndicatorsState === 'function') {
                window.restoreIndicatorsState();
            } else if (typeof window.updateIndicatorLegend === 'function') {
                window.updateIndicatorLegend();
            }
        }
    }

    _showSymbolSearch(paneId, labelEl) {
        const symbols = [
            { group: 'Forex', items: ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'NZDUSD'] },
            { group: 'Commodities', items: ['XAUUSD', 'XAGUSD', 'WTI', 'BTCUSD'] },
            { group: 'Indices', items: ['US30', 'SPX500', 'NAS100', 'DAX40'] }
        ];

        const overlay = document.createElement('div');
        overlay.className = 'symbol-search-overlay';

        const modal = document.createElement('div');
        modal.className = 'symbol-search-modal';

        const input = document.createElement('input');
        input.type = 'text';
        input.className = 'symbol-search-field';
        input.placeholder = 'Search symbol...';
        input.autofocus = true;

        const results = document.createElement('div');
        results.className = 'symbol-search-results';

        const renderResults = (filter = '') => {
            results.innerHTML = '';
            const q = filter.toUpperCase();
            symbols.forEach(group => {
                const matched = group.items.filter(s => !q || s.includes(q));
                if (matched.length === 0) return;

                const groupLabel = document.createElement('div');
                groupLabel.className = 'symbol-group-label';
                groupLabel.textContent = group.group;
                results.appendChild(groupLabel);

                matched.forEach(sym => {
                    const item = document.createElement('div');
                    item.className = 'symbol-search-item';
                    item.textContent = sym;
                    item.addEventListener('click', () => {
                        this.manager.updatePaneSymbol(paneId, sym);
                        document.body.removeChild(overlay);
                    });
                    results.appendChild(item);
                });
            });
        };

        input.addEventListener('input', (e) => renderResults(e.target.value));
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') document.body.removeChild(overlay);
            if (e.key === 'Enter') {
                const first = results.querySelector('.symbol-search-item');
                if (first) first.click();
            }
        });

        // Close on overlay click
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) document.body.removeChild(overlay);
        });

        modal.appendChild(input);
        modal.appendChild(results);
        overlay.appendChild(modal);
        document.body.appendChild(overlay);

        renderResults();

        // Focus trap
        setTimeout(() => {
            input.focus();
            const style = window.getComputedStyle(input);
            if (style) input.select();
        }, 50);
    }
}

// --- Layout Mode Selector Renderer ---
class LayoutModeSelector {
    constructor(containerEl, manager) {
        this.containerEl = containerEl;
        this.manager = manager;
        this._render();
    }

    _render() {
        if (!this.containerEl) return;
        this.containerEl.innerHTML = '';

        Object.entries(LAYOUT_MODES).forEach(([mode, config]) => {
            const btn = document.createElement('button');
            btn.className = `layout-mode-btn ${mode === this.manager.getActiveWorkspace()?.layoutMode ? 'active' : ''}`;
            btn.title = config.label;
            btn.textContent = this._modeIcon(mode);
            btn.addEventListener('click', () => this.manager.setLayoutMode(mode));
            this.containerEl.appendChild(btn);
        });
    }

    _modeIcon(mode) {
        switch (mode) {
            case 'single': return '▯';
            case 'horizontal': return '▮▮';
            case 'vertical': return '▬▬';
            case 'quad': return '⊞';
            default: return '?';
        }
    }

    refresh() {
        this._render();
    }
}
