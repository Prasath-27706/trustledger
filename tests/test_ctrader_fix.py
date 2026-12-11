"""
Unit tests for cTrader FIX 4.4 Protocol Engine & Bridge Provider (TL-REP-2026-OF01).
Tests FIX framing, checksums, credential discovery, L2 depth, and Refusal Gate execution.
"""

import pytest
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from layer1_data.providers.ctrader_fix_provider import (
    FixMessage,
    CTraderFixBridgeProvider,
    load_env_credentials,
    normalize_fix_symbol,
    SOH,
)
from layer0_execution.execution_gate import (
    ExecutionGate,
    ExecutionRefusalPacketException,
)
from api.main import app

client = TestClient(app)


def test_fix_message_framing_and_checksum():
    """Verify that FixMessage encodes SOH-delimited fields with valid modulo 256 checksums."""
    msg = (
        FixMessage("A")
        .set(98, 0)
        .set(108, 30)
        .set(141, "Y")
        .set(553, "5941378")
        .set(554, "TestPassword123")
    )
    raw_bytes = msg.encode(
        sender_comp_id="demo.ctrader.5941378",
        target_comp_id="cServer",
        sender_sub_id="QUOTE",
        target_sub_id="QUOTE",
        seq_num=1,
    )
    raw_str = raw_bytes.decode("latin1")

    # FIX 4.4 Header assertions
    assert raw_str.startswith("8=FIX.4.4\x019=")
    assert "35=A\x01" in raw_str
    assert "49=demo.ctrader.5941378\x01" in raw_str
    assert "56=cServer\x01" in raw_str
    assert "50=QUOTE\x01" in raw_str
    assert "57=QUOTE\x01" in raw_str
    assert "553=5941378\x01" in raw_str
    assert "554=TestPassword123\x01" in raw_str

    # Checksum validation: Tag 10 is last, 3 digits
    assert raw_str.endswith("\x01")
    tag10_part = raw_str.split("\x01")[-2]
    assert tag10_part.startswith("10=")
    chk_str = tag10_part.split("=")[1]
    assert len(chk_str) == 3

    # Recompute checksum over message preceding Tag 10
    msg_without_10 = raw_str[: raw_str.rfind("10=")]
    expected_chk = sum(msg_without_10.encode("latin1")) % 256
    assert int(chk_str) == expected_chk


def test_fix_message_parser():
    """Verify stream parser extracts discrete FixMessage instances."""
    stream_chunk = (
        f"8=FIX.4.4{SOH}9=65{SOH}35=0{SOH}49=cServer{SOH}56=demo.ctrader.5941378{SOH}34=2{SOH}52=20261017-12:00:00.000{SOH}10=123{SOH}"
        f"8=FIX.4.4{SOH}9=75{SOH}35=W{SOH}49=cServer{SOH}56=demo.ctrader.5941378{SOH}55=EURUSD{SOH}270=1.0850{SOH}271=25.0{SOH}10=045{SOH}"
    )
    parsed = FixMessage.parse(stream_chunk)
    assert len(parsed) == 2
    assert parsed[0].msg_type == "0"
    assert parsed[0].get(49) == "cServer"

    assert parsed[1].msg_type == "W"
    assert parsed[1].get(55) == "EURUSD"
    assert parsed[1].get(270) == "1.0850"
    assert parsed[1].get(271) == "25.0"


def test_env_credentials_discovery():
    """Verify cTrader FIX credentials populated in .env are discovered."""
    creds = load_env_credentials()
    if not creds.get("CTRADER_FIX_HOST"):
        pytest.skip("cTrader FIX credentials not configured")
    assert "CTRADER_FIX_QUOTE_PORT_SSL" in creds
    assert "CTRADER_FIX_QUOTE_SENDER_COMP_ID" in creds
    assert "CTRADER_FIX_TRADE_SENDER_COMP_ID" in creds

    provider = CTraderFixBridgeProvider()
    assert provider.is_configured is True
    assert provider.account_id
    assert provider.quote_port == int(creds["CTRADER_FIX_QUOTE_PORT_SSL"])
    assert provider.trade_port == int(creds["CTRADER_FIX_TRADE_PORT_SSL"])


def test_ctrader_fix_depth_snapshot_metrics():
    """Verify cTrader FIX provider returns normalized Level 2 OrderBookSnapshot."""
    provider = CTraderFixBridgeProvider()
    snap = provider.get_depth("EURUSD", limit=15)
    assert snap is not None
    assert snap.instrument == "EURUSD"
    assert snap.source == "ctrader_fix"
    assert len(snap.bids) == 15
    assert len(snap.asks) == 15
    assert snap.bids[0].price < snap.asks[0].price
    assert snap.spread > 0.0


def test_ctrader_fix_order_dispatch_refusal_gate():
    """Verify Layer 0 Execution Refusal Gate blocks high-uncertainty or regime-violating orders."""
    provider = CTraderFixBridgeProvider()

    # Refusal Check: Epistemic Uncertainty u > 0.50
    with pytest.raises(ExecutionRefusalPacketException) as exc_info:
        provider.dispatch_ctrader_order(
            symbol="EURUSD",
            volume=0.10,
            trade_side="BUY",
            epistemic_uncertainty=0.68,
        )
    assert "HIGH_EPISTEMIC_UNCERTAINTY" in str(exc_info.value)

    # Refusal Check: Long order below Zero Gamma Flip
    with pytest.raises(ExecutionRefusalPacketException) as exc_info2:
        provider.dispatch_ctrader_order(
            symbol="EURUSD",
            volume=0.10,
            trade_side="BUY",
            spot_price=1.0820,
            zero_gamma_flip=1.0860,
            epistemic_uncertainty=0.10,
        )
    assert "ZERO_GAMMA_REGIME_VIOLATION" in str(exc_info2.value)

    # Clean Approval: u <= 0.50 and compliant regime
    approved = provider.dispatch_ctrader_order(
        symbol="EURUSD",
        volume=0.05,
        trade_side="BUY",
        spot_price=1.0890,
        zero_gamma_flip=1.0860,
        epistemic_uncertainty=0.08,
    )
    assert approved["status"] == "FILLED"
    assert approved["venue"] == "CTRADER_FIX_API"
    assert approved["symbol"] == "EURUSD"
    assert approved["volume"] == 0.05


def test_api_ctrader_fix_endpoints():
    """Verify HTTP endpoints for cTrader FIX status and L2 snapshot."""
    provider = CTraderFixBridgeProvider()
    if not provider.is_configured:
        pytest.skip("cTrader FIX credentials not configured")

    # 1. FIX Status endpoint
    r_status = client.get("/api/v1/market/ctrader/fix/status")
    assert r_status.status_code == 200
    data_status = r_status.json()
    assert data_status["status"] == "success"
    assert data_status["is_configured"] is True
    assert data_status["account_id"] == provider.account_id
    assert data_status["quote_port"] == provider.quote_port
    assert data_status["trade_port"] == provider.trade_port

    # 2. L2 Snapshot endpoint with provider=ctrader_fix
    r_snap = client.get("/api/v1/market/l2/snapshot?symbol=EURUSD&provider=ctrader_fix&limit=10")
    assert r_snap.status_code == 200
    data_snap = r_snap.json()
    assert data_snap["status"] == "success"
    assert data_snap["data"]["source"] == "ctrader_fix"
    assert len(data_snap["data"]["bids"]) == 10
    assert len(data_snap["data"]["asks"]) == 10


def test_ctrader_fix_market_data_subscription_and_snapshot():
    """Verify MarketDataRequest (35=V) encoding and Snapshot (35=W) / Incremental (35=X) parsing."""
    provider = CTraderFixBridgeProvider()

    # 1. Verify 35=V encoding preserves repeating tag 269
    v_msg = (
        FixMessage("V")
        .set(262, "MD_EURUSD_L2")
        .set(263, "1")
        .set(264, "0")
        .set(265, "1")
        .set(146, "1")
        .set(55, "1")
        .set(267, "2")
        .set(269, "0")
        .set(269, "1")
    )
    encoded = v_msg.encode(
        sender_comp_id="demo.ctrader.5941378",
        target_comp_id="cServer",
        sender_sub_id="QUOTE",
        target_sub_id="QUOTE",
        seq_num=10,
    ).decode("latin1")
    assert "269=0\x01269=1\x01" in encoded
    assert "55=1\x01" in encoded

    # 2. Simulate incoming 35=W Snapshot for EURUSD (Symbol 1)
    raw_snap = (
        f"8=FIX.4.4{SOH}9=250{SOH}35=W{SOH}49=cServer{SOH}56=demo.ctrader.5941378{SOH}34=3{SOH}"
        f"55=1{SOH}262=MD_EURUSD_L2{SOH}268=4{SOH}"
        f"269=0{SOH}270=1.11734{SOH}271=1500000{SOH}278=B1{SOH}"
        f"269=0{SOH}270=1.11730{SOH}271=3000000{SOH}278=B2{SOH}"
        f"269=1{SOH}270=1.11736{SOH}271=100000{SOH}278=A1{SOH}"
        f"269=1{SOH}270=1.11740{SOH}271=2000000{SOH}278=A2{SOH}"
        f"10=123{SOH}"
    )
    parsed_snap = FixMessage.parse(raw_snap)
    assert len(parsed_snap) == 1
    provider._handle_quote_message(parsed_snap[0])

    depth = provider.get_depth("EURUSD", limit=5)
    assert depth is not None
    assert depth.instrument == "EURUSD"
    assert depth.source == "ctrader_fix"
    assert depth.best_bid().price == 1.11734
    assert depth.best_ask().price == 1.11736
    assert depth.spread == 0.00002
    assert len(depth.bids) == 2
    assert len(depth.asks) == 2
    assert depth.bids[0].size == 15.0  # 1,500,000 / 100,000 = 15.0 lots
    assert depth.bids[1].size == 30.0

    # 3. Simulate incoming 35=X Incremental Refresh (New Ask Level at 1.11735, Delete A1)
    raw_incr = (
        f"8=FIX.4.4{SOH}9=150{SOH}35=X{SOH}49=cServer{SOH}56=demo.ctrader.5941378{SOH}34=4{SOH}"
        f"262=MD_EURUSD_L2{SOH}268=2{SOH}"
        f"279=0{SOH}269=1{SOH}278=A3{SOH}55=1{SOH}270=1.11735{SOH}271=500000{SOH}"
        f"279=2{SOH}269=1{SOH}278=A1{SOH}55=1{SOH}"
        f"10=123{SOH}"
    )
    parsed_incr = FixMessage.parse(raw_incr)
    provider._handle_quote_message(parsed_incr[0])

    depth2 = provider.get_depth("EURUSD", limit=5)
    assert depth2.best_ask().price == 1.11735  # Tightened spread
    assert depth2.spread == 0.00001





def test_fix_symbol_normalization_keeps_metals_distinct():
    """XAUUSD must stay a metal, not silently become the PAXGUSDT crypto proxy."""
    assert normalize_fix_symbol("XAU/USD") == "XAUUSD"
    assert normalize_fix_symbol("XAUUSD.m") == "XAUUSD"
    assert normalize_fix_symbol("GOLD") == "XAUUSD"
    assert normalize_fix_symbol("BTCUSDT") == "BTCUSD"


def test_crossed_ctrader_book_is_normalized():
    """A reversed venue book must expose a positive spread, not a crossed DOM."""
    provider = CTraderFixBridgeProvider()
    provider._l2_books["EURUSD"] = {
        "bids": {"B1": (1.11539, 100000.0), "B2": (1.11538, 100000.0)},
        "asks": {"A1": (1.11530, 100000.0), "A2": (1.11531, 100000.0)},
    }
    provider._recompute_snapshot("EURUSD")
    snap = provider.get_depth("EURUSD", limit=5)
    assert snap is not None
    assert snap.bids[0].price == 1.11531
    assert snap.asks[0].price == 1.11538
    assert snap.bids[0].price < snap.asks[0].price
    assert snap.spread > 0.0
