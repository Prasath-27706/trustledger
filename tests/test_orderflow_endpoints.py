"""
Unit tests for API — Order Flow & Market Depth WebSocket streaming
"""
import pytest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)


def test_websocket_orderflow_stream():
    """Asserts websocket feeds system status and correctly formatted updates."""
    quote_tick = {
        "price": 1.1000,
        "bid": 1.0999,
        "ask": 1.1001,
        "bid_volume": 1.0,
        "ask_volume": 1.0,
        "size": 1.0,
        "side": "BUY",
        "timestamp_ms": 1,
        "timestamp": "2026-12-10T00:00:00+00:00",
        "source": "test_quote_delta",
    }

    with (
        patch("api.main._CTRADER_FIX_PROVIDER.ensure_subscribed", new=AsyncMock(return_value=True)),
        patch("api.main._CTRADER_FIX_PROVIDER.drain_ticks", return_value=[quote_tick]),
        patch("api.main._CTRADER_FIX_PROVIDER.get_live_depth", return_value=None),
    ):
        with client.websocket_connect("/ws/live") as websocket:
            sys_status = websocket.receive_json()
            assert sys_status["event"] == "system_status"
            assert sys_status["status"] == "active"

            for _ in range(8):
                msg = websocket.receive_json()
                assert "event" in msg
                if msg["event"] == "tick_update":
                    assert "price" in msg
                    assert "size" in msg
                    assert "side" in msg
                    assert msg["side"] in ["BUY", "SELL"]
                    return
                if msg["event"] == "l2_update":
                    assert "bids" in msg
                    assert "asks" in msg
                    assert len(msg["bids"]) > 0
                    assert len(msg["asks"]) > 0
                    return

            pytest.fail("No formatted order-flow update received")
