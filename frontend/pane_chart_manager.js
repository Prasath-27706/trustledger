/**
 * Apex Trading Terminal — Pane Chart Manager (Phase 7)
 * Maps workspace panes to OrderFlowChart instances for multi-pane rendering.
 */

class PaneChartManager {
    constructor(options = {}) {
        this.charts = new Map();
        this._resizeObserver = null;
        this._listeners = [];
    }

    on(callback) { this._listeners.push(callback); }
    _emit(event, data) { this._listeners.forEach(cb => cb(event, data)); }

    createChart(paneId, canvasEl, options = {}) {
        if (this.charts.has(paneId)) {
            this.destroyChart(paneId);
        }

        if (typeof OrderFlowChart === 'undefined') {
            console.warn('OrderFlowChart not available');
            return null;
        }

        // If canvas doesn't have an id, assign one
        if (!canvasEl.id) {
            canvasEl.id = `chart-canvas-${paneId}`;
        }

        const chart = new OrderFlowChart(canvasEl.id || paneId);
        
        // Sync starting instrument and timeframe configurations
        const targetSymbol = options.symbol || 'EURUSD';
        const targetTimeframe = options.timeframe || '1m';
        const savedSym = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_symbol') : null;
        const savedTf = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_timeframe') : null;
        const targetSymbol = options.symbol || savedSym || 'EURUSD';
        const targetTimeframe = options.timeframe || savedTf || '1m';
        chart.symbol = targetSymbol;
        chart.timeframe = targetTimeframe;
        chart.bars = [];
        chart.fetchHistoricalData();
        if (typeof chart._sendSubscribe === 'function') {
            chart._sendSubscribe();
        }

        this.charts.set(paneId, {
            chart,
            canvas: canvasEl,
            symbol: targetSymbol,
            timeframe: targetTimeframe,
            createdAt: Date.now()
        });

        this._emit('chartCreated', { paneId, chart });
        return chart;
    }

    getChart(paneId) {
        const entry = this.charts.get(paneId);
        return entry ? entry.chart : null;
    }

    destroyChart(paneId) {
        const entry = this.charts.get(paneId);
        if (!entry) return;

        if (entry.chart && typeof entry.chart.dispose === 'function') {
            entry.chart.dispose();
        }

        this.charts.delete(paneId);
        this._emit('chartDestroyed', { paneId });
    }

    destroyAll() {
        const paneIds = [...this.charts.keys()];
        paneIds.forEach(id => this.destroyChart(id));
    }

    updateSymbol(paneId, symbol) {
        const entry = this.charts.get(paneId);
        if (entry) {
            entry.symbol = symbol;
            entry.chart.symbol = symbol;
            entry.chart.bars = [];
            entry.chart.fetchHistoricalData();
            if (typeof entry.chart._sendSubscribe === 'function') {
                entry.chart._sendSubscribe();
            }
            this._emit('chartSymbolChanged', { paneId, symbol });
        }
    }

    updateTimeframe(paneId, timeframe) {
        const entry = this.charts.get(paneId);
        if (entry) {
            entry.timeframe = timeframe;
            this._emit('chartTimeframeChanged', { paneId, timeframe });
        }
    }

    getActiveChartCount() {
        return this.charts.size;
    }

    getAllCharts() {
        const result = {};
        this.charts.forEach((entry, paneId) => {
            result[paneId] = {
                symbol: entry.symbol,
                timeframe: entry.timeframe,
                chart: entry.chart
            };
        });
        return result;
    }

    resizeAll() {
        this.charts.forEach((entry) => {
            if (entry.chart && typeof entry.chart.resize === 'function') {
                entry.chart.resize();
            }
        });
    }

    dispose() {
        this.destroyAll();
        if (this._resizeObserver) {
            this._resizeObserver.disconnect();
            this._resizeObserver = null;
        }
        this._listeners = [];
    }
}
