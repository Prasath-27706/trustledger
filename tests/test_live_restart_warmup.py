"""Live-Restart Warm-Up & End-to-End Trade Outcome Persistence Tests.

Verifies without external network/MT5 bridge or PyTorch overhead:
  1. Symbol & timeframe canonicalization + collision-free ticket allocation.
  2. Strict causality: settled trade outcomes record ENTRY-bar `meta_features`,
     `epistemic_u`, and `risk_ucb` (never exit-bar telemetry), with signed PnL
     for both BUY and SELL directions.
  3. Open positions, entry-bar telemetry, and channel registrations survive a
     simulated server restart; duplicate closes are idempotent; trailing
     corrupt JSONL lines do not break recovery.
  4. Delayed warmup recovery when bridge fetch fails on boot and succeeds on poll.
  5. Full 470-trade warm-up parity across simulated restart: identical
     `OnlineBayesMeta` MAP weights/covariance, identical `WalkForwardIsotonicSizer`
     calibration (`bayes_meta_isotonic`), and active `PREDICTIVE_RISK_EXCEEDED` gating.
  6. External MT5 SL/TP close reconciliation via mocked positions + closing deals
     (`profit + commission + swap`), absent-poll fallback preferring MT5 broker
     `floatingPnl`, and bridge-unreachable safety.
  7. FastAPI endpoint roundtrip (`/mechanisms/register`, `/gate/order`,
     `/gate/close`, `/order`, `/close`, `/mechanisms/warm-state`) isolated from
     production `state/`.
"""
from __future__ import annotations

import copy
import math
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import numpy as np
import pytest

from api.live_mechanisms import LiveMechanismMonitor
from api.live_risk_store import (
    LiveRiskStore,
    canonical_symbol,
    canonical_timeframe,
    make_trade_key,
    scope_key,
)


def make_oscillating_bars(
    n: int,
    base_ts: str = "2026-08-10 00:00:00",
    base_price: float = 1.1000,
    drift: float = 0.00005,
    amp: float = 0.0012,
) -> List[Dict]:
    base = datetime.fromisoformat(base_ts.replace(" ", "T"))
    out: List[Dict] = []
    prev_c = base_price
    for i in range(n):
        ts = (base + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
        c = round(base_price + i * drift + amp * math.sin(i * 0.35), 5)
        h = round(max(prev_c, c) + 0.0004 + 0.0002 * abs(math.cos(i * 0.2)), 5)
        l = round(min(prev_c, c) - 0.0004 - 0.0002 * abs(math.sin(i * 0.15)), 5)
        out.append({
            "timestamp": ts,
            "open": round(prev_c, 5),
            "high": h,
            "low": l,
            "close": c,
            "volume": 1000 + (i % 250) * 5,
        })
        prev_c = c
    return out


class ScriptedBridge:
    def __init__(self, n_bars: int = 80) -> None:
        self.bars = make_oscillating_bars(n_bars)
        c = self.bars[-1]["close"]
        self.tick = {
            "success": True,
            "bid": round(c - 0.00005, 5),
            "ask": round(c + 0.00005, 5),
            "last": c,
            "latency_ms": 15.0,
            "rtt_ms": 15.0,
        }
        self.positions: Optional[List[Dict]] = []
        self.deals: Optional[List[Dict]] = []
        self.fail_bars = False

    def fetch_bars(self, symbol: str, timeframe: str, count: int) -> List[Dict]:
        if self.fail_bars:
            raise RuntimeError("bridge offline")
        return list(self.bars[-count:])

    def fetch_tick(self, symbol: str) -> Dict:
        return dict(self.tick)

    def fetch_positions(self) -> Optional[List[Dict]]:
        return None if self.positions is None else [dict(p) for p in self.positions]

    def fetch_deals(self) -> Optional[List[Dict]]:
        return None if self.deals is None else [dict(d) for d in self.deals]

    def advance(self, close_delta: float = 0.0003, vol_shock: float = 0.0) -> None:
        dt = datetime.fromisoformat(self.bars[-1]["timestamp"].replace(" ", "T"))
        ts = (dt + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
        prev_c = self.bars[-1]["close"]
        c = round(prev_c + close_delta, 5)
        pad = 0.0004 + vol_shock
        self.bars.append({
            "timestamp": ts,
            "open": prev_c,
            "high": round(max(prev_c, c) + pad, 5),
            "low": round(min(prev_c, c) - pad, 5),
            "close": c,
            "volume": 1200 + int(vol_shock * 100000),
        })
        self.tick = {
            "success": True,
            "bid": round(c - 0.00005, 5),
            "ask": round(c + 0.00005, 5),
            "last": c,
            "latency_ms": 15.0,
            "rtt_ms": 15.0,
        }


class RecordingGate:
    def __init__(self) -> None:
        self.snapshots: List[Dict] = []

    def submit_snapshot(self, snapshot: Dict) -> Dict:
        self.snapshots.append(dict(snapshot))
        return {"status": "ok"}


def test_canonical_normalization_and_keys() -> None:
    assert canonical_symbol("EUR_USD") == "EURUSD"
    assert canonical_symbol("EUR/USD") == "EURUSD"
    assert canonical_symbol("EURUSD.m") == "EURUSD"
    assert canonical_symbol("xauusd-pro ") == "XAUUSD"

    assert canonical_timeframe("1h") == "1H"
    assert canonical_timeframe("H1") == "1H"
    assert canonical_timeframe("4h") == "4H"
    assert canonical_timeframe("1m") == "1m"
    assert canonical_timeframe("d") == "1D"

    assert scope_key("EUR_USD", "1h") == "EURUSD|1H"
    assert scope_key("EURUSD.m", "H1") == "EURUSD|1H"
    assert make_trade_key("acc_1", "EURUSD.m", 998801) == "acc_1|EURUSD|998801"

    store = LiveRiskStore(state_dir=None)
    t1 = store.next_sim_ticket(existing_tickets=[998800, 998801])
    t2 = store.next_sim_ticket(existing_tickets=[998800])
    assert t1 == 998802
    assert t2 == 998803


def test_entry_bar_features_captured_not_exit_bar_and_signed_pnl(tmp_path) -> None:
    bridge = ScriptedBridge(n_bars=80)
    gate = RecordingGate()
    mon = LiveMechanismMonitor(
        fetch_bars=bridge.fetch_bars,
        fetch_tick=bridge.fetch_tick,
        gate=gate,
        history_count=200,
        warmup_bars=65,
        state_dir=str(tmp_path),
    )
    snap_entry = mon.register("EURUSD.m", "1m")
    assert snap_entry is not None
    assert snap_entry["meta_features"] is not None

    entry_feats = list(snap_entry["meta_features"])
    entry_ts = snap_entry["timestamp"]
    entry_px = snap_entry["price"]

    # Open BUY and SELL orders on the exact same entry bar
    mon.record_order_open(
        account_id="acc_1",
        symbol="EURUSD.m",
        side="BUY",
        volume=1.0,
        ticket=1001,
        entry_price=entry_px,
        execution_source="simulation",
    )
    mon.record_order_open(
        account_id="acc_1",
        symbol="EURUSD.m",
        side="SELL",
        volume=1.0,
        ticket=1002,
        entry_price=entry_px,
        execution_source="simulation",
    )

    # Advance 3 bars with a large upward shock so exit features != entry features
    bridge.advance(close_delta=0.0050, vol_shock=0.0040)
    bridge.advance(close_delta=0.0060, vol_shock=0.0050)
    bridge.advance(close_delta=0.0010, vol_shock=0.0010)
    updates = mon.poll()
    assert len(updates) == 1
    snap_exit = updates[0]["chain"]
    assert snap_exit["timestamp"] != entry_ts
    assert snap_exit["meta_features"] != pytest.approx(entry_feats, abs=1e-6)

    # Close BUY higher -> profitable (+PnL, loss=False), features must match ENTRY bar
    buy_recs = mon.record_trade_close(
        account_id="acc_1",
        symbol="EURUSD.m",
        ticket=1001,
        exit_price=entry_px + 0.0100,
    )
    assert len(buy_recs) == 1
    assert buy_recs[0]["loss"] is False
    assert buy_recs[0]["pnl"] == pytest.approx(0.0100, rel=1e-6)
    assert buy_recs[0]["bar_timestamp"] == entry_ts
    assert buy_recs[0]["meta_features"] == pytest.approx(entry_feats, rel=1e-9)

    # Close SELL higher -> losing (-PnL, loss=True), features must match ENTRY bar
    sell_loss_recs = mon.record_trade_close(
        account_id="acc_1",
        symbol="EURUSD.m",
        ticket=1002,
        exit_price=entry_px + 0.0100,
    )
    assert len(sell_loss_recs) == 1
    assert sell_loss_recs[0]["loss"] is True
    assert sell_loss_recs[0]["pnl"] == pytest.approx(-0.0100, rel=1e-6)
    assert sell_loss_recs[0]["bar_timestamp"] == entry_ts
    assert sell_loss_recs[0]["meta_features"] == pytest.approx(entry_feats, rel=1e-9)

    # Open SELL at new bar and close lower -> profitable SELL (loss=False)
    sell_entry_px = snap_exit["price"]
    mon.record_order_open(
        account_id="acc_1",
        symbol="EURUSD.m",
        side="SELL",
        volume=2.0,
        ticket=1003,
        entry_price=sell_entry_px,
        execution_source="simulation",
    )
    sell_win_recs = mon.record_trade_close(
        account_id="acc_1",
        symbol="EURUSD.m",
        ticket=1003,
        exit_price=sell_entry_px - 0.0050,
    )
    assert len(sell_win_recs) == 1
    assert sell_win_recs[0]["loss"] is False
    assert sell_win_recs[0]["pnl"] == pytest.approx(0.0100, rel=1e-6)


def test_open_position_and_channel_survive_restart_idempotent_close(tmp_path) -> None:
    bridge = ScriptedBridge(n_bars=80)
    gate1 = RecordingGate()
    mon1 = LiveMechanismMonitor(
        fetch_bars=bridge.fetch_bars,
        fetch_tick=bridge.fetch_tick,
        gate=gate1,
        history_count=200,
        warmup_bars=65,
        state_dir=str(tmp_path),
    )
    snap_entry = mon1.register("EURUSD.m", "1m")
    assert snap_entry is not None
    entry_feats = list(snap_entry["meta_features"])
    entry_ts = snap_entry["timestamp"]
    entry_px = snap_entry["price"]

    mon1.record_order_open(
        account_id="acc_1",
        symbol="EURUSD.m",
        side="BUY",
        volume=1.0,
        ticket=2001,
        entry_price=entry_px,
        execution_source="simulation",
    )

    # Simulate abrupt restart and append a truncated line to live_outcomes.jsonl
    outcomes_file = tmp_path / "live_outcomes.jsonl"
    outcomes_file.write_text('{"corrupt_partial_line": ', encoding="utf-8")

    # Advance bars before reboot finishes so exit bar differs from entry bar
    bridge.advance(close_delta=-0.0080, vol_shock=0.0060)
    bridge.advance(close_delta=-0.0040, vol_shock=0.0030)

    gate2 = RecordingGate()
    mon2 = LiveMechanismMonitor(
        fetch_bars=bridge.fetch_bars,
        fetch_tick=bridge.fetch_tick,
        gate=gate2,
        history_count=200,
        warmup_bars=65,
        state_dir=str(tmp_path),
    )
    restored = mon2.restore_channels()
    assert restored == 1
    assert len(mon2.active_channels()) == 1
    assert mon2.active_channels()[0]["open_positions"] == 1

    # Close pre-restart position on mon2 -> must use persisted ENTRY-bar features
    settled = mon2.record_trade_close(
        account_id="acc_1",
        symbol="EURUSD.m",
        ticket=2001,
        exit_price=entry_px - 0.0120,
    )
    assert len(settled) == 1
    assert settled[0]["loss"] is True
    assert settled[0]["bar_timestamp"] == entry_ts
    assert settled[0]["meta_features"] == pytest.approx(entry_feats, rel=1e-9)
    assert mon2.active_channels()[0]["open_positions"] == 0
    assert mon2.active_channels()[0]["meta_samples"] == 1

    # Duplicate close must be a strict no-op (idempotent)
    dup = mon2.record_trade_close(
        account_id="acc_1",
        symbol="EURUSD.m",
        ticket=2001,
        exit_price=entry_px - 0.0120,
    )
    assert dup == []
    assert mon2.active_channels()[0]["meta_samples"] == 1

    # Unregister removes subscription, but re-registering replays stored outcomes
    assert mon2.unregister("EURUSD.m", "1m") is True
    assert mon2.active_channels() == []
    mon2.register("EURUSD.m", "1m")
    ch = mon2.active_channels()[0]
    assert ch["replayed_outcomes"] == 1
    assert ch["meta_samples"] == 1


def test_delayed_warmup_recovery_when_bridge_down_on_boot(tmp_path) -> None:
    bridge = ScriptedBridge(n_bars=80)
    bridge.fail_bars = True
    gate = RecordingGate()
    mon = LiveMechanismMonitor(
        fetch_bars=bridge.fetch_bars,
        fetch_tick=bridge.fetch_tick,
        gate=gate,
        history_count=200,
        warmup_bars=60,
        state_dir=str(tmp_path),
    )
    assert mon.register("EURUSD.m", "1m") is None
    assert mon.active_channels()[0]["warmup_done"] is False
    assert mon.poll() == []
    assert len(gate.snapshots) == 0

    # Bridge recovers -> next poll executes warmup (not flooding live updates)
    bridge.fail_bars = False
    updates = mon.poll()
    assert updates == []
    ch = mon.active_channels()[0]
    assert ch["warmup_done"] is True
    assert ch["warmup_bars"] == 60
    assert len(gate.snapshots) == 1

    # Next new closed bar emits normally
    bridge.advance(close_delta=0.0005)
    updates2 = mon.poll()
    assert len(updates2) == 1
    assert len(gate.snapshots) == 2


def test_full_470_trade_warmup_parity_and_predictive_risk_gate_across_restart(tmp_path) -> None:
    # 501 warmup bars (500 P-CRC settled) + ~125 forward bars -> 470 trades spans
    # >= 150 OnlineBayesMeta samples + >= 150 meta_sizer fit + >= 170 out-of-sample probs
    # so `bayes_meta_isotonic` trailing terciles and predictive risk veto engage.
    bars_all = make_oscillating_bars(750)
    live_bars = list(bars_all[:595])

    class ReplayableBridge(ScriptedBridge):
        def __init__(self, initial_bars: List[Dict]) -> None:
            super().__init__(n_bars=10)
            self.bars = [dict(b) for b in initial_bars]
            c = self.bars[-1]["close"]
            self.tick = {
                "success": True,
                "bid": round(c - 0.00005, 5),
                "ask": round(c + 0.00005, 5),
                "last": c,
                "latency_ms": 15.0,
                "rtt_ms": 15.0,
            }

    bridge_a = ReplayableBridge(live_bars)
    gate_a = RecordingGate()
    mon_a = LiveMechanismMonitor(
        fetch_bars=bridge_a.fetch_bars,
        fetch_tick=bridge_a.fetch_tick,
        gate=gate_a,
        history_count=750,
        warmup_bars=501,
        state_dir=None,
    )

    bridge_b = ReplayableBridge(live_bars)
    gate_b = RecordingGate()
    mon_b_pre = LiveMechanismMonitor(
        fetch_bars=bridge_b.fetch_bars,
        fetch_tick=bridge_b.fetch_tick,
        gate=gate_b,
        history_count=750,
        warmup_bars=501,
        state_dir=str(tmp_path),
    )

    snap_a0 = mon_a.register("EURUSD.m", "1m")
    snap_b0 = mon_b_pre.register("EURUSD.m", "1m")
    assert snap_a0 is not None and snap_b0 is not None
    assert snap_a0["provenance_retained"] == 500

    # Generate 470 settled trades with a continuous logistic gradient over features
    # so trailing calibrated P(loss) spans a wide range without saturating at 1.0.
    n_trades = 470
    rng = np.random.default_rng(7)
    for t in range(n_trades):
        bar_idx = 595 + (t // 4)
        if t % 4 == 0 and bar_idx < len(bars_all) - 2:
            bar_new = dict(bars_all[bar_idx])
            bridge_a.bars.append(bar_new)
            bridge_b.bars.append(dict(bar_new))
            mon_a.poll()
            mon_b_pre.poll()

        cur_snap = next(iter(mon_a._channels.values())).latest
        feats = cur_snap["meta_features"]
        logit = max(-10.0, min(10.0, float(feats[0]) * 3.0 + float(feats[1]) * 1.5))
        p_loss_true = 1.0 / (1.0 + math.exp(-logit))
        pnl = -15.0 if float(rng.random()) < p_loss_true else 20.0
        tkt = 3000 + t

        mon_a.record_order_open("acc_1", "EURUSD.m", "BUY", 0.5, tkt, entry_price=1.10)
        mon_a.record_trade_close("acc_1", "EURUSD.m", tkt, pnl=pnl)

        mon_b_pre.record_order_open("acc_1", "EURUSD.m", "BUY", 0.5, tkt, entry_price=1.10)
        mon_b_pre.record_trade_close("acc_1", "EURUSD.m", tkt, pnl=pnl)

    # Simulate cold server restart for B over identical history
    bridge_b_restart = ReplayableBridge(list(bridge_b.bars))
    gate_b2 = RecordingGate()
    mon_b_post = LiveMechanismMonitor(
        fetch_bars=bridge_b_restart.fetch_bars,
        fetch_tick=bridge_b_restart.fetch_tick,
        gate=gate_b2,
        history_count=750,
        warmup_bars=501,
        state_dir=str(tmp_path),
    )
    assert mon_b_post.restore_channels() == 1

    # Advance one identical final bar on both uninterrupted A and restarted B
    final_bar = dict(bars_all[-1])
    bridge_a.bars.append(dict(final_bar))
    bridge_b_restart.bars.append(dict(final_bar))
    upd_a = mon_a.poll()
    upd_b = mon_b_post.poll()
    assert len(upd_a) == 1 and len(upd_b) == 1

    snap_a = upd_a[0]["chain"]
    snap_b = upd_b[0]["chain"]
    chain_a = next(iter(mon_a._channels.values())).chain
    chain_b = next(iter(mon_b_post._channels.values())).chain

    assert chain_a.online_meta.samples == n_trades
    assert chain_b.online_meta.samples == n_trades
    assert chain_a.online_meta.ready() and chain_b.online_meta.ready()
    assert np.allclose(chain_a.online_meta._w, chain_b.online_meta._w, atol=1e-9)
    assert np.allclose(chain_a.online_meta._cov, chain_b.online_meta._cov, atol=1e-9)

    assert chain_a.meta_sizer.samples == n_trades - 150
    assert chain_b.meta_sizer.samples == chain_a.meta_sizer.samples
    assert chain_b.meta_sizer.ready() is True
    assert chain_b.meta_sizer._trailing_cuts() is not None

    assert snap_b["size_scale_source"] == "bayes_meta_isotonic"
    assert snap_a["size_scale_source"] == snap_b["size_scale_source"]
    assert snap_b["meta_risk_ucb"] == pytest.approx(snap_a["meta_risk_ucb"], rel=1e-6)
    assert snap_b["size_scale"] == pytest.approx(snap_a["size_scale"], rel=1e-6)
    assert mon_b_post.active_channels()[0]["replayed_outcomes"] == n_trades

    # Verify predictive risk gate stays identically calibrated across restart
    high_risk_probe = max(chain_b.meta_sizer._scores) + 1.0
    assert chain_a.meta_sizer.should_refuse(high_risk_probe) is True
    assert chain_b.meta_sizer.should_refuse(high_risk_probe) is True
    assert gate_b2.snapshots[-1]["size_scale_source"] == "bayes_meta_isotonic"


def test_mt5_external_sl_tp_deal_reconciliation_and_missing_fallback(tmp_path) -> None:
    bridge = ScriptedBridge(n_bars=80)
    gate = RecordingGate()
    mon = LiveMechanismMonitor(
        fetch_bars=bridge.fetch_bars,
        fetch_tick=bridge.fetch_tick,
        fetch_positions=bridge.fetch_positions,
        fetch_deals=bridge.fetch_deals,
        reconcile_positions=True,
        gate=gate,
        history_count=200,
        warmup_bars=65,
        state_dir=str(tmp_path),
    )
    snap = mon.register("EURUSD.m", "1m")
    assert snap is not None
    entry_feats = list(snap["meta_features"])

    # 1. Open two mt5_bridge positions on entry bar
    mon.record_order_open("acc_1", "EURUSD.m", "BUY", 0.5, 5001, entry_price=1.1000, execution_source="mt5_bridge")
    mon.record_order_open("acc_1", "EURUSD.m", "SELL", 0.5, 5002, entry_price=1.1000, execution_source="mt5_bridge")

    # Both visible on MT5 with floating PnL update -> stay open
    bridge.positions = [
        {"ticket": 5001, "symbol": "EURUSD.m", "entryPrice": 1.1000, "floatingPnl": -4.0},
        {"ticket": 5002, "symbol": "EURUSD.m", "entryPrice": 1.1000, "floatingPnl": 18.5},
    ]
    mon.poll()
    assert mon.active_channels()[0]["open_positions"] == 2

    # Bridge briefly unreachable -> never close blindly
    bridge.positions = None
    mon.poll()
    assert mon.active_channels()[0]["open_positions"] == 2

    # 5001 hits SL on MT5 with closing deal (-12.0 - 0.7 - 0.3 = -13.0);
    # 5002 disappears without deal history yet -> miss #1 keeps open
    bridge.positions = []
    bridge.deals = [
        {"position_id": 5001, "price": 1.0985, "profit": -12.0, "commission": -0.7, "swap": -0.3},
    ]
    mon.poll()
    ch = mon.active_channels()[0]
    assert ch["open_positions"] == 1
    assert ch["meta_samples"] == 1

    # 2nd consecutive missing poll for 5002 -> settles using last_known_pnl (18.5 -> win)
    mon.poll()
    ch = mon.active_channels()[0]
    assert ch["open_positions"] == 0
    assert ch["meta_samples"] == 2

    outcomes = mon._risk_store.outcomes_for("EURUSD.m", "1m")
    assert len(outcomes) == 2
    by_ticket = {r["ticket"]: r for r in outcomes}
    assert by_ticket[5001]["pnl"] == pytest.approx(-13.0, rel=1e-6)
    assert by_ticket[5001]["loss"] is True
    assert by_ticket[5001]["close_source"] == "mt5_deal_reconcile"
    assert by_ticket[5001]["meta_features"] == pytest.approx(entry_feats, rel=1e-9)

    assert by_ticket[5002]["pnl"] == pytest.approx(18.5, rel=1e-6)
    assert by_ticket[5002]["loss"] is False
    assert by_ticket[5002]["close_source"] == "mt5_absent_reconcile"


def test_fastapi_endpoint_roundtrip_with_temp_state_dir(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient
    import httpx
    import api.main as main_mod

    bridge = ScriptedBridge(n_bars=80)
    orig_mech = main_mod._MECH
    orig_resolve = copy.deepcopy(main_mod._resolve_cache)
    agent = main_mod.ctx.account_agents["acc_1"]
    st = agent.current_state()
    orig_positions = copy.deepcopy(getattr(st, "positions", []))
    orig_open_pos = copy.deepcopy(getattr(st, "open_positions", {}))
    orig_gate_status = main_mod._GATE.status()

    # Mock outbound httpx calls to localhost:8001 so test never touches live MT5
    def _fake_httpx_get(url, *args, **kwargs):
        class _Resp:
            status_code = 503
            text = "mock offline"
            def json(self):
                return {"status": "error"}
        return _Resp()

    def _fake_httpx_post(url, *args, **kwargs):
        raise httpx.ConnectError("mock offline")

    monkeypatch.setattr(httpx, "get", _fake_httpx_get)
    monkeypatch.setattr(httpx, "post", _fake_httpx_post)

    test_mech = LiveMechanismMonitor(
        fetch_bars=bridge.fetch_bars,
        fetch_tick=bridge.fetch_tick,
        gate=main_mod._GATE,
        history_count=200,
        warmup_bars=60,
        state_dir=str(tmp_path),
    )

    try:
        main_mod._MECH = test_mech
        st.positions = []
        st.open_positions = {}
        main_mod._GATE.arm()

        client = TestClient(main_mod.app)

        # 1. Register channel -> feeds warmed snapshot to _GATE
        r_reg = client.post(
            "/api/v1/mechanisms/register",
            json={"symbol": "EURUSD.m", "timeframe": "1m"},
        )
        assert r_reg.status_code == 200
        assert r_reg.json()["status"] == "success"

        # 2. Gate order -> succeeds in simulation fallback, returns unique ticket, stores entry ctx
        r_ord = client.post(
            "/api/v1/gate/order",
            json={
                "account_id": "acc_1",
                "symbol": "EURUSD.m",
                "side": "BUY",
                "volume": 0.1,
            },
        )
        assert r_ord.status_code == 200
        d_ord = r_ord.json()
        assert d_ord["status"] == "success"
        tkt1 = d_ord["ticket"]
        assert isinstance(tkt1, int)

        r_warm1 = client.get("/api/v1/mechanisms/warm-state").json()["warm_state"]
        assert r_warm1["open_positions"] == 1

        # 3. Advance bar upward, then close via /api/v1/gate/close -> settled outcome recorded
        bridge.advance(close_delta=0.0020)
        test_mech.poll()
        r_cls = client.post(
            "/api/v1/gate/close",
            json={"account_id": "acc_1", "symbol": "EURUSD.m", "ticket": tkt1},
        )
        assert r_cls.status_code == 200
        assert r_cls.json()["status"] == "success"

        # 4. Standard /api/v1/order + /api/v1/close roundtrip
        r_ord2 = client.post(
            "/api/v1/order",
            json={
                "account_id": "acc_1",
                "symbol": "EURUSD.m",
                "side": "SELL",
                "volume": 0.2,
            },
        ).json()
        assert r_ord2["status"] == "success"
        tkt2 = r_ord2["ticket"]
        assert tkt2 != tkt1

        bridge.advance(close_delta=0.0030)
        test_mech.poll()
        r_cls2 = client.post(
            "/api/v1/close",
            json={"account_id": "acc_1", "ticket": tkt2},
        ).json()
        assert r_cls2["status"] == "success"

        r_warm2 = client.get("/api/v1/mechanisms/warm-state").json()["warm_state"]
        assert r_warm2["open_positions"] == 0
        assert r_warm2["total_outcomes"] == 2
        assert r_warm2["active_channels"][0]["meta_samples"] == 2
    finally:
        main_mod._MECH = orig_mech
        main_mod._resolve_cache.clear()
        main_mod._resolve_cache.update(orig_resolve)
        st.positions = orig_positions
        st.open_positions = orig_open_pos
        if orig_gate_status.get("state") == "ARMED":
            main_mod._GATE.arm()
