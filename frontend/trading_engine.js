/**
 * Apex Trading Terminal — Trading Engine (Phase 7)
 * Order lifecycle management, position tracking, and pre-trade risk checks.
 */

// --- Order States ---
const ORDER_STATE = {
    PENDING: 'pending',
    SUBMITTED: 'submitted',
    FILLED: 'filled',
    PARTIAL_FILL: 'partial_fill',
    REJECTED: 'rejected',
    CANCELLED: 'cancelled'
};

// --- Order ---
class TradeOrder {
    constructor(symbol, side, volume, options = {}) {
        this.id = crypto.randomUUID ? crypto.randomUUID() : `ord_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`;
        this.clientOrderId = `co_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`;
        this.symbol = symbol;
        this.side = side.toUpperCase(); // BUY | SELL
        this.volume = volume;
        this.stopLoss = options.stopLoss || null;
        this.takeProfit = options.takeProfit || null;
        this.type = options.type || 'MARKET'; // MARKET | LIMIT | STOP
        this.limitPrice = options.limitPrice || null;
        this.state = ORDER_STATE.PENDING;
        this.ticket = null;
        this.fillPrice = null;
        this.fillVolume = 0;
        this.rejectReason = null;
        this.createdAt = Date.now();
        this.updatedAt = Date.now();
        this.accountId = options.accountId || 'acc_1';
    }

    transition(newState, meta = {}) {
        this.state = newState;
        this.updatedAt = Date.now();
        if (meta.ticket) this.ticket = meta.ticket;
        if (meta.fillPrice) this.fillPrice = meta.fillPrice;
        if (meta.fillVolume) this.fillVolume = meta.fillVolume;
        if (meta.rejectReason) this.rejectReason = meta.rejectReason;
    }

    isOpen() {
        return [ORDER_STATE.PENDING, ORDER_STATE.SUBMITTED].includes(this.state);
    }

    isFinal() {
        return [ORDER_STATE.FILLED, ORDER_STATE.REJECTED, ORDER_STATE.CANCELLED].includes(this.state);
    }

    serialize() {
        return {
            id: this.id,
            clientOrderId: this.clientOrderId,
            symbol: this.symbol,
            side: this.side,
            volume: this.volume,
            stopLoss: this.stopLoss,
            takeProfit: this.takeProfit,
            type: this.type,
            state: this.state,
            ticket: this.ticket,
            fillPrice: this.fillPrice,
            fillVolume: this.fillVolume,
            rejectReason: this.rejectReason,
            createdAt: this.createdAt,
            updatedAt: this.updatedAt,
            accountId: this.accountId
        };
    }
}

// --- Position ---
class Position {
    constructor(order) {
        this.ticket = order.ticket || `pos_${Date.now()}`;
        this.symbol = order.symbol;
        this.side = order.side;
        this.volume = order.fillVolume || order.volume;
        this.entryPrice = order.fillPrice || 0;
        this.currentPrice = order.fillPrice || 0;
        this.stopLoss = order.stopLoss;
        this.takeProfit = order.takeProfit;
        this.floatingPnl = 0;
        this.closedPnl = 0;
        this.openedAt = Date.now();
        this.closedAt = null;
        this.isOpen = true;
        this.accountId = order.accountId || 'acc_1';
    }

    updatePrice(price) {
        this.currentPrice = price;
        const multiplier = this.side === 'BUY' ? 1 : -1;
        this.floatingPnl = multiplier * (price - this.entryPrice) * this.volume * 100000;
    }

    close(closePrice) {
        this.closedPnl = this.floatingPnl;
        this.currentPrice = closePrice;
        this.isOpen = false;
        this.closedAt = Date.now();
    }

    serialize() {
        return {
            ticket: this.ticket,
            symbol: this.symbol,
            side: this.side,
            volume: this.volume,
            entryPrice: this.entryPrice,
            currentPrice: this.currentPrice,
            floatingPnl: this.floatingPnl,
            closedPnl: this.closedPnl,
            stopLoss: this.stopLoss,
            takeProfit: this.takeProfit,
            isOpen: this.isOpen,
            openedAt: this.openedAt,
            closedAt: this.closedAt,
            accountId: this.accountId
        };
    }
}

// --- RiskManager ---
class RiskManager {
    constructor(config = {}) {
        this.maxPositionSize = config.maxPositionSize || 10.0;
        this.maxDailyLoss = config.maxDailyLoss || -2000;
        this.maxDrawdown = config.maxDrawdown || -0.15;
        this.maxOpenPositions = config.maxOpenPositions || 20;
        this.maxLeverage = config.maxLeverage || 50;

        this.dailyPnl = 0;
        this.peakEquity = 10000;
        this.currentEquity = 10000;
    }

    checkOrder(order, positions, accountEquity) {
        const checks = [];

        // Account equity
        if (accountEquity) this.currentEquity = accountEquity;

        // Max position size
        if (order.volume > this.maxPositionSize) {
            checks.push({ pass: false, reason: `Volume ${order.volume} exceeds max ${this.maxPositionSize}` });
        }

        // Max open positions
        const openCount = positions.filter(p => p.isOpen).length;
        if (openCount >= this.maxOpenPositions) {
            checks.push({ pass: false, reason: `Max open positions (${this.maxOpenPositions}) reached` });
        }

        // Daily loss limit
        if (this.dailyPnl <= this.maxDailyLoss) {
            checks.push({ pass: false, reason: `Daily loss limit reached (${this.dailyPnl})` });
        }

        // Drawdown
        const dd = this.currentEquity > 0 ? (this.peakEquity - this.currentEquity) / this.peakEquity : 0;
        if (dd >= this.maxDrawdown) {
            checks.push({ pass: false, reason: `Max drawdown (${(this.maxDrawdown * 100).toFixed(0)}%) reached` });
        }

        // Leverage check
        const notional = order.volume * 100000;
        const leverage = this.currentEquity > 0 ? notional / this.currentEquity : 999;
        if (leverage > this.maxLeverage) {
            checks.push({ pass: false, reason: `Leverage ${leverage.toFixed(1)}x exceeds max ${this.maxLeverage}x` });
        }

        const failed = checks.filter(c => !c.pass);
        return {
            approved: failed.length === 0,
            checks: checks,
            failed: failed
        };
    }

    updateEquity(equity) {
        this.currentEquity = equity;
        if (equity > this.peakEquity) this.peakEquity = equity;
    }

    updateDailyPnl(pnl) {
        this.dailyPnl = pnl;
    }
}

// --- OrderManager ---
class OrderManager {
    constructor(brokerEngine, options = {}) {
        this.broker = brokerEngine;
        this.orders = [];
        this._listeners = [];
        this.riskManager = options.riskManager || new RiskManager();
    }

    on(callback) {
        this._listeners.push(callback);
    }

    _emit(event, data) {
        this._listeners.forEach(cb => cb(event, data));
    }

    async submitOrder(symbol, side, volume, options = {}) {
        const order = new TradeOrder(symbol, side, volume, options);

        // Pre-trade Guardian & EDL Uncertainty / Expansion Gate (ADR 002)
        const gateCheck = (typeof window !== 'undefined' && typeof window.checkTradeRefusalGate === 'function')
            ? window.checkTradeRefusalGate()
            : { approved: true };

        if (!gateCheck.approved) {
            order.transition(ORDER_STATE.REJECTED, { rejectReason: gateCheck.reason });
            this.orders.push(order);
            this._emit('orderRejected', { order, reason: gateCheck.reason });
            if (typeof window !== 'undefined' && window.appendJournalLog) {
                window.appendJournalLog(`[REFUSAL GATE] Order BLOCKED: ${gateCheck.reason}`, 'text-red');
            }
            return order;
        }

        // Risk check
        const positions = this.broker.getPositions();
        const accountInfo = this.broker.getAccountInfo();
        const riskCheck = this.riskManager.checkOrder(order, positions, accountInfo?.equity);

        if (!riskCheck.approved) {
            order.transition(ORDER_STATE.REJECTED, { rejectReason: riskCheck.failed[0].reason });
            this.orders.push(order);
            this._emit('orderRejected', { order, reason: riskCheck.failed[0].reason, checks: riskCheck.checks });
            return order;
        }

        order.transition(ORDER_STATE.SUBMITTED);
        this.orders.push(order);
        this._emit('orderSubmitted', { order });

        try {
            const result = await this.broker.submitOrder(order);
            if (result.status === 'success') {
                order.transition(ORDER_STATE.FILLED, {
                    ticket: result.ticket,
                    fillPrice: result.fillPrice || 0,
                    fillVolume: volume
                });
                this._emit('orderFilled', { order, ticket: result.ticket });
            } else {
                order.transition(ORDER_STATE.REJECTED, { rejectReason: result.message || 'Broker rejected' });
                this._emit('orderRejected', { order, reason: result.message });
            }
        } catch (err) {
            order.transition(ORDER_STATE.REJECTED, { rejectReason: err.message || 'Network error' });
            this._emit('orderRejected', { order, reason: err.message });
        }

        return order;
    }

    async closePosition(ticket) {
        try {
            const result = await this.broker.closePosition(ticket);
            this._emit('positionClosed', { ticket, result });
            return result;
        } catch (err) {
            this._emit('error', { message: `Close failed: ${err.message}` });
            return { status: 'error', message: err.message };
        }
    }

    async cancelOrder(orderId) {
        const order = this.orders.find(o => o.id === orderId);
        if (!order) return { status: 'error', message: 'Order not found' };
        if (!order.isOpen()) return { status: 'error', message: 'Order already final' };

        order.transition(ORDER_STATE.CANCELLED);
        this._emit('orderCancelled', { order });
        return { status: 'success' };
    }

    getOpenOrders() {
        return this.orders.filter(o => o.isOpen());
    }

    getOrderHistory() {
        return this.orders.filter(o => o.isFinal());
    }

    getAllOrders() {
        return [...this.orders];
    }
}

// --- PositionManager ---
class PositionManager {
    constructor() {
        this.positions = [];
        this._listeners = [];
        this._history = [];
    }

    on(callback) {
        this._listeners.push(callback);
    }

    _emit(event, data) {
        this._listeners.forEach(cb => cb(event, data));
    }

    openFromOrder(order) {
        const existing = this.positions.find(p => p.ticket === order.ticket && p.isOpen);
        if (existing) return existing;

        const pos = new Position(order);
        this.positions.push(pos);
        this._emit('positionOpened', { position: pos });
        return pos;
    }

    close(ticket, closePrice) {
        const pos = this.positions.find(p => p.ticket === ticket && p.isOpen);
        if (!pos) return null;

        pos.close(closePrice);
        this._history.push({ ...pos.serialize() });
        this._emit('positionClosed', { position: pos });
        return pos;
    }

    updatePrices(tick) {
        this.positions.forEach(pos => {
            if (!pos.isOpen) return;
            if (pos.symbol !== ticket.instrument && pos.symbol !== ticket.symbol) return;
            pos.updatePrice(ticket.price || (ticket.bid + ticket.ask) / 2);
        });
    }

    getOpenPositions() {
        return this.positions.filter(p => p.isOpen);
    }

    getPosition(ticket) {
        return this.positions.find(p => p.ticket === ticket);
    }

    getAllPositions() {
        return [...this.positions];
    }

    getClosedPositions() {
        return this._history;
    }

    getTotalFloatingPnl() {
        return this.positions
            .filter(p => p.isOpen)
            .reduce((sum, p) => sum + p.floatingPnl, 0);
    }

    getTotalClosedPnl() {
        return this._history.reduce((sum, p) => sum + p.closedPnl, 0);
    }
}

// --- TradingEngine ---
class TradingEngine {
    constructor(brokerEngine, options = {}) {
        this.broker = brokerEngine;
        this.riskManager = options.riskManager || new RiskManager();
        this.orderManager = new OrderManager(brokerEngine, { riskManager: this.riskManager });
        this.positionManager = new PositionManager();
        this._listeners = [];

        // Wire order filled → position opened
        this.orderManager.on((event, data) => {
            if (event === 'orderFilled') {
                this.positionManager.openFromOrder(data.order);
            }
            this._emit(event, data);
        });
    }

    on(callback) {
        this._listeners.push(callback);
        this.orderManager.on(callback);
        this.positionManager.on(callback);
    }

    _emit(event, data) {
        this._listeners.forEach(cb => cb(event, data));
    }

    async submitOrder(symbol, side, volume, options = {}) {
        return this.orderManager.submitOrder(symbol, side, volume, options);
    }

    async closePosition(ticket) {
        const result = await this.orderManager.closePosition(ticket);
        if (result.status === 'success') {
            this.positionManager.close(ticket, result.fillPrice || 0);
        }
        return result;
    }

    updatePrices(tickData) {
        this.positionManager.updatePrices(tickData);
    }

    updateAccountInfo(accountInfo) {
        if (accountInfo) {
            this.riskManager.updateEquity(accountInfo.equity);
            this.riskManager.updateDailyPnl(accountInfo.dailyPnl || 0);
        }
    }

    getSummary() {
        const openPositions = this.positionManager.getOpenPositions();
        const openOrders = this.orderManager.getOpenOrders();
        const floatingPnl = this.positionManager.getTotalFloatingPnl();
        const closedPnl = this.positionManager.getTotalClosedPnl();

        return {
            openPositionsCount: openPositions.length,
            openOrdersCount: openOrders.length,
            floatingPnl: floatingPnl,
            closedPnl: closedPnl,
            totalPnl: floatingPnl + closedPnl,
            dailyPnl: this.riskManager.dailyPnl,
            equity: this.riskManager.currentEquity,
            positions: openPositions.map(p => p.serialize()),
            orders: openOrders.map(o => o.serialize())
        };
    }

    dispose() {
        this._listeners = [];
    }
}
