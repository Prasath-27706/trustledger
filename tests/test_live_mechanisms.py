"""Phase 8c — live mechanism monitor tests.

Scripted bars/ticks (no bridge) verify:
  * closed-bar detection (a bar that is no longer the newest is evaluated),
  * warm-up evaluates recent history under a nominal feed without emitting,
  * a newly closed bar produces exactly one `mechanism_update`,
  * the update carries the full R-EECR / P-CRC / Guardian snapshot shape,
  * the rolling recent window is capped,
  * the armed gate is fed the REAL (measured) feed health on every advance,
  * a stale/missing tick hard-refuses via the Guardian while staying live,
  * unregister tears a channel down.
"""
from __future__ import annotations

import pytest

from api.live_mechanisms import LiveMechanismMonitor, LiveBar

JSON_BAR_KEYS = ("timestamp", "open", "high", "low", "close", "volume")


def make_bars(n: int, base_ts: str = "2026-08-10 00:00:00", start: float = 1.1000,
              step: float = 0.0002):
    from datetime import datetime, timedelta
    base = datetime.fromisoformat(base_ts.replace(" ", "T"))
    out = []
    for i in range(n):
        ts = (base + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
        c = round(start + i * step, 5)
        out.append({
            "timestamp": ts, "open": round(c - step, 5), "high": round(c + step, 5),
            "low": round(c - step, 5), "close": c, "volume": 1000 + i,
        })
    return out


class FakeGate:
    def __init__(self):
        self.snapshots = []

    def submit_snapshot(self, snapshot):
        self.snapshots.append(dict(snapshot))


class FakeBridge:
    """Scripted bars + tick. `advance()` closes the current bar and starts one."""
    def __init__(self, n_bars: int = 45):
        self.bars = make_bars(n_bars)
        self.tick = {"success": True, "bid": 1.1000, "ask": 1.1001,
                     "last": 1.10005, "latency_ms": 18.0, "rtt_ms": 18.0}
        self.fetch_count = 0

    def fetch_bars(self, symbol, timeframe, count):
        self.fetch_count += 1
        return list(self.bars)

    def fetch_tick(self, symbol):
        return dict(self.tick)

    def advance(self):
        # Close the existing newest bar and append a fresh (forming) one.
        now = self.bars[-1]["timestamp"]
        from datetime import datetime, timedelta
        dt = datetime.fromisoformat(now.replace(" ", "T"))
        prev_close = self.bars[-1]["close"]
        ts = (dt + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
        self.bars.append({
            "timestamp": ts, "open": prev_close, "high": round(prev_close + 0.0001, 5),
            "low": round(prev_close - 0.0001, 5), "close": round(prev_close + 0.0002, 5),
            "volume": 900,
        })


def make_monitor(bridge, gate=None, warmup_bars=60):
    return LiveMechanismMonitor(
        fetch_bars=bridge.fetch_bars,
        fetch_tick=bridge.fetch_tick,
        gate=gate,
        history_count=200,
        warmup_bars=warmup_bars,
    )


def test_LiveBar_from_dict():
    b = LiveBar.from_dict({"timestamp": "2026-08-10 00:00:00", "open": "1.1",
                           "high": "1.11", "low": "1.09", "close": 1.105, "volume": 5})
    assert b.close == 1.105 and b.timestamp == "2026-08-10 00:00:00"


def test_register_warms_without_emitting():
    bridge = FakeBridge(n_bars=45)
    mon = make_monitor(bridge)
    latest = mon.register("EURUSD", "1m")
    assert latest is not None
    assert latest["regime"].lower() in ("trending", "ranging", "high_volatility")
    # No emission yet; warm-up populates recent.
    assert len(mon.active_channels()) == 1
    assert mon.active_channels()[0]["warmup_bars"] == 45 - 1  # newest bar skipped


def test_closed_bar_detection_emits_exactly_one_update():
    bridge = FakeBridge(n_bars=45)
    mon = make_monitor(bridge)
    mon.register("EURUSD", "1m")

    # Same bars again -> nothing new closed.
    assert mon.poll() == []

    # Advance -> the previously-newest bar closes; exactly one update.
    bridge.advance()
    updates = mon.poll()
    assert len(updates) == 1
    upd = updates[0]
    assert upd["event"] == "mechanism_update"
    assert upd["mode"] == "live"
    assert upd["symbol"] == "EURUSD"
    assert upd["bar_timestamp"] == bridge.bars[-2]["timestamp"]

    # No duplicate emission for the same bar.
    assert mon.poll() == []


def test_update_carries_full_chain_snapshot():
    bridge = FakeBridge(n_bars=45)
    mon = make_monitor(bridge)
    mon.register("EURUSD", "1m")
    bridge.advance()
    upd = mon.poll()[0]
    s = upd["chain"]
    for key in ("regime", "epistemic_u", "conflict_k", "entropy", "discount_lambda",
                "refusal_mass", "prediction", "quantile_q", "ess", "m_t",
                "s_feed", "s_drift", "s_regime", "gate_approved", "refusal_reason",
                "provenance_nodes", "provenance_retained", "coverage"):
        assert key in s, f"missing chain key {key}"
    assert isinstance(s["gate_approved"], bool)
    assert upd["recent"], "drift history should be populated"


def test_latest_endpoint_shape():
    bridge = FakeBridge(n_bars=45)
    mon = make_monitor(bridge)
    mon.register("EURUSD", "1m")
    bridge.advance()
    mon.poll()
    lat = mon.latest("EURUSD", "1m")
    assert len(lat) == 1
    assert lat[0]["event"] == "mechanism_update"
    assert lat[0]["bar_timestamp"] == bridge.bars[-2]["timestamp"]
    # Unknown symbol -> empty.
    assert mon.latest("GBPUSD", "1m") == []


def test_recent_window_capped():
    bridge = FakeBridge(n_bars=45)
    mon = make_monitor(bridge, warmup_bars=60)
    mon.register("EURUSD", "1m")
    for _ in range(5):
        bridge.advance()
        mon.poll()
    upd = mon.latest("EURUSD", "1m")[0]
    # warm-up (44) + advances; emit slice caps at recent-window bounds.
    assert len(upd["recent"]) == min(len(upd["recent"]), 40)
    assert len(upd["recent"]) > 10


def test_gate_fed_real_feed_health_on_advance():
    bridge = FakeBridge(n_bars=45)
    bridge.tick = {"success": True, "bid": 1.1000, "ask": 1.1030,
                   "last": 1.1015, "latency_ms": 250.0, "rtt_ms": 250.0}
    gate = FakeGate()
    mon = make_monitor(bridge, gate=gate)
    mon.register("EURUSD", "1m")
    bridge.advance()
    mon.poll()
    # One snapshot primes the gate after warm-up, one follows the closed bar.
    assert len(gate.snapshots) == 2
    snap = gate.snapshots[-1]
    assert snap["symbol"] == "EURUSD"
    assert snap["bid_ask_spread"] == pytest.approx(0.0030)
    assert snap["latency_ms"] == pytest.approx(250.0)
    assert snap["is_stale"] is False
    assert "regime" in snap and "m_t" in snap and "approved" in snap


def test_stale_tick_refuses_and_stays_live():
    bridge = FakeBridge(n_bars=45)
    gate = FakeGate()
    mon = make_monitor(bridge, gate=gate)
    mon.register("EURUSD", "1m")
    # Bridge goes stale; next closed bar must hard-refuse on real feed.
    bridge.tick = {"success": False, "bid": 0.0, "ask": 0.0, "last": 0.0,
                   "latency_ms": 0.0, "rtt_ms": 0.0}
    bridge.advance()
    upd = mon.poll()
    assert len(upd) == 1
    assert upd[0]["chain"]["gate_approved"] is False
    assert upd[0]["chain"]["refusal_reason"] in ("STALE_MARKET_FEED", "META_COGNITIVE_SCORE_TOO_LOW")
    assert gate.snapshots[-1]["is_stale"] is True
    # Channel still tracks after the refusal.
    bridge.tick = {"success": True, "bid": 1.1, "ask": 1.1, "last": 1.1,
                   "latency_ms": 15.0, "rtt_ms": 15.0}
    bridge.advance()
    assert len(mon.poll()) == 1


def test_high_latency_tick_is_stale():
    bridge = FakeBridge(n_bars=45)
    gate = FakeGate()
    mon = make_monitor(bridge, gate=gate)
    mon.register("EURUSD", "1m")
    bridge.tick = {"success": True, "bid": 1.1, "ask": 1.1, "last": 1.1,
                   "latency_ms": 5000.0, "rtt_ms": 5000.0}
    bridge.advance()
    upd = mon.poll()[0]
    assert upd["chain"]["gate_approved"] is False
    assert upd["chain"]["refusal_reason"] == "STALE_MARKET_FEED"


def test_unregister():
    bridge = FakeBridge(n_bars=45)
    mon = make_monitor(bridge)
    mon.register("EURUSD", "1m")
    assert len(mon.active_channels()) == 1
    assert mon.unregister("EURUSD", "1m") is True
    assert mon.active_channels() == []
    assert mon.unregister("EURUSD", "1m") is False
    assert mon.latest("EURUSD", "1m") == []


def test_evaluate_accepts_real_feed_health():
    """MechanismChain evaluate() takes an injected real feed health."""
    from engine.mechanism_pipeline import MechanismChain
    chain = MechanismChain(symbol="EURUSD", timeframe="1m", strategy_id="live_EURUSD")
    bars = make_bars(45)
    for b in bars[:-2]:
        chain.evaluate(LiveBar.from_dict(b))
    feed = {"latency_ms": 250.0, "bid_ask_spread": 0.0030,
            "normal_spread_baseline": 0.0030, "is_stale": False}
    snap = chain.evaluate(LiveBar.from_dict(bars[-2]), spread=0.0030, feed_health=feed)
    assert snap["s_feed"] < 1.0
    # And a stale real feed refuses through the Guardian.
    feed2 = {"latency_ms": 5000.0, "bid_ask_spread": 0.0001,
             "normal_spread_baseline": 0.0001, "is_stale": True}
    snap2 = chain.evaluate(LiveBar.from_dict(bars[-1]), spread=0.0001, feed_health=feed2)
    assert snap2["gate_approved"] is False
    assert snap2["refusal_reason"] == "STALE_MARKET_FEED"