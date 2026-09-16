/**
 * Apex Trading Terminal — Broker Engine (Phase 7)
 * Unified broker interface with concrete adapters for Simulation, MT5, OANDA.
 */

const BROKER_STATUS = {
    DISCONNECTED: 'disconnected',
    CONNECTING: 'connecting',
    CONNECTED: 'connected',
    ERROR: 'error'
};

// --- Abstract Broker Adapter ---
class BaseBrokerAdapter {
    constructor(name) {
        this.name = name;
        this.status = BROKER_STATUS.DISCONNECTED;
        this._accountInfo = {
            accountId: 'sim_001',
            balance: 10000,
            equity: 10000,
            dailyPnl: 0,
            openPositions: {},
            connected: false
        };
        this._positions = [];
        this._listeners = [];
    }

    on(callback) { this._listeners.push(callback); }
    _emit(event, data) { this._listeners.forEach(cb => cb(event, data)); }

    async connect(credentials) { throw new Error('Not implemented'); }
    async disconnect() { throw new Error('Not implemented'); }
    isConnected() { return this.status === BROKER_STATUS.CONNECTED; }

    async submitOrder(order) { throw new Error('Not implemented'); }
    async closePosition(ticket) { throw new Error('Not implemented'); }
    async getAccountInfo() { return { ...this._accountInfo }; }
    getPositions() { return [...this._positions]; }
}

// --- Simulation Broker ---
class SimulationBroker extends BaseBrokerAdapter {
    constructor() {
        super('Simulation');
        this._basePrice = 1.0850;
        this._nextTicket = 1001;
        this.status = BROKER_STATUS.CONNECTED;
        this._accountInfo.connected = true;
    }

    async connect(credentials) {
        this.status = BROKER_STATUS.CONNECTED;
        this._accountInfo.connected = true;
        this._emit('connected', { broker: this.name });
        return { status: 'success' };
    }

    async disconnect() {
        this.status = BROKER_STATUS.DISCONNECTED;
        this._accountInfo.connected = false;
        this._emit('disconnected', { broker: this.name });
    }

    async submitOrder(order) {
        const ticket = this._nextTicket++;
        const fillPrice = order.side === 'BUY'
            ? this._basePrice + 0.0001
            : this._basePrice - 0.0001;
        const pos = {
            ticket,
            symbol: order.symbol,
            side: order.side,
            volume: order.volume,
            entryPrice: fillPrice,
            currentPrice: fillPrice,
            floatingPnl: 0,
            isOpen: true
        };
        this._positions.push(pos);
        this._emit('orderFilled', { ticket, fillPrice });
        return { status: 'success', ticket, fillPrice };
    }

    async closePosition(ticket) {
        const idx = this._positions.findIndex(p => p.ticket === ticket && p.isOpen);
        if (idx === -1) return { status: 'error', message: 'Position not found' };

        const pos = this._positions[idx];
        pos.isOpen = false;
        pos.closedPnl = pos.floatingPnl;
        this._emit('positionClosed', { ticket, fillPrice: pos.currentPrice });
        return { status: 'success', fillPrice: pos.currentPrice };
    }

    async getAccountInfo() {
        const floatingPnl = this._positions
            .filter(p => p.isOpen)
            .reduce((sum, p) => sum + (p.floatingPnl || 0), 0);
        this._accountInfo.equity = this._accountInfo.balance + floatingPnl;
        this._accountInfo.openPositions = {};
        this._positions.filter(p => p.isOpen).forEach(p => {
            this._accountInfo.openPositions[p.symbol] = (this._accountInfo.openPositions[p.symbol] || 0) + p.volume;
        });
        return { ...this._accountInfo };
    }

    updateBasePrice(price) {
        this._basePrice = price;
        this._positions.forEach(p => {
            if (!p.isOpen) return;
            const multiplier = p.side === 'BUY' ? 1 : -1;
            p.currentPrice = price;
            p.floatingPnl = multiplier * (price - p.entryPrice) * p.volume * 100000;
        });
    }
}

// --- MT5 Broker (via REST Bridge) ---
class MT5Broker extends BaseBrokerAdapter {
    constructor() {
        super('MetaTrader 5');
        this._bridgeUrl = 'http://localhost:8001';
        this._creds = null;
    }

    _apiUrl(path) { return `${this._bridgeUrl}${path}`; }

    async _fetch(path, options = {}) {
        const url = this._apiUrl(path);
        const res = await fetch(url, {
            headers: { 'Content-Type': 'application/json' },
            ...options
        });
        return res.json();
    }

    async connect(credentials) {
        this.status = BROKER_STATUS.CONNECTING;
        this._creds = credentials;

        try {
            // Validate and initialize login via central FastAPI gateway
            const connRes = await fetch('http://localhost:8000/api/v1/broker/connect', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    broker_name: 'MT5',
                    credentials: credentials
                })
            });
            const connData = await connRes.json();
            if (connData.status !== 'success') {
                this.status = BROKER_STATUS.ERROR;
                return { status: 'error', message: connData.message || 'Failed to login via bridge' };
            }

            this.status = BROKER_STATUS.CONNECTED;
            this._accountInfo = {
                accountId: connData.account_id || credentials.account || 'MT5_Connected',
                balance: 10000,
                equity: 10000,
                dailyPnl: 0,
                openPositions: {},
                connected: true
            };
            this._emit('connected', { broker: this.name });
            return { status: 'success' };
        } catch (err) {
            this.status = BROKER_STATUS.ERROR;
            return { status: 'error', message: err.message };
        }
    }

    async getAccountInfo() {
        try {
            const data = await this._fetch(`/account?account_id=${encodeURIComponent(this._creds?.account || 'main')}`);
            if (data.status === 'success') {
                this._accountInfo = {
                    accountId: data.account_id || this._creds?.account || 'MT5_Connected',
                    balance: data.balance ?? this._accountInfo.balance,
                    equity: data.equity ?? this._accountInfo.equity,
                    dailyPnl: data.daily_pnl ?? 0,
                    openPositions: data.open_positions || {},
                    connected: true
                };
            }
        } catch (e) {
            // fall back to last known values
        }
        return { ...this._accountInfo };
    }

    async disconnect() {
        this.status = BROKER_STATUS.DISCONNECTED;
        this._accountInfo.connected = false;
        this._emit('disconnected', { broker: this.name });
    }

    async submitOrder(order) {
        try {
            const gate = (typeof window !== 'undefined' && typeof window.checkTradeRefusalGate === 'function')
                ? window.checkTradeRefusalGate()
                : { approved: true };

            if (!gate.approved) {
                return {
                    status: 'refused',
                    message: gate.reason,
                    refusal_reason: gate.reason
                };
            }

            const u = gate.uncertainty || 0.0;
            const expDetected = gate.expansion === 'DETECTED';

            const res = await fetch('http://localhost:8000/api/v1/gate/order', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    account_id: this._creds?.account || 'acc_1',
                    symbol: order.symbol,
                    side: order.side,
                    volume: order.volume,
                    stop_loss: order.stopLoss,
                    take_profit: order.takeProfit,
                    snapshot: {
                        strategy_id: "live_panel",
                        symbol: order.symbol,
                        epistemic_uncertainty: u,
                        expansion: expDetected ? "DETECTED" : "LOW",
                        vol_expansion_detected: expDetected,
                        regime: expDetected ? "high_volatility" : "ranging",
                        approved: gate.approved,
                        refusal_reason: gate.reason || null
                    }
                })
            });
            const data = await res.json();
            if (data.status === 'success' || data.approved) {
                this._emit('orderFilled', { ticket: data.ticket, fillPrice: data.fill_price || 0 });
                return { ...data, status: 'success', order_id: data.ticket };
            }
            return { status: 'refused', message: data.reason || data.detail || 'Gate Refused', ...data };
        } catch (err) {
            return { status: 'error', message: err.message };
        }
    }

    async closePosition(ticket) {
        try {
            const data = await this._fetch('/close', {
                method: 'POST',
                body: JSON.stringify({ account_id: this._creds?.account || 'main' })
            });
            return data;
        } catch (err) {
            return { status: 'error', message: err.message };
        }
    }
}

// --- OANDA Broker ---
class OANDABroker extends BaseBrokerAdapter {
    constructor() {
        super('OANDA');
        this._apiUrl = 'https://api-fxpractice.oanda.com';
        this._creds = null;
    }

    async connect(credentials) {
        this.status = BROKER_STATUS.CONNECTING;
        this._creds = credentials;

        try {
            const connRes = await fetch('http://localhost:8000/api/v1/broker/connect', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    broker_name: 'OANDA',
                    credentials: credentials
                })
            });
            const connData = await connRes.json();
            if (connData.status !== 'success') {
                this.status = BROKER_STATUS.ERROR;
                return { status: 'error', message: connData.message || 'OANDA login failed' };
            }

            // OANDA sandbox response verification succeeded, construct account info
            this.status = BROKER_STATUS.CONNECTED;
            this._accountInfo = {
                accountId: credentials.account_id,
                balance: 10000.0, // default placeholder, OANDA API sandbox balance can also be mocked
                equity: 10000.0,
                dailyPnl: 0,
                openPositions: {},
                connected: true
            };
            this._emit('connected', { broker: this.name });
            return { status: 'success' };
        } catch (err) {
            this.status = BROKER_STATUS.ERROR;
            return { status: 'error', message: err.message };
        }
    }

    async disconnect() {
        this.status = BROKER_STATUS.DISCONNECTED;
        this._accountInfo.connected = false;
        this._emit('disconnected', { broker: this.name });
    }

    async submitOrder(order) {
        try {
            const body = {
                order: {
                    type: 'MARKET',
                    instrument: order.symbol,
                    units: order.side === 'BUY' ? order.volume * 100000 : -order.volume * 100000,
                    stopLossOnFill: order.stopLoss ? { price: order.stopLoss.toString() } : undefined,
                    takeProfitOnFill: order.takeProfit ? { price: order.takeProfit.toString() } : undefined
                }
            };
            const res = await fetch(`${this._apiUrl}/v3/accounts/${this._creds.account_id}/orders`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${this._creds.access_token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(body)
            });
            const data = await res.json();
            if (data.orderFillTransaction) {
                return { status: 'success', ticket: data.orderFillTransaction.id, fillPrice: parseFloat(data.orderFillTransaction.price) };
            }
            return { status: 'error', message: data.errorMessage || 'OANDA order failed' };
        } catch (err) {
            return { status: 'error', message: err.message };
        }
    }

    async closePosition(ticket) {
        try {
            const res = await fetch(`${this._apiUrl}/v3/accounts/${this._creds.account_id}/trades/${ticket}/close`, {
                method: 'PUT',
                headers: { Authorization: `Bearer ${this._creds.access_token}` }
            });
            const data = await res.json();
            if (data.orderFillTransaction) {
                return { status: 'success', fillPrice: parseFloat(data.orderFillTransaction.price) };
            }
            return { status: 'error', message: data.errorMessage || 'Close failed' };
        } catch (err) {
            return { status: 'error', message: err.message };
        }
    }
}

// --- BrokerEngine ---
const SESSION_STORAGE_KEY = 'apex_connected_broker_session';

class BrokerEngine {
    constructor() {
        this.adapters = {
            'Simulation': new SimulationBroker(),
            'MetaTrader 5': new MT5Broker(),
            'OANDA': new OANDABroker()
        };
        this._activeAdapter = this.adapters['Simulation'];
        this._listeners = [];

        // Forward events from active adapter
        Object.values(this.adapters).forEach(adapter => {
            adapter.on((event, data) => this._emit(event, data));
        });

        // Auto-restore saved session asynchronously if available
        this.restoreSavedSession();
    }

    on(callback) { this._listeners.push(callback); }
    _emit(event, data) { this._listeners.forEach(cb => cb(event, data)); }

    getActiveBroker() { return this._activeAdapter.name; }

    isConnected() { return this._activeAdapter.isConnected(); }

    getAvailableBrokers() {
        return Object.keys(this.adapters);
    }

    getSavedSession() {
        try {
            const raw = localStorage.getItem(SESSION_STORAGE_KEY);
            return raw ? JSON.parse(raw) : null;
        } catch (e) {
            return null;
        }
    }

    saveSession(brokerName, credentials, accountInfo) {
        try {
            const session = {
                brokerName,
                credentials,
                accountInfo,
                connectedAt: Date.now()
            };
            localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
        } catch (e) {
            console.warn('Failed to save broker session:', e);
        }
    }

    clearSession() {
        try {
            localStorage.removeItem(SESSION_STORAGE_KEY);
        } catch (e) {}
    }

    async restoreSavedSession() {
        const session = this.getSavedSession();
        if (!session || !session.brokerName || session.brokerName === 'Simulation') return;

        console.log(`Restoring saved broker session for ${session.brokerName}...`);
        const result = await this.connect(session.brokerName, session.credentials || {});
        if (result.status === 'success') {
            console.log(`Successfully restored session for ${session.brokerName}`);
        } else {
            console.warn(`Failed to restore session for ${session.brokerName}:`, result.message);
            this.clearSession();
        }
    }

    async connect(brokerName, credentials = {}) {
        const adapter = this.adapters[brokerName];
        if (!adapter) return { status: 'error', message: `Unknown broker: ${brokerName}` };

        const result = await adapter.connect(credentials);
        if (result.status === 'success') {
            this._activeAdapter = adapter;
            const info = await adapter.getAccountInfo();
            this.saveSession(brokerName, credentials, info);
            this._emit('brokerChanged', { broker: brokerName, accountInfo: info });
        }
        return result;
    }

    async disconnect() {
        await this._activeAdapter.disconnect();
        this.clearSession();
        this._activeAdapter = this.adapters['Simulation'];
        this._emit('brokerChanged', { broker: 'Simulation' });
    }

    async submitOrder(order) {
        return this._activeAdapter.submitOrder(order);
    }

    async closePosition(ticket) {
        return this._activeAdapter.closePosition(ticket);
    }

    async getAccountInfo() {
        return this._activeAdapter.getAccountInfo();
    }

    getPositions() {
        return this._activeAdapter.getPositions();
    }

    updateSimPrice(price) {
        const sim = this.adapters['Simulation'];
        if (sim && this._activeAdapter.name === 'Simulation') {
            sim.updateBasePrice(price);
        }
    }
}
