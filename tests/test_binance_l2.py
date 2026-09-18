"""
Unit tests for Layer 1 Binance Level 2 Order Book Provider
Validates payload parsing, book sorting invariants, microstructure metrics,
and Order Book Imbalance (OBI) calculations.
"""
from datetime import datetime, timezone
import pytest

from layer1_data.schema import DataGranularity, OrderBookLevel, OrderBookSnapshot
from layer1_data.providers.binance_l2 import BinanceLevel2Provider, normalize_symbol


def test_normalize_symbol():
    assert normalize_symbol("BTC/USDT") == "BTCUSDT"
    assert normalize_symbol("eth-usdt") == "ETHUSDT"
    assert normalize_symbol("SOL_USDT") == "SOLUSDT"
    assert normalize_symbol("btc") == "BTCUSDT"
    assert normalize_symbol("eth") == "ETHUSDT"


def test_parse_depth_payload():
    raw_payload = {
        "lastUpdateId": 987654321,
        "E": 1700000000000,
        "bids": [
            ["90000.00", "1.5000"],
            ["89990.00", "2.0000"],
            ["89980.00", "5.0000"],
            ["89970.00", "0.0000"],  # Zero size should be filtered
        ],
        "asks": [
            ["90010.00", "1.0000"],
            ["90020.00", "3.0000"],
            ["90030.00", "4.0000"],
        ]
    }

    snapshot = BinanceLevel2Provider.parse_depth_payload(raw_payload, "BTCUSDT")

    assert snapshot.instrument == "BTCUSDT"
    assert snapshot.granularity == DataGranularity.L2_AGGREGATED_DEPTH
    assert snapshot.source == "binance_l2"
    assert len(snapshot.bids) == 3  # Zero size filtered out
    assert len(snapshot.asks) == 3

    # Sorting invariant: Bids descending, Asks ascending
    assert snapshot.best_bid().price == 90000.00
    assert snapshot.bids[1].price == 89990.00
    assert snapshot.best_ask().price == 90010.00
    assert snapshot.asks[1].price == 90020.00

    # Uncrossed book invariant: Best bid < Best ask
    assert snapshot.best_bid().price < snapshot.best_ask().price


def test_compute_microstructure_metrics():
    # Construct a synthetic snapshot with deliberate imbalance
    # Bids: 10.0 total volume, Asks: 2.0 total volume
    snapshot = OrderBookSnapshot(
        instrument="BTCUSDT",
        timestamp=datetime.now(timezone.utc),
        granularity=DataGranularity.L2_AGGREGATED_DEPTH,
        bids=[
            OrderBookLevel(price=90000.0, size=4.0),
            OrderBookLevel(price=89990.0, size=6.0),
        ],
        asks=[
            OrderBookLevel(price=90010.0, size=1.0),
            OrderBookLevel(price=90020.0, size=1.0),
        ],
        source="test",
    )

    metrics = BinanceLevel2Provider.compute_microstructure_metrics(snapshot)

    assert metrics["best_bid"] == 90000.0
    assert metrics["best_ask"] == 90010.0
    assert metrics["spread"] == 10.0
    assert metrics["mid_price"] == 90005.0

    # Total depth: Bids = 10.0, Asks = 2.0
    assert metrics["total_bid_depth"] == 10.0
    assert metrics["total_ask_depth"] == 2.0

    # OBI: (10.0 - 2.0) / (10.0 + 2.0) = 8.0 / 12.0 = 0.6667
    expected_obi = round((10.0 - 2.0) / 12.0, 4)
    assert metrics["order_book_imbalance"] == expected_obi
    assert -1.0 <= metrics["order_book_imbalance"] <= 1.0

    # Microprice: (4.0 * 90010 + 1.0 * 90000) / (4.0 + 1.0) = (360040 + 90000) / 5 = 450040 / 5 = 90008.0
    # Because bid size is larger, microprice leans towards the ask price
    assert metrics["microprice"] == 90008.0
    assert metrics["microprice"] > metrics["mid_price"]

    # Cumulative depth checks
    assert len(metrics["bids"]) == 2
    assert metrics["bids"][0]["cum_size"] == 4.0
    assert metrics["bids"][1]["cum_size"] == 10.0
    assert metrics["asks"][0]["cum_size"] == 1.0
    assert metrics["asks"][1]["cum_size"] == 2.0


def test_synthetic_depth_fallback():
    provider = BinanceLevel2Provider()
    snap = provider.get_depth("BTCUSDT", limit=15)

    assert snap is not None
    assert snap.instrument == "BTCUSDT"
    assert len(snap.bids) == 15
    assert len(snap.asks) == 15
    assert snap.best_bid().price < snap.best_ask().price

    metrics = provider.compute_microstructure_metrics(snap)
    assert "order_book_imbalance" in metrics
    assert "microprice" in metrics
    assert len(metrics["bids"]) == 15


def test_api_l2_snapshot_endpoint():
    from fastapi.testclient import TestClient
    from api.main import app

    client = TestClient(app)
    response = client.get("/api/v1/market/l2/snapshot?symbol=BTCUSDT&limit=10")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    data = body["data"]
    assert data["instrument"] == "BTCUSDT"
    assert "best_bid" in data
    assert "best_ask" in data
    assert "order_book_imbalance" in data
    assert len(data["bids"]) <= 10
    assert len(data["asks"]) <= 10

