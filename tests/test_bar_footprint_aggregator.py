"""
Unit tests for end-to-end cTrader FIX XAUUSD scaling, 35=X delete handling,
quote-delta tick derivation, BarFootprintAggregator persistence/basis alignment,
and DepthRecorder/depth history symbol preservation.
"""

from datetime import datetime, timezone
from fastapi.testclient import TestClient

from api.main import app
from layer1_data.bar_footprint_aggregator import (
    BarFootprintAggregator,
    get_footprint_rung_step,
    to_footprint_bucket,
)
from layer1_data.depth_recorder import DepthRecorder
from layer1_data.providers.ctrader_fix_provider import (
    CTraderFixBridgeProvider,
    FixMessage,
    SOH,
)


def test_xauusd_fix_contract_unit_scaling_and_delete_without_tag269():
    """
    Spotware cTrader FIX sends XAUUSD (55=41) quantities in ounces (100 oz = 1 lot)
    and omits tag 269 (MDEntryType) on 35=X MDUpdateAction=2 (Delete) entries.
    """
    provider = CTraderFixBridgeProvider()
    received_ticks = []
    provider.register_tick_listener(lambda ev: received_ticks.append(ev))

    # 35=W Snapshot for XAUUSD (Symbol ID 41)
    raw_snap = (
        f"8=FIX.4.4{SOH}9=200{SOH}35=W{SOH}49=cServer{SOH}56=demo.ctrader.5941378{SOH}34=1{SOH}"
        f"55=41{SOH}262=MD_XAUUSD_L2{SOH}268=4{SOH}"
        f"269=0{SOH}270=3644.10{SOH}271=500{SOH}278=XB1{SOH}"
        f"269=0{SOH}270=3643.80{SOH}271=1000{SOH}278=XB2{SOH}"
        f"269=1{SOH}270=3644.50{SOH}271=300{SOH}278=XA1{SOH}"
        f"269=1{SOH}270=3644.90{SOH}271=1500{SOH}278=XA2{SOH}"
        f"10=123{SOH}"
    )
    snap_msgs = FixMessage.parse(raw_snap)
    assert len(snap_msgs) == 1
    provider._handle_quote_message(snap_msgs[0])

    snap = provider.get_live_depth("XAUUSD", limit=10)
    assert snap is not None
    assert snap.instrument == "XAUUSD"
    # 500 oz / 100 = 5.0 lots; 1000 oz / 100 = 10.0 lots; 300 oz / 100 = 3.0 lots
    assert snap.bids[0].price == 3644.10
    assert snap.bids[0].size == 5.0
    assert snap.bids[1].price == 3643.80
    assert snap.bids[1].size == 10.0
    assert snap.asks[0].price == 3644.50
    assert snap.asks[0].size == 3.0

    # 35=X Incremental Delete of XB1 WITHOUT tag 269 + Ask Sweep Up (XA1 deleted, new XA3 at 3645.10)
    raw_incr = (
        f"8=FIX.4.4{SOH}9=200{SOH}35=X{SOH}49=cServer{SOH}56=demo.ctrader.5941378{SOH}34=2{SOH}"
        f"262=MD_XAUUSD_L2{SOH}268=3{SOH}"
        f"279=2{SOH}278=XB1{SOH}55=41{SOH}"
        f"279=2{SOH}278=XA1{SOH}55=41{SOH}"
        f"279=0{SOH}269=1{SOH}278=XA3{SOH}55=41{SOH}270=3645.10{SOH}271=700{SOH}"
        f"10=123{SOH}"
    )
    incr_msgs = FixMessage.parse(raw_incr)
    provider._handle_quote_message(incr_msgs[0])

    snap2 = provider.get_live_depth("XAUUSD", limit=10)
    assert snap2 is not None
    # XB1 must be evicted even though tag 269 was omitted
    assert [lvl.price for lvl in snap2.bids] == [3643.80]
    assert [lvl.price for lvl in snap2.asks] == [3644.90, 3645.10]

    # Quote-delta should have derived an aggressive BUY print sized from consumed ask depth
    assert len(received_ticks) >= 1
    last_ev = received_ticks[-1]
    assert last_ev["symbol"] == "XAUUSD"
    assert last_ev["side"] == "BUY"
    assert last_ev["size"] >= 3.0

    # Downward bid drop should derive a SELL print
    raw_drop = (
        f"8=FIX.4.4{SOH}9=180{SOH}35=X{SOH}49=cServer{SOH}56=demo.ctrader.5941378{SOH}34=3{SOH}"
        f"262=MD_XAUUSD_L2{SOH}268=2{SOH}"
        f"279=2{SOH}278=XB2{SOH}55=41{SOH}"
        f"279=0{SOH}269=0{SOH}278=XB3{SOH}55=41{SOH}270=3643.20{SOH}271=400{SOH}"
        f"10=123{SOH}"
    )
    provider._handle_quote_message(FixMessage.parse(raw_drop)[0])
    sell_ev = received_ticks[-1]
    assert sell_ev["side"] == "SELL"
    assert sell_ev["size"] >= 4.0


def test_bar_footprint_aggregator_persistence_resample_and_gcf_basis_alignment(tmp_path):
    """
    Server-side BarFootprintAggregator accumulates UTC 1m footprints, resamples to 5m,
    survives restarts via disk JSONL, and aligns yahoo_finance GC=F history onto live spot.
    """
    agg = BarFootprintAggregator(cache_dir=tmp_path, flush_interval_s=0.0)

    t0 = int(datetime(2026, 11, 27, 13, 30, 10, tzinfo=timezone.utc).timestamp() * 1000)
    t1 = int(datetime(2026, 11, 27, 13, 31, 15, tzinfo=timezone.utc).timestamp() * 1000)

    agg.ingest_tick("XAUUSD", 3644.20, 5.0, "BUY", timestamp_ms=t0)
    agg.ingest_tick("XAUUSD", 3644.30, 2.5, "SELL", timestamp_ms=t0 + 5000)
    agg.ingest_tick("XAUUSD", 3644.80, 4.0, "BUY", timestamp_ms=t1)
    agg.flush_all()

    bars_1m = agg.get_bars("XAUUSD", timeframe="1m")
    assert len(bars_1m) == 2
    step = get_footprint_rung_step("XAUUSD", 3644.20)
    bkt = to_footprint_bucket(3644.20, step)
    assert bars_1m[0]["footprint"][bkt]["ask"] == 5.0
    assert bars_1m[0]["footprint"][bkt]["bid"] == 2.5
    assert bars_1m[0]["volume"] == 7.5
    assert bars_1m[0]["delta"] == 2.5

    # Resample to 5m combines both 1m bars inside 13:30..13:34 UTC
    bars_5m = agg.get_bars("XAUUSD", timeframe="5m")
    assert len(bars_5m) == 1
    assert bars_5m[0]["volume"] == 11.5
    assert bars_5m[0]["delta"] == 6.5

    # Reload from disk (simulating backend restart / browser refresh recovery)
    agg2 = BarFootprintAggregator(cache_dir=tmp_path)
    reloaded = agg2.get_bars("XAUUSD", timeframe="1m")
    assert len(reloaded) == 2
    assert reloaded[-1]["close"] == 3644.80
    assert reloaded[-1]["volume"] == 4.0

    # Yahoo Finance GC=F history (~$16 discount) must align smoothly to XAUUSD live spot
    hist_bars = [
        {"timestamp": "2026-11-27 13:29:00", "open": 3628.0, "high": 3629.0, "low": 3627.5, "close": 3628.5, "volume": 120},
        {"timestamp": "2026-11-27 13:30:00", "open": 3628.5, "high": 3629.5, "low": 3628.0, "close": 3628.8, "volume": 95},
    ]
    merged = agg2.merge_into_history(
        "XAUUSD",
        "1m",
        hist_bars,
        hist_source="yahoo_finance",
        live_spot_price=3644.80,
    )
    assert merged[0].get("basis_adjusted") is True
    assert abs(merged[0]["close"] - 3644.0) < 2.0
    # Forming bar 13:30 carries exact live footprint, and 13:31 live bar is appended
    assert merged[1]["footprint"][bkt]["ask"] == 5.0
    assert merged[-1]["timestamp"] == "2026-11-27 13:31:00"
    assert merged[-1]["volume"] == 4.0


def test_depth_recorder_five_decimal_fx_and_non_crypto_xau_history(tmp_path):
    """DepthRecorder preserves 5-decimal FX prices and keeps XAUUSD out of PAXGUSDT."""
    rec = DepthRecorder(cache_dir=tmp_path)
    assert rec.normalize_symbol("GOLD") == "XAUUSD"
    assert rec.normalize_symbol("XAU/USD") == "XAUUSD"
    assert rec.normalize_symbol("EURUSD.m") == "EURUSD"

    ts = int(datetime.now(timezone.utc).timestamp() * 1000)
    ok = rec.record_snapshot("EURUSD", ts, [[1.09432, 12.5], [1.09428, 8.0]], [[1.09435, 10.0]])
    assert ok is True
    hist = rec.get_history("EURUSD")
    assert len(hist) == 1
    assert hist[0]["bids"][0][0] == 1.09432

    client = TestClient(app)
    resp = client.get("/api/v1/market/depth/history?symbol=XAUUSD&limit=5")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["symbol"] == "XAUUSD"

    resp_snap = client.get("/api/v1/market/l2/snapshot?symbol=XAUUSD&limit=5")
    assert resp_snap.status_code == 200
    snap_payload = resp_snap.json()
    assert snap_payload["status"] == "success"
    assert snap_payload["symbol"] == "XAUUSD"
    assert snap_payload["data"]["source"] == "ctrader_fix"

