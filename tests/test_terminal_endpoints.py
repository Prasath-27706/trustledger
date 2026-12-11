"""
Integration tests for API — Trading Terminal endpoints.

Order endpoints run through the armed gate: a mechanism snapshot is required
(fail-closed NO_MECHANISM_SNAPSHOT) — there is no fabricated "healthy"
snapshot fallback anymore.
"""
import pytest
from datetime import datetime, timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
from api.main import app
from api.gate_guard import GATE

client = TestClient(app)

NOMINAL_SNAPSHOT = {
    "strategy_id": "test",
    "regime": "trending",
    "regime_entropy": 0.2,
    "epistemic_uncertainty": 0.1,
    "conformal_radius": 0.01,
    "m_t": 0.8,
    "approved": True,
    "latency_ms": 20.0,
    "bid_ask_spread": 0.0001,
    "normal_spread_baseline": 0.0001,
    "is_stale": False,
}


def _push_nominal_snapshot():
    res = client.post("/api/v1/gate/snapshot", json=NOMINAL_SNAPSHOT)
    assert res.status_code == 200


def _clear_snapshot():
    GATE._latest_snapshot = None


ORDER_PAYLOAD = {
    "account_id": "acc_1",
    "symbol": "EUR_USD",
    "side": "BUY",
    "volume": 0.1,
    "stop_loss": 1.0800,
    "take_profit": 1.0950,
}


def test_api_submit_order():
    """Verifies POST /api/v1/order creates positions once a snapshot is pushed."""
    _push_nominal_snapshot()
    response = client.post("/api/v1/order", json=ORDER_PAYLOAD)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "ticket" in data


def test_api_close_order():
    """Verifies POST /api/v1/close removes active positions from state."""
    _push_nominal_snapshot()
    sub_payload = {
        "account_id": "acc_1",
        "symbol": "EUR_USD",
        "side": "SELL",
        "volume": 0.2
    }
    sub_res = client.post("/api/v1/order", json=sub_payload)
    ticket = sub_res.json()["ticket"]

    close_payload = {
        "account_id": "acc_1",
        "ticket": ticket
    }
    response = client.post("/api/v1/close", json=close_payload)
    assert response.status_code == 200
    assert response.json()["status"] == "success"


def test_api_run_backtest():
    """Verifies POST /api/v1/run-backtest output shape without heavy simulations."""
    payload = {
        "strategy_name": "MACrossoverStrategy",
        "instrument": "EUR_USD",
        "start_balance": 10000.0
    }
    now = datetime.now(timezone.utc)
    stats = {
        "initial_balance": 10000.0,
        "final_balance": 10010.0,
        "net_profit": 10.0,
        "total_trades": 1,
        "win_rate": 1.0,
        "sharpe_ratio": 0.0,
        "max_drawdown": 0.0,
        "trades": [{
            "instrument": "EUR_USD",
            "entry_time": now,
            "exit_time": now,
            "direction": "BUY",
            "entry_price": 1.1,
            "exit_price": 1.11,
            "size": 0.1,
            "pnl": 10.0,
        }],
    }

    class FakeBar:
        timestamp = now
        close = 1.1

    with (
        patch("research_suite.backtest_engine.fetch_historical_bars", return_value=[FakeBar()]),
        patch("research_suite.backtester.BacktestEngine.run", return_value=stats),
        patch("research_suite.monte_carlo.MonteCarloSimulator.simulate", return_value={"mocked": True}),
        patch("research_suite.stress_tester.StressTester.run_stress_test", return_value={"mocked": True}),
    ):
        response = client.post("/api/v1/run-backtest", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "metrics" in data
    assert "trades" in data
    assert "monte_carlo" in data
    assert "stress_test" in data
    assert data["metrics"]["total_trades"] > 0
    assert data["monte_carlo"] == {"mocked": True}
    assert data["stress_test"] == {"mocked": True}


# ---------------------------------------------------------------------------
# Fail-closed: no fabricated "healthy" snapshot anywhere
# ---------------------------------------------------------------------------
def test_api_order_fails_closed_without_snapshot():
    _clear_snapshot()
    response = client.post("/api/v1/order", json=ORDER_PAYLOAD)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "refused"
    assert data["reason"] == "NO_MECHANISM_SNAPSHOT"
    _push_nominal_snapshot()  # leave global gate state usable for later tests


def test_gate_order_fails_closed_without_snapshot():
    _clear_snapshot()
    response = client.post("/api/v1/gate/order", json={
        "account_id": "acc_1",
        "symbol": "EUR_USD",
        "side": "BUY",
        "volume": 0.1,
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "refused"
    assert data["reason"] == "NO_MECHANISM_SNAPSHOT"
    _push_nominal_snapshot()


def test_gate_order_forwards_vol_expansion_detected():
    # GateSnapshotReq must accept the field and the armed gate must enforce it.
    response = client.post("/api/v1/gate/order", json={
        "account_id": "acc_1",
        "symbol": "EUR_USD",
        "side": "BUY",
        "volume": 0.1,
        "snapshot": dict(NOMINAL_SNAPSHOT, vol_expansion_detected=False),
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "refused"
    assert data["reason"] == "LOW_VOLATILITY_EXPANSION"
    _push_nominal_snapshot()
