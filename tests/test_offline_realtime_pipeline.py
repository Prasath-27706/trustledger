"""
Unit tests for the REAL closed-loop execution pipeline (RealtimeExecutionPipeline).
Uses a fake in-process bridge so the loop is fully exercised without a live Wine/MT5 terminal,
while still driving real historical bars through EDL -> P-CRC -> Guardian -> ExecutionGate.
"""
import os
from pathlib import Path

import pytest

from layer0_execution.realtime_pipeline import RealtimeExecutionPipeline

DATA_CSV = str(
    Path(
        os.environ.get(
            "TRUSTLEDGER_EURUSD_CSV",
            str(Path(__file__).resolve().parent.parent / "data" / "EURUSD_1h.csv"),
        )
    )
)


def _load_bars():
    if not os.path.exists(DATA_CSV):
        pytest.skip("EURUSD_1h.csv not available for offline real-data test")
    from layer3_regime.real_data_pipeline import RealDataFeatureExtractor
    return RealDataFeatureExtractor().load_csv_bars(DATA_CSV, max_bars=300)


class FakeBroker:
    """Replaces the MT5 gateway + bridge: real bars in, fake live order dispatch out."""
    def __init__(self, bars):
        self.bars = bars
        self.submitted = []

    def submit_order(self, account_id, instrument, side, size, stop_loss=None, take_profit=None):
        self.submitted.append({"side": side, "size": size, "instrument": instrument})
        return 200001 + len(self.submitted)

    def fetch_tick(self):
        return {"bid": self.bars[-1]["close"], "ask": self.bars[-1]["close"] + 0.0001, "latency_ms": 5.0}


def test_realtime_pipeline_runs_offline():
    bars = _load_bars()
    fake = FakeBroker(bars)

    class Pipe(RealtimeExecutionPipeline):
        def fetch_bars(self, count=200):
            return fake.bars

        def fetch_tick(self):
            return fake.fetch_tick()

    pipe = Pipe(symbol="EURUSD.m", account_id="acc_mt5", volume=0.01)
    pipe.gateway = fake

    results = pipe.run(n_steps=10, settle_each=True)

    assert len(results) == 10
    for r in results:
        assert r.prediction > 0
        assert r.interval is not None
        assert r.outcome is not None
        assert r.covered in (True, False)
        assert r.covered == (r.interval.lower_bound <= r.outcome <= r.interval.upper_bound)

    s = pipe.summary()
    assert s["steps"] == 10
    assert s["settled"] == 10
    assert 0.0 <= s["coverage"] <= 1.0
    assert s["symbol"] == "EURUSD.m"


def test_realtime_pipeline_guardian_refuses_stale_feed():
    bars = _load_bars()
    fake = FakeBroker(bars)

    class StalePipe(RealtimeExecutionPipeline):
        def fetch_bars(self, count=200):
            return fake.bars

        def fetch_tick(self):
            # Inject a stale tick (huge latency) -> Guardian must refuse dispatch.
            return {"bid": 1.0, "ask": 1.0001, "latency_ms": 15000.0}

    pipeline = StalePipe(symbol="EURUSD.m", timeframe="1h", account_id="acc1", volume=0.01)
    pipeline.gateway = fake
    decisions = pipeline.run(n_steps=5, settle_each=False)

    refused = [d for d in decisions if not d.approved]
    assert len(refused) >= 1
    for d in refused:
        # Stale feed is the dominant cause at 15s latency; conformal-radius
        # expansion can also block early in the run — both are valid refusals.
        assert d.refusal_reason in ("STALE_MARKET_FEED", "CONFORMAL_RADIUS_EXCEEDED")
        assert d.ticket is None
    # Approved decisions must have attempted a real order (ticket returns through gate).
    for d in decisions:
        if d.approved:
            assert d.ticket is not None