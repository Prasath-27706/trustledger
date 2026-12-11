"""
Tests for Layer 1 DepthRecorder (Historical Liquidity Heatmap Engine)
SRS refs: FR-1, FR-12, NFR-6, NFR-10
"""

import os
import shutil
import tempfile
import time
from pathlib import Path
import pytest

from layer1_data.depth_recorder import DepthRecorder


@pytest.fixture
def temp_depth_recorder():
    temp_dir = tempfile.mkdtemp(prefix="test_depth_")
    recorder = DepthRecorder(
        cache_dir=Path(temp_dir),
        max_in_memory=100,
        min_interval_ms=50,  # Fast 50ms interval for testing
        max_file_bytes=10 * 1024,  # 10 KB for testing rotation
    )
    yield recorder
    shutil.rmtree(temp_dir, ignore_errors=True)


def test_record_snapshot_and_throttling(temp_depth_recorder):
    rec = temp_depth_recorder
    now = int(time.time() * 1000)

    bids = [[80000.0, 1.5], [79995.0, 2.0], [79990.0, 5.0]]
    asks = [[80005.0, 1.2], [80010.0, 3.5], [80015.0, 8.0]]

    # 1. First record should succeed
    ok1 = rec.record_snapshot("BTCUSDT", now, bids, asks)
    assert ok1 is True

    # 2. Immediate record (< 50ms) should be throttled
    ok2 = rec.record_snapshot("BTCUSDT", now + 10, bids, asks)
    assert ok2 is False

    # 3. Record after min_interval (>= 50ms) should succeed
    ok3 = rec.record_snapshot("BTCUSDT", now + 60, bids, asks)
    assert ok3 is True

    history = rec.get_history("BTCUSDT")
    assert len(history) == 2
    assert history[0]["timestamp"] == now
    assert history[1]["timestamp"] == now + 60


def test_level_sanitization_and_bounds(temp_depth_recorder):
    rec = temp_depth_recorder
    now = int(time.time() * 1000)

    # 50 bids, some with invalid data
    dirty_bids = [[80000 - i * 5, 1.0 + i] for i in range(50)]
    dirty_bids.append(["invalid", "bad"])
    dirty_bids.append([-100, 5.0])  # Non-positive price
    dirty_bids.append([75000, 0])     # Zero size

    dirty_asks = [[80005 + i * 5, 2.0] for i in range(40)]

    ok = rec.record_snapshot("BTCUSDT", now, dirty_bids, dirty_asks)
    assert ok is True

    snaps = rec.get_history("BTCUSDT")
    assert len(snaps) == 1
    snap = snaps[0]
    # Invariant: capped at 25 levels
    assert len(snap["bids"]) <= 25
    assert len(snap["asks"]) <= 25
    # Verify no invalid or non-positive values
    for p, s in snap["bids"]:
        assert isinstance(p, float) and p > 0
        assert isinstance(s, float) and s > 0


def test_disk_persistence_and_bootstrap():
    temp_dir = tempfile.mkdtemp(prefix="test_bootstrap_")
    try:
        now = int(time.time() * 1000)
        # Create recorder 1, write snapshots, then discard
        rec1 = DepthRecorder(cache_dir=Path(temp_dir), max_in_memory=50, min_interval_ms=10)
        for i in range(10):
            rec1.record_snapshot("ETHUSDT", now + (i * 20), [[3000.0, 10.0]], [[3005.0, 12.0]])

        assert len(rec1.get_history("ETHUSDT")) == 10

        # Create recorder 2 with the same cache dir -> should bootstrap from disk
        rec2 = DepthRecorder(cache_dir=Path(temp_dir), max_in_memory=50, min_interval_ms=10)
        history2 = rec2.get_history("ETHUSDT")
        assert len(history2) == 10
        assert history2[0]["timestamp"] == now
        assert history2[-1]["timestamp"] == now + (9 * 20)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_history_filtering_and_limits(temp_depth_recorder):
    rec = temp_depth_recorder
    now = 1000000

    for i in range(20):
        rec.record_snapshot("SOLUSDT", now + (i * 100), [[150.0, 50.0]], [[151.0, 60.0]])

    all_snaps = rec.get_history("SOLUSDT")
    assert len(all_snaps) == 20

    # Limit
    limited = rec.get_history("SOLUSDT", limit=5)
    assert len(limited) == 5
    assert limited[-1]["timestamp"] == now + (19 * 100)

    # Since filter
    filtered = rec.get_history("SOLUSDT", since_ms=now + 1500)
    assert len(filtered) == 5
    for s in filtered:
        assert s["timestamp"] >= now + 1500


def test_stats_and_memory_reporting(temp_depth_recorder):
    rec = temp_depth_recorder
    rec.record_snapshot("BTCUSDT", 2000, [[80000, 1]], [[80005, 1]])
    rec.record_snapshot("EURUSD", 2000, [[1.0850, 100]], [[1.0852, 100]])

    stats = rec.get_stats()
    assert "BTCUSDT" in stats
    assert "EURUSD" in stats
    assert stats["BTCUSDT"]["count"] == 1
    assert stats["EURUSD"]["count"] == 1
    assert stats["BTCUSDT"]["est_ram_kb"] > 0



def test_two_tier_minute_aggregation_and_auto_resolution():
    temp_dir = tempfile.mkdtemp(prefix="test_depth_2tier_")
    try:
        rec = DepthRecorder(
            cache_dir=Path(temp_dir),
            max_in_memory=50,
            min_interval_ms=10,
            max_levels=120,
        )
        base_min = 1_700_000_040_000  # inside minute 1_700_000_040_000 (divisible by 60000? wait let's align explicitly)
        minute0 = (1_700_000_000_000 // 60000) * 60000
        minute1 = minute0 + 60000

        # Multiple snapshots within minute0 tracking max wall sizes
        rec.record_snapshot("BTCUSDT", minute0 + 1000, [[60000.0, 2.0], [59950.0, 10.0]], [[60010.0, 1.5]])
        rec.record_snapshot("BTCUSDT", minute0 + 25000, [[60000.0, 5.5], [59950.0, 4.0]], [[60010.0, 3.2]])
        # Roll into minute1 -> finalizes minute0 into Tier-2
        rec.record_snapshot("BTCUSDT", minute1 + 1000, [[60020.0, 1.2]], [[60030.0, 2.1]])

        hist_1m = rec.get_history("BTCUSDT", resolution="1m")
        assert len(hist_1m) == 2
        assert hist_1m[0]["timestamp"] == minute0
        # Peak wall sizes preserved for minute0
        bmap0 = dict(hist_1m[0]["bids"])
        assert bmap0[60000.0] == 5.5
        assert bmap0[59950.0] == 10.0

        hist_auto = rec.get_history("BTCUSDT", resolution="auto")
        assert len(hist_auto) == 3
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_binance_wide_corridor_heatmap_condensation():
    from datetime import datetime, timezone
    from layer1_data.providers.binance_l2 import BinanceLevel2Provider
    from layer1_data.schema import DataGranularity, OrderBookLevel, OrderBookSnapshot

    bids = [OrderBookLevel(price=round(60000.0 - i * 0.5, 2), size=0.25) for i in range(2500)]
    asks = [OrderBookLevel(price=round(60000.5 + i * 0.5, 2), size=0.30) for i in range(2500)]
    raw = OrderBookSnapshot(
        instrument="BTCUSDT",
        timestamp=datetime.now(timezone.utc),
        granularity=DataGranularity.L2_AGGREGATED_DEPTH,
        bids=bids,
        asks=asks,
        source="binance_l2",
    )
    condensed = BinanceLevel2Provider.aggregate_snapshot_for_heatmap(raw, fine_levels=25, bucket_levels=95)
    assert len(condensed.bids) <= 120
    assert len(condensed.asks) <= 120
    # Top 25 touch levels stay untouched
    assert condensed.bids[0].price == 60000.0
    assert condensed.asks[0].price == 60000.5
    # Deep corridor spans > $2,000 total instead of cutting off at $12.50
    span = condensed.asks[-1].price - condensed.bids[-1].price
    assert span > 2000.0
    # Total resting volume is preserved across aggregated buckets
    assert abs(sum(l.size for l in condensed.bids) - sum(l.size for l in raw.bids)) < 1.0



def test_binance_uniform_inner_grid_and_rate_limit_backoff():
    import time
    from datetime import datetime, timezone
    from layer1_data.providers.binance_l2 import BinanceLevel2Provider
    from layer1_data.schema import DataGranularity, OrderBookLevel, OrderBookSnapshot

    bids = [OrderBookLevel(price=round(60000.0 - i * 0.5, 2), size=0.25) for i in range(2500)]
    asks = [OrderBookLevel(price=round(60000.5 + i * 0.5, 2), size=0.30) for i in range(2500)]
    raw = OrderBookSnapshot(
        instrument="BTCUSDT",
        timestamp=datetime.now(timezone.utc),
        granularity=DataGranularity.L2_AGGREGATED_DEPTH,
        bids=bids,
        asks=asks,
        source="binance_l2_ws",
    )
    uniform = BinanceLevel2Provider.aggregate_snapshot_for_heatmap(raw, fine_levels=0, bucket_levels=160)
    # Near-touch inner corridor must use dense $5 spacing on BTC
    assert len(uniform.bids) > 60
    inner_diffs = [round(uniform.bids[i].price - uniform.bids[i + 1].price, 2) for i in range(min(20, len(uniform.bids) - 1))]
    assert all(d == 5.0 for d in inner_diffs), f"Expected $5 inner grid, got {inner_diffs}"
    assert abs(sum(l.size for l in uniform.bids) - sum(l.size for l in raw.bids)) < 1.0

    # 418 rate-limit backoff test
    prov = BinanceLevel2Provider()
    assert prov._is_rest_allowed() is True
    future_ms = int((time.time() + 120) * 1000)
    prov._handle_rate_limit_response(418, f"Way too much request weight used; IP banned until {future_ms}.")
    assert prov._is_rest_allowed() is False


def test_binance_3zone_corridor_clamps_extreme_otm_and_auto_preserves_1m():
    import shutil
    import tempfile
    from datetime import datetime, timezone
    from layer1_data.depth_recorder import DepthRecorder
    from layer1_data.providers.binance_l2 import BinanceLevel2Provider
    from layer1_data.schema import DataGranularity, OrderBookLevel, OrderBookSnapshot

    # Simulate BTCUSDT 5,000-level book + extreme far-OTM orders ($32,000 & $120,000)
    bids = [OrderBookLevel(price=round(59240.0 - i * 2.0, 2), size=1.0) for i in range(1800)]
    asks = [OrderBookLevel(price=round(59241.0 + i * 2.0, 2), size=1.0) for i in range(1800)]
    bids.append(OrderBookLevel(price=32000.0, size=10.0))
    asks.append(OrderBookLevel(price=120000.0, size=0.05))
    raw = OrderBookSnapshot(
        instrument="BTCUSDT",
        timestamp=datetime.now(timezone.utc),
        granularity=DataGranularity.L2_AGGREGATED_DEPTH,
        bids=bids,
        asks=asks,
        source="binance_l2_ws",
    )
    snap = BinanceLevel2Provider.aggregate_snapshot_for_heatmap(raw, fine_levels=0, bucket_levels=160)
    assert snap.asks[-1].price < 65000.0, f"Far-OTM outlier must be clamped, got {snap.asks[-1].price}"
    assert snap.bids[-1].price > 54000.0, f"Far-OTM outlier must be clamped, got {snap.bids[-1].price}"
    # Mid-corridor ($59,700..$60,500) must have crisp ~$20-$100 spacing, never $2,000 cliff
    mid_asks = [a.price for a in snap.asks if 59700 <= a.price <= 60600]
    assert len(mid_asks) >= 25, f"Expected dense mid-corridor levels, got {len(mid_asks)}"
    gaps = [round(mid_asks[i + 1] - mid_asks[i], 2) for i in range(len(mid_asks) - 1)]
    assert max(gaps) <= 25.0, f"Expected <=$20 mid steps, got max gap {max(gaps)}"

    # Ensure DepthRecorder auto mode retains older 1m bars even when raw buffer is larger than limit
    temp_dir = tempfile.mkdtemp(prefix="depth_auto_stitch_")
    try:
        rec = DepthRecorder(cache_dir=Path(temp_dir), max_in_memory=100, min_interval_ms=10)
        base_ms = 1700000040000
        # Roll across 15 minutes with 10 snapshots/minute -> 150 raw > limit=80
        for m in range(15):
            for k in range(10):
                ts = base_ms + m * 60000 + k * 500
                rec.record_snapshot("BTCUSDT", ts, [[59000.0 + m, 2.0]], [[59010.0 + m, 2.5]])
        stitched = rec.get_history("BTCUSDT", limit=80, resolution="auto")
        assert len(stitched) <= 80
        assert stitched[0]["timestamp"] == base_ms, "Older 1m bars must not be evicted by raw tail"
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
