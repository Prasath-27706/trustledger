"""
BCL Milestone 2 Test Suite
Validates BCL historical bars pipeline, FastAPI Gateway routes, and WebSocket live tick streaming.
"""

from typing import Any
import pytest
import asyncio
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from api.main import app, ctx
from bcl.core.models import ConnectorConfiguration, Bar, Tick
from bcl.core.event_bus import EventChannel


@pytest.mark.asyncio
async def test_bcl_historical_bars():
    """Verify get_historical_bars returns valid Bar objects."""
    facade = ctx.bcl_facade
    await facade.start()

    config = ConnectorConfiguration(
        broker_name="MT5",
        server="DemoServer",
        login="10001",
        default_symbol="EURUSD",
        polling_interval_ms=50
    )
    assert await facade.connect_broker(config) is True

    bars = await facade.get_historical_bars(symbol_id="EURUSD", timeframe="1m", count=10)
    assert len(bars) > 0
    first_bar = bars[0]
    assert isinstance(first_bar, Bar)
    assert first_bar.symbol_id == "EURUSD"
    assert first_bar.open > 0
    assert first_bar.high >= first_bar.low


def test_api_connect_and_history_routes():
    """Verify POST /api/v1/broker/connect and GET /api/v1/history endpoints."""
    client = TestClient(app)

    # 1. Connect MT5 Broker via API Gateway
    res = client.post("/api/v1/broker/connect", json={
        "broker_name": "MT5",
        "credentials": {
            "account": "50021394",
            "password": "DemoPassword",
            "server": "MetaQuotes-Demo",
            "default_symbol": "EURUSD"
        }
    })
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert "BCL Facade" in data["message"]

    # 2. Query History endpoint
    res_hist = client.get("/api/v1/history?symbol=EURUSD&timeframe=1m&outputsize=20")
    assert res_hist.status_code == 200
    hist_data = res_hist.json()
    assert hist_data["status"] == "success"
    assert len(hist_data["bars"]) > 0
    assert "close" in hist_data["bars"][0]


@pytest.mark.asyncio
async def test_bcl_websocket_tick_stream():
    """Verify BclEventBus MARKET_DATA ticks stream to queue."""
    queue = asyncio.Queue()

    def on_bcl_event(event_type: str, data: Any):
        if event_type == "TickReceived":
            queue.put_nowait(data)

    ctx.bcl_facade.get_event_bus().subscribe(EventChannel.MARKET_DATA, on_bcl_event)

    sample_tick = Tick(
        symbol_id="EURUSD",
        timestamp=datetime.now(timezone.utc),
        bid=1.0855,
        ask=1.0856,
        last=1.0855,
        volume=15.0,
        sequence_id=99
    )
    ctx.bcl_facade.get_event_bus().publish(EventChannel.MARKET_DATA, "TickReceived", sample_tick)

    tick = await asyncio.wait_for(queue.get(), timeout=2.0)
    assert tick.symbol_id == "EURUSD"
    assert tick.bid == 1.0855
    assert tick.sequence_id == 99

    ctx.bcl_facade.get_event_bus().unsubscribe(EventChannel.MARKET_DATA, on_bcl_event)
