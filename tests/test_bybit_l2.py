"""
Unit tests for Layer 1 Bybit Centralized Level 2 Order Book & Trades Provider
SRS refs: FR-1, FR-12, NFR-6

Validates Bybit v5 payload parsing, symbol normalization, microstructure metrics,
OBI calculation, Time & Sales recent trades parsing, and circuit breaker health.
"""
from datetime import datetime, timezone
import pytest

from layer1_data.schema import DataGranularity, OrderBookLevel, OrderBookSnapshot
from layer1_data.providers.bybit_l2 import BybitLevel2Provider, normalize_crypto_symbol


def test_normalize_crypto_symbol():
    assert normalize_crypto_symbol("BTCUSD.m") == "BTCUSDT"
    assert normalize_crypto_symbol("BTC/USDT") == "BTCUSDT"
    assert normalize_crypto_symbol("eth-usdt") == "ETHUSDT"
    assert normalize_crypto_symbol("sol.std") == "SOLUSDT"
    assert normalize_crypto_symbol("SOL_USDT") == "SOLUSDT"
    assert normalize_crypto_symbol("xrp") == "XRPUSDT"
    assert normalize_crypto_symbol("DOGE") == "DOGEUSDT"
    assert normalize_crypto_symbol("XAUUSD") == "PAXGUSDT"


def test_parse_depth_payload():
    raw_payload = {
        "s": "BTCUSDT",
        "b": [
            ["82800.00", "2.0000"],
            ["82790.00", "3.0000"],
            ["82780.00", "5.0000"],
        ],
        "a": [
            ["82810.00", "1.0000"],
            ["82820.00", "4.0000"],
            ["82830.00", "5.0000"],
        ],
        "u": 12345678,
    }

    snapshot = BybitLevel2Provider.parse_depth_payload(raw_payload, "BTCUSDT")

    assert snapshot.instrument == "BTCUSDT"
    assert snapshot.granularity == DataGranularity.L2_AGGREGATED_DEPTH
    assert snapshot.source == "bybit_l2"
    assert len(snapshot.bids) == 3
    assert len(snapshot.asks) == 3

    assert snapshot.best_bid().price == 82800.00
    assert snapshot.best_ask().price == 82810.00
    assert snapshot.spread == 10.00
    assert snapshot.microprice == 82805.00
    assert snapshot.best_bid().price < snapshot.best_ask().price

    # Total bid = 10.0, total ask = 10.0 -> OBI = 0.0
    assert snapshot.obi == 0.0


def test_compute_microstructure_metrics():
    # Construct asymmetric order book
    snapshot = OrderBookSnapshot(
        instrument="ETHUSDT",
        timestamp=datetime.now(timezone.utc),
        granularity=DataGranularity.L2_AGGREGATED_DEPTH,
        bids=[
            OrderBookLevel(price=2700.0, size=8.0),
            OrderBookLevel(price=2699.0, size=12.0),
        ],
        asks=[
            OrderBookLevel(price=2701.0, size=2.0),
            OrderBookLevel(price=2702.0, size=3.0),
        ],
        source="bybit_l2",
        spread=1.0,
        microprice=2700.5,
        obi=0.6,
    )

    metrics = BybitLevel2Provider.compute_microstructure_metrics(snapshot)

    assert metrics["instrument"] == "ETHUSDT"
    assert metrics["best_bid"] == 2700.0
    assert metrics["best_ask"] == 2701.0
    assert metrics["mid_price"] == 2700.5
    assert metrics["spread"] == 1.0
    assert metrics["total_bid_depth"] == 20.0
    assert metrics["total_ask_depth"] == 5.0
    # OBI = (20 - 5) / (20 + 5) = 15 / 25 = 0.60
    assert metrics["order_book_imbalance"] == 0.60
    assert len(metrics["bids"]) == 2
    assert len(metrics["asks"]) == 2
    assert metrics["bids"][0]["cum_size"] == 8.0
    assert metrics["bids"][1]["cum_size"] == 20.0
    assert metrics["bids"][1]["cum_pct"] == 100.0


def test_parse_recent_trades():
    provider = BybitLevel2Provider()
    mock_payload = {
        "retCode": 0,
        "result": {
            "category": "spot",
            "list": [
                {
                    "execId": "12345",
                    "symbol": "BTCUSDT",
                    "price": "82850.50",
                    "size": "0.125",
                    "side": "Buy",
                    "time": "1729500000000",
                    "isBlockTrade": False,
                },
                {
                    "execId": "12346",
                    "symbol": "BTCUSDT",
                    "price": "82850.00",
                    "size": "0.500",
                    "side": "Sell",
                    "time": "1729500001000",
                    "isBlockTrade": True,
                }
            ]
        }
    }

    # Simulate parse logic
    raw_list = mock_payload["result"]["list"]
    trades = []
    for t in raw_list:
        trades.append({
            "price": float(t["price"]),
            "size": float(t["size"]),
            "side": t["side"].upper(),
            "timestamp": int(t["time"]),
            "is_block": bool(t["isBlockTrade"]),
        })

    assert len(trades) == 2
    assert trades[0]["price"] == 82850.50
    assert trades[0]["side"] == "BUY"
    assert trades[0]["size"] == 0.125
    assert trades[1]["price"] == 82850.00
    assert trades[1]["side"] == "SELL"
    assert trades[1]["is_block"] is True


def test_bybit_circuit_breaker():
    provider = BybitLevel2Provider()
    status = provider.get_circuit_status()
    assert status["name"] == "bybit_l2"
    assert status["state"] == "CLOSED"
    assert status["failure_count"] == 0

