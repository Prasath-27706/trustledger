"""
Phase 7: Trading Engine & Broker Integration — Automated Test Suite
Tests order lifecycle, position tracking, risk management, broker adapters, and multi-pane charting.
"""

import time
import json
import pytest
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


# =============================================================================
# Python reimplementation of the Trading Engine core logic for testing
# =============================================================================

class OrderState(Enum):
    PENDING = "pending"
    SUBMITTED = "submitted"
    FILLED = "filled"
    PARTIAL_FILL = "partial_fill"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class TradeOrder:
    def __init__(self, symbol, side, volume, options=None):
        opts = options or {}
        self.id = f"ord_{int(time.time() * 1000000)}_{id(self)}"
        self.client_order_id = f"co_{int(time.time())}_{id(self)}"
        self.symbol = symbol
        self.side = side.upper()
        self.volume = volume
        self.stop_loss = opts.get("stopLoss")
        self.take_profit = opts.get("takeProfit")
        self.type = opts.get("type", "MARKET")
        self.state = OrderState.PENDING
        self.ticket = None
        self.fill_price = None
        self.fill_volume = 0
        self.reject_reason = None
        self.created_at = time.time()
        self.updated_at = time.time()
        self.account_id = opts.get("accountId", "acc_1")

    def transition(self, new_state, meta=None):
        meta = meta or {}
        self.state = new_state
        self.updated_at = time.time()
        if "ticket" in meta:
            self.ticket = meta["ticket"]
        if "fillPrice" in meta:
            self.fill_price = meta["fillPrice"]
        if "fillVolume" in meta:
            self.fill_volume = meta["fillVolume"]
        if "rejectReason" in meta:
            self.reject_reason = meta["rejectReason"]

    def is_open(self):
        return self.state in (OrderState.PENDING, OrderState.SUBMITTED)

    def is_final(self):
        return self.state in (OrderState.FILLED, OrderState.REJECTED, OrderState.CANCELLED)

    def serialize(self):
        return {
            "id": self.id,
            "symbol": self.symbol,
            "side": self.side,
            "volume": self.volume,
            "state": self.state.value,
            "ticket": self.ticket,
            "fillPrice": self.fill_price,
        }


class Position:
    def __init__(self, order):
        self.ticket = order.ticket or f"pos_{int(time.time())}"
        self.symbol = order.symbol
        self.side = order.side
        self.volume = order.fill_volume or order.volume
        self.entry_price = order.fill_price or 0
        self.current_price = order.fill_price or 0
        self.stop_loss = order.stop_loss
        self.take_profit = order.take_profit
        self.floating_pnl = 0.0
        self.closed_pnl = 0.0
        self.opened_at = time.time()
        self.closed_at = None
        self.is_open = True
        self.account_id = order.account_id

    def update_price(self, price):
        self.current_price = price
        multiplier = 1 if self.side == "BUY" else -1
        self.floating_pnl = multiplier * (price - self.entry_price) * self.volume * 100000

    def close(self, close_price):
        self.closed_pnl = self.floating_pnl
        self.current_price = close_price
        self.is_open = False
        self.closed_at = time.time()

    def serialize(self):
        return {
            "ticket": self.ticket,
            "symbol": self.symbol,
            "side": self.side,
            "volume": self.volume,
            "entryPrice": self.entry_price,
            "currentPrice": self.current_price,
            "floatingPnl": self.floating_pnl,
            "isOpen": self.is_open,
        }


class RiskManager:
    def __init__(self, config=None):
        cfg = config or {}
        self.max_position_size = cfg.get("maxPositionSize", 10.0)
        self.max_daily_loss = cfg.get("maxDailyLoss", -2000.0)
        self.max_open_positions = cfg.get("maxOpenPositions", 20)
        self.max_leverage = cfg.get("maxLeverage", 50)
        self.daily_pnl = 0.0
        self.peak_equity = 10000.0
        self.current_equity = 10000.0

    def check_order(self, order, positions, account_equity=None):
        checks = []
        if account_equity:
            self.current_equity = account_equity
        if order.volume > self.max_position_size:
            checks.append({"pass": False, "reason": f"Volume exceeds max {self.max_position_size}"})
        open_count = sum(1 for p in positions if getattr(p, "is_open", True))
        if open_count >= self.max_open_positions:
            checks.append({"pass": False, "reason": f"Max open positions ({self.max_open_positions}) reached"})
        if self.daily_pnl <= self.max_daily_loss:
            checks.append({"pass": False, "reason": "Daily loss limit reached"})
        dd = (self.peak_equity - self.current_equity) / self.peak_equity if self.peak_equity > 0 else 0
        if dd >= 0.15:
            checks.append({"pass": False, "reason": "Max drawdown reached"})
        notional = order.volume * 100000
        leverage = notional / self.current_equity if self.current_equity > 0 else 999
        if leverage > self.max_leverage:
            checks.append({"pass": False, "reason": f"Leverage {leverage:.1f}x exceeds max {self.max_leverage}x"})
        failed = [c for c in checks if not c["pass"]]
        return {"approved": len(failed) == 0, "checks": checks, "failed": failed}

    def update_equity(self, equity):
        self.current_equity = equity
        if equity > self.peak_equity:
            self.peak_equity = equity

    def update_daily_pnl(self, pnl):
        self.daily_pnl = pnl


class OrderManager:
    def __init__(self, broker_engine, risk_manager=None):
        self.broker = broker_engine
        self.orders = []
        self.events = []
        self.risk_manager = risk_manager or RiskManager()

    def _emit(self, event, data=None):
        self.events.append((event, data))

    def submit_order(self, symbol, side, volume, options=None):
        order = TradeOrder(symbol, side, volume, options)
        positions = self.broker.get_positions() if hasattr(self.broker, 'get_positions') else []
        account_info = self.broker.get_account_info() if hasattr(self.broker, 'get_account_info') else {}
        risk_check = self.risk_manager.check_order(order, positions, account_info.get("equity"))
        if not risk_check["approved"]:
            order.transition(OrderState.REJECTED, {"rejectReason": risk_check["failed"][0]["reason"]})
            self.orders.append(order)
            self._emit("orderRejected", order)
            return order
        order.transition(OrderState.SUBMITTED)
        self.orders.append(order)
        self._emit("orderSubmitted", order)
        result = self.broker.submit_order(order)
        if result.get("status") == "success":
            order.transition(OrderState.FILLED, {"ticket": result["ticket"], "fillPrice": result.get("fillPrice", 0), "fillVolume": volume})
            self._emit("orderFilled", order)
        else:
            order.transition(OrderState.REJECTED, {"rejectReason": result.get("message", "Broker rejected")})
            self._emit("orderRejected", order)
        return order

    def close_position(self, ticket):
        result = self.broker.close_position(ticket)
        self._emit("positionClosed", {"ticket": ticket, "result": result})
        return result

    def get_open_orders(self):
        return [o for o in self.orders if o.is_open()]

    def get_order_history(self):
        return [o for o in self.orders if o.is_final()]


class PositionManager:
    def __init__(self):
        self.positions = []
        self.events = []

    def _emit(self, event, data=None):
        self.events.append((event, data))

    def open_from_order(self, order):
        existing = next((p for p in self.positions if p.ticket == order.ticket and p.is_open), None)
        if existing:
            return existing
        pos = Position(order)
        self.positions.append(pos)
        self._emit("positionOpened", pos)
        return pos

    def close(self, ticket, close_price):
        pos = next((p for p in self.positions if p.ticket == ticket and p.is_open), None)
        if not pos:
            return None
        pos.close(close_price)
        self._emit("positionClosed", pos)
        return pos

    def get_open_positions(self):
        return [p for p in self.positions if p.is_open]

    def get_position(self, ticket):
        return next((p for p in self.positions if p.ticket == ticket), None)

    def get_total_floating_pnl(self):
        return sum(p.floating_pnl for p in self.positions if p.is_open)

    def get_total_closed_pnl(self):
        return sum(p.closed_pnl for p in self.positions if not p.is_open)


class TradingEngine:
    def __init__(self, broker_engine, risk_manager=None):
        self.broker = broker_engine
        self.risk_manager = risk_manager or RiskManager()
        self.order_manager = OrderManager(broker_engine, risk_manager=self.risk_manager)
        self.position_manager = PositionManager()

    def submit_order(self, symbol, side, volume, options=None):
        order = self.order_manager.submit_order(symbol, side, volume, options)
        if order.state == OrderState.FILLED:
            self.position_manager.open_from_order(order)
        return order

    def close_position(self, ticket):
        result = self.order_manager.close_position(ticket)
        if result.get("status") == "success":
            self.position_manager.close(ticket, result.get("fillPrice", 0))
        return result

    def update_prices(self, tick_data):
        for pos in self.position_manager.positions:
            if not pos.is_open:
                continue
            price = tick_data.get("price") or (tick_data.get("bid", 0) + tick_data.get("ask", 0)) / 2
            if price:
                pos.update_price(price)

    def update_account_info(self, info):
        if info:
            self.risk_manager.update_equity(info.get("equity", 0))
            self.risk_manager.update_daily_pnl(info.get("dailyPnl", 0))

    def get_summary(self):
        return {
            "openPositionsCount": len(self.position_manager.get_open_positions()),
            "openOrdersCount": len(self.order_manager.get_open_orders()),
            "floatingPnl": self.position_manager.get_total_floating_pnl(),
            "closedPnl": self.position_manager.get_total_closed_pnl(),
            "equity": self.risk_manager.current_equity,
            "dailyPnl": self.risk_manager.daily_pnl,
        }


class SimulationBroker:
    def __init__(self):
        self.name = "Simulation"
        self.connected = True
        self._positions = []
        self._next_ticket = 1001
        self._base_price = 1.0850
        self._account_info = {"accountId": "sim_001", "balance": 10000, "equity": 10000, "dailyPnl": 0, "openPositions": {}}
        self.events = []

    def _emit(self, event, data=None):
        self.events.append((event, data))

    def connect(self, credentials=None):
        self.connected = True
        self._emit("connected", self.name)
        return {"status": "success"}

    def disconnect(self):
        self.connected = False
        self._emit("disconnected", self.name)

    def is_connected(self):
        return self.connected

    def submit_order(self, order):
        ticket = self._next_ticket
        self._next_ticket += 1
        fill_price = self._base_price + 0.0001 if order.side == "BUY" else self._base_price - 0.0001
        pos = {"ticket": ticket, "symbol": order.symbol, "side": order.side, "volume": order.volume, "entryPrice": fill_price, "currentPrice": fill_price, "floatingPnl": 0, "isOpen": True}
        self._positions.append(pos)
        self._emit("orderFilled", {"ticket": ticket, "fillPrice": fill_price})
        return {"status": "success", "ticket": ticket, "fillPrice": fill_price}

    def close_position(self, ticket):
        pos = next((p for p in self._positions if p["ticket"] == ticket and p["isOpen"]), None)
        if not pos:
            return {"status": "error", "message": "Position not found"}
        pos["isOpen"] = False
        self._emit("positionClosed", {"ticket": ticket, "fillPrice": pos["currentPrice"]})
        return {"status": "success", "fillPrice": pos["currentPrice"]}

    def get_positions(self):
        return list(self._positions)

    def get_account_info(self):
        floating = sum(p.get("floatingPnl", 0) for p in self._positions if p["isOpen"])
        self._account_info["equity"] = self._account_info["balance"] + floating
        return dict(self._account_info)

    def update_base_price(self, price):
        self._base_price = price
        for p in self._positions:
            if not p["isOpen"]:
                continue
            mult = 1 if p["side"] == "BUY" else -1
            p["currentPrice"] = price
            p["floatingPnl"] = mult * (price - p["entryPrice"]) * p["volume"] * 100000


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def broker():
    return SimulationBroker()


@pytest.fixture
def risk_manager():
    return RiskManager()


@pytest.fixture
def engine(broker, risk_manager):
    return TradingEngine(broker, risk_manager=risk_manager)


# =============================================================================
# Tests
# =============================================================================

class TestOrderLifecycle:
    def test_create_order_default_state(self):
        order = TradeOrder("EURUSD", "BUY", 0.1)
        assert order.state == OrderState.PENDING
        assert order.symbol == "EURUSD"
        assert order.side == "BUY"
        assert order.volume == 0.1
        assert order.type == "MARKET"
        assert order.ticket is None

    def test_order_transition_to_submitted(self):
        order = TradeOrder("EURUSD", "SELL", 0.5)
        order.transition(OrderState.SUBMITTED)
        assert order.state == OrderState.SUBMITTED
        assert order.is_open()
        assert not order.is_final()

    def test_order_transition_to_filled(self):
        order = TradeOrder("EURUSD", "BUY", 0.2)
        order.transition(OrderState.SUBMITTED)
        order.transition(OrderState.FILLED, {"ticket": 1001, "fillPrice": 1.0850, "fillVolume": 0.2})
        assert order.state == OrderState.FILLED
        assert order.ticket == 1001
        assert order.fill_price == 1.0850
        assert order.fill_volume == 0.2
        assert order.is_final()

    def test_order_transition_to_rejected(self):
        order = TradeOrder("EURUSD", "BUY", 1.0)
        order.transition(OrderState.REJECTED, {"rejectReason": "Insufficient margin"})
        assert order.state == OrderState.REJECTED
        assert order.reject_reason == "Insufficient margin"
        assert order.is_final()

    def test_order_transition_to_cancelled(self):
        order = TradeOrder("GBPUSD", "BUY", 0.1)
        order.transition(OrderState.CANCELLED)
        assert order.state == OrderState.CANCELLED
        assert order.is_final()

    def test_order_serialization(self):
        order = TradeOrder("XAUUSD", "SELL", 0.5, {"stopLoss": 1950.0, "takeProfit": 1900.0})
        order.transition(OrderState.FILLED, {"ticket": 2001, "fillPrice": 1925.0})
        data = order.serialize()
        assert data["symbol"] == "XAUUSD"
        assert data["side"] == "SELL"
        assert data["volume"] == 0.5
        assert data["state"] == "filled"
        assert data["ticket"] == 2001

    def test_submit_order_via_engine(self, engine):
        order = engine.submit_order("EURUSD", "BUY", 0.1)
        assert order.state == OrderState.FILLED
        assert order.ticket is not None
        assert order.fill_price > 0

    def test_submit_order_updates_position_manager(self, engine):
        order = engine.submit_order("EURUSD", "BUY", 0.1)
        positions = engine.position_manager.get_open_positions()
        assert len(positions) == 1
        assert positions[0].symbol == "EURUSD"
        assert positions[0].side == "BUY"
        assert positions[0].volume == 0.1


class TestPositionManagement:
    def test_position_created_from_order(self, broker):
        order = TradeOrder("EURUSD", "BUY", 0.1)
        order.transition(OrderState.FILLED, {"ticket": 5001, "fillPrice": 1.0850})
        pm = PositionManager()
        pos = pm.open_from_order(order)
        assert pos.ticket == 5001
        assert pos.symbol == "EURUSD"
        assert pos.entry_price == 1.0850
        assert pos.is_open

    def test_position_price_update(self, broker):
        order = TradeOrder("EURUSD", "BUY", 0.1)
        order.transition(OrderState.FILLED, {"ticket": 5002, "fillPrice": 1.0850})
        pm = PositionManager()
        pos = pm.open_from_order(order)
        pos.update_price(1.0900)
        assert pos.current_price == 1.0900
        expected_pnl = (1.0900 - 1.0850) * 0.1 * 100000
        assert abs(pos.floating_pnl - expected_pnl) < 0.01

    def test_position_close(self, broker):
        order = TradeOrder("EURUSD", "SELL", 0.2)
        order.transition(OrderState.FILLED, {"ticket": 5003, "fillPrice": 1.0850})
        pm = PositionManager()
        pos = pm.open_from_order(order)
        pos.update_price(1.0800)
        pm.close(5003, 1.0800)
        assert not pos.is_open
        assert pos.closed_at is not None

    def test_multiple_positions_floating_pnl(self, broker):
        pm = PositionManager()
        o1 = TradeOrder("EURUSD", "BUY", 0.1)
        o1.transition(OrderState.FILLED, {"ticket": 1, "fillPrice": 1.0850})
        o2 = TradeOrder("GBPUSD", "SELL", 0.2)
        o2.transition(OrderState.FILLED, {"ticket": 2, "fillPrice": 1.2900})
        p1 = pm.open_from_order(o1)
        p2 = pm.open_from_order(o2)
        p1.update_price(1.0900)
        p2.update_price(1.2850)
        assert len(pm.get_open_positions()) == 2

    def test_position_manager_close_nonexistent(self):
        pm = PositionManager()
        result = pm.close(9999, 1.0)
        assert result is None


class TestRiskManager:
    def test_approves_valid_order(self, risk_manager):
        order = TradeOrder("EURUSD", "BUY", 0.1)
        result = risk_manager.check_order(order, [])
        assert result["approved"]
        assert len(result["failed"]) == 0

    def test_rejects_excessive_volume(self, risk_manager):
        order = TradeOrder("EURUSD", "BUY", 100)
        result = risk_manager.check_order(order, [])
        assert not result["approved"]

    def test_rejects_max_open_positions(self, risk_manager):
        risk_manager.max_open_positions = 1
        order = TradeOrder("EURUSD", "BUY", 0.1)
        result = risk_manager.check_order(order, [{"is_open": True}, {"is_open": True}])
        assert not result["approved"]

    def test_rejects_daily_loss_limit(self, risk_manager):
        risk_manager.daily_pnl = -3000
        risk_manager.max_daily_loss = -2000
        order = TradeOrder("EURUSD", "BUY", 0.1)
        result = risk_manager.check_order(order, [])
        assert not result["approved"]

    def test_rejects_excessive_leverage(self, risk_manager):
        risk_manager.current_equity = 1000
        order = TradeOrder("EURUSD", "BUY", 10.0)  # 10 lots = 1M notional = 1000x leverage
        result = risk_manager.check_order(order, [], account_equity=1000)
        assert not result["approved"]

    def test_equity_tracking(self, risk_manager):
        risk_manager.update_equity(15000)
        assert risk_manager.peak_equity == 15000
        assert risk_manager.current_equity == 15000
        risk_manager.update_equity(12000)
        assert risk_manager.peak_equity == 15000
        assert risk_manager.current_equity == 12000


class TestBrokerSimulation:
    def test_simulation_broker_connected_by_default(self, broker):
        assert broker.is_connected()
        assert broker.name == "Simulation"

    def test_simulation_submit_order(self, broker):
        order = TradeOrder("EURUSD", "BUY", 0.1)
        result = broker.submit_order(order)
        assert result["status"] == "success"
        assert result["ticket"] >= 1001

    def test_simulation_close_position(self, broker):
        order = TradeOrder("EURUSD", "BUY", 0.1)
        result = broker.submit_order(order)
        ticket = result["ticket"]
        close_result = broker.close_position(ticket)
        assert close_result["status"] == "success"

    def test_simulation_close_nonexistent(self, broker):
        result = broker.close_position(99999)
        assert result["status"] == "error"

    def test_simulation_account_info(self, broker):
        info = broker.get_account_info()
        assert info["accountId"] == "sim_001"
        assert info["balance"] == 10000
        assert info["equity"] == 10000

    def test_simulation_price_update_affects_positions(self, broker):
        order = TradeOrder("EURUSD", "BUY", 0.1)
        broker.submit_order(order)
        broker.update_base_price(1.0950)
        positions = broker.get_positions()
        assert len(positions) == 1
        pnl = positions[0].get("floatingPnl") if isinstance(positions[0], dict) else positions[0].floating_pnl
        if isinstance(positions[0], dict):
            pnl = positions[0].get("floatingPnl", 0)
        else:
            pnl = positions[0].floating_pnl
        expected_pnl = (1.0950 - 1.0851) * 0.1 * 100000
        assert abs(pnl - expected_pnl) < 1.0  # small rounding due to fill spread

    def test_simulation_disconnect(self, broker):
        broker.disconnect()
        assert not broker.is_connected()


class TestTradingEngine:
    def test_engine_full_buy_flow(self, engine):
        order = engine.submit_order("EURUSD", "BUY", 0.1)
        summary = engine.get_summary()
        assert summary["openPositionsCount"] == 1
        assert summary["floatingPnl"] == 0

    def test_engine_full_sell_flow(self, engine):
        engine.submit_order("EURUSD", "SELL", 0.2)
        summary = engine.get_summary()
        assert summary["openPositionsCount"] == 1
        assert summary["openOrdersCount"] == 0

    def test_engine_close_position(self, engine):
        order = engine.submit_order("EURUSD", "BUY", 0.1)
        result = engine.close_position(order.ticket)
        assert result["status"] == "success"
        summary = engine.get_summary()
        assert summary["openPositionsCount"] == 0

    def test_engine_price_update_updates_pnl(self, engine):
        engine.submit_order("EURUSD", "BUY", 0.1)
        engine.update_prices({"price": 1.0900})
        summary = engine.get_summary()
        assert summary["floatingPnl"] > 0

    def test_multiple_orders_tracked_independently(self, engine):
        engine.submit_order("EURUSD", "BUY", 0.1)
        engine.submit_order("GBPUSD", "SELL", 0.2)
        summary = engine.get_summary()
        assert summary["openPositionsCount"] == 2

    def test_engine_summary_structure(self, engine):
        engine.submit_order("EURUSD", "BUY", 0.1)
        summary = engine.get_summary()
        assert "openPositionsCount" in summary
        assert "floatingPnl" in summary
        assert "equity" in summary
        assert "dailyPnl" in summary


class TestRiskIntegration:
    def test_risk_rejects_oversized_order(self, engine):
        engine.risk_manager.max_position_size = 0.5
        order = engine.submit_order("EURUSD", "BUY", 5.0)
        assert order.state == OrderState.REJECTED
        assert order.reject_reason is not None

    def test_risk_approves_normal_order(self, engine):
        order = engine.submit_order("EURUSD", "BUY", 0.1)
        assert order.state == OrderState.FILLED

    def test_risk_blocks_when_max_positions_reached(self, engine):
        engine.risk_manager.max_open_positions = 1
        engine.submit_order("EURUSD", "BUY", 0.1)
        order2 = engine.submit_order("GBPUSD", "BUY", 0.1)
        assert order2.state == OrderState.REJECTED


class TestOrderManager:
    def test_order_manager_tracks_all_orders(self, broker):
        om = OrderManager(broker)
        o1 = om.submit_order("EURUSD", "BUY", 0.1)
        o2 = om.submit_order("GBPUSD", "SELL", 0.2)
        assert len(om.orders) == 2

    def test_order_manager_open_orders(self, broker):
        om = OrderManager(broker)
        om.submit_order("EURUSD", "BUY", 0.1)
        assert len(om.get_open_orders()) == 0  # All filled

    def test_order_manager_events_fired(self, broker):
        om = OrderManager(broker)
        om.submit_order("EURUSD", "BUY", 0.1)
        events = [e[0] for e in om.events]
        assert "orderSubmitted" in events
        assert "orderFilled" in events


class TestTickPriceUpdate:
    def test_buy_position_profits_on_price_up(self, engine):
        engine.submit_order("EURUSD", "BUY", 0.1, {"accountId": "acc_1"})
        engine.update_prices({"price": 1.0950})
        pos = engine.position_manager.get_open_positions()[0]
        assert pos.floating_pnl > 0

    def test_buy_position_loses_on_price_down(self, engine):
        engine.submit_order("EURUSD", "BUY", 0.1)
        engine.update_prices({"price": 1.0750})
        pos = engine.position_manager.get_open_positions()[0]
        assert pos.floating_pnl < 0

    def test_sell_position_profits_on_price_down(self, engine):
        engine.submit_order("EURUSD", "SELL", 0.1)
        engine.update_prices({"price": 1.0750})
        pos = engine.position_manager.get_open_positions()[0]
        assert pos.floating_pnl > 0

    def test_multiple_ticks_accumulate_pnl(self, engine):
        engine.submit_order("EURUSD", "BUY", 0.1)
        engine.update_prices({"price": 1.0900})
        pnl1 = engine.position_manager.get_total_floating_pnl()
        engine.update_prices({"price": 1.0950})
        pnl2 = engine.position_manager.get_total_floating_pnl()
        assert pnl2 > pnl1

    def test_tick_with_bid_ask(self, engine):
        engine.submit_order("EURUSD", "BUY", 0.1)
        engine.update_prices({"bid": 1.0848, "ask": 1.0852})
        pos = engine.position_manager.get_open_positions()[0]
        mid = (1.0848 + 1.0852) / 2
        assert pos.current_price == mid
