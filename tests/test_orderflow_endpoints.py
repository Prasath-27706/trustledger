"""
Unit tests for API — Order Flow & Market Depth WebSocket streaming
"""
import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)


def test_websocket_orderflow_stream():
    """Asserts websocket feeds system status and correctly formatted updates."""
    with client.websocket_connect("/ws/live") as websocket:
        # First message is system status
        sys_status = websocket.receive_json()
        assert sys_status["event"] == "system_status"
        assert sys_status["status"] == "active"
        
        # Second and third messages should be active updates
        for _ in range(3):
            msg = websocket.receive_json()
            assert "event" in msg
            if msg["event"] == "l2_update":
                assert "bids" in msg
                assert "asks" in msg
                assert len(msg["bids"]) > 0
                assert len(msg["asks"]) > 0
            elif msg["event"] == "tick_update":
                assert "price" in msg
                assert "size" in msg
                assert "side" in msg
                assert msg["side"] in ["BUY", "SELL"]
