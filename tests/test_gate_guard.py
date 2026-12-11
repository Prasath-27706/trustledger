"""
Phase B tests — Armed Safety Gate (api/gate_guard.py).

Covers: PIN + countdown required, instant cancel, auto-rearm after the max
disarmed window, fail-closed with no PIN configured, wrong-PIN rate limit,
append-only JSONL audit, and order() semantics (fail-closed without a snapshot,
refusal on degraded cached snapshot, hard refusal via the layer-0 ExecutionGate
when armed, dispatch when approved, unguarded forward when disarmed).
"""
import json

import pytest

from api.gate_guard import (
    ArmedGate,
    STATE_ARMED,
    STATE_PENDING,
    STATE_DISARMED,
)
from layer2_validation.guardian import MetaCognitiveGuardian


class FakeClock:
    def __init__(self, start=1_000_000.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def make_gate(tmp_path, pin="1234", delay_s=100.0, max_disarmed_s=1000.0):
    clock = FakeClock()
    audit = tmp_path / "gate_audit.jsonl"
    return ArmedGate(
        pin=pin,
        clock=clock,
        audit_path=str(audit),
        disarm_delay_s=delay_s,
        max_disarmed_s=max_disarmed_s,
    ), clock, audit


def nominal_snapshot(**overrides):
    snap = {
        "strategy_id": "test",
        "regime": "trending",
        "regime_entropy": 0.2,
        "epistemic_uncertainty": 0.1,
        "conformal_radius": 0.01,
        "m_t": 0.8,
        "approved": True,
        "latency_ms": 20.0,
        "bid_ask_spread": 0.0001,
        "normal_spread_baseline": 0.0001,
        "is_stale": False,
    }
    snap.update(overrides)
    return snap


def req(**overrides):
    r = {"account_id": "acc_1", "symbol": "EURUSD.m", "side": "BUY", "volume": 0.01}
    r.update(overrides)
    return r


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------
def test_default_state_is_armed(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    assert gate.state == STATE_ARMED
    assert gate.armed is True


def test_fail_closed_without_pin(tmp_path):
    gate, _, audit = make_gate(tmp_path, pin="")
    res = gate.disarm("anything")
    assert res["status"] == "refused"
    assert res["reason"] == "FAIL_CLOSED_NO_PIN"
    assert gate.state == STATE_ARMED
    lines = audit.read_text().splitlines()
    assert any("FAIL_CLOSED_NO_PIN" in line for line in lines)


def test_wrong_pin_refused_and_audited(tmp_path):
    gate, _, audit = make_gate(tmp_path)
    res = gate.disarm("0000")
    assert res["status"] == "refused"
    assert res["reason"] == "WRONG_PIN"
    assert gate.state == STATE_ARMED
    assert "WRONG_PIN" in audit.read_text()


def test_disarm_requires_delay_not_instant(tmp_path):
    gate, clock, _ = make_gate(tmp_path)
    res = gate.disarm("1234")
    assert res["status"] == "pending"
    assert res["reason"] == "DELAY_ACTIVE"
    assert gate.state == STATE_PENDING
    assert gate.armed is True  # countdown is still guarded
    assert gate.pending_until == clock() + 100.0


def test_pending_still_guards_orders(tmp_path):
    gate, clock, _ = make_gate(tmp_path)
    gate.disarm("1234")
    gate.submit_snapshot(nominal_snapshot())
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["guarded"] is True
    assert res["status"] == "success"
    assert len(sent) == 1


def test_cancel_disarm_is_instant(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    gate.disarm("1234")
    assert gate.state == STATE_PENDING
    res = gate.cancel_disarm()
    assert res["status"] == "success"
    assert gate.state == STATE_ARMED
    assert gate.armed is True


def test_disarm_completes_after_delay(tmp_path):
    gate, clock, _ = make_gate(tmp_path)
    gate.disarm("1234")
    clock.advance(100.0)
    gate.status()  # any call lets the countdown timer fire
    assert gate.state == STATE_DISARMED
    assert gate.armed is False
    assert gate.disarmed_until == clock() + 1000.0


def test_auto_rearm_after_max_disarmed(tmp_path):
    gate, clock, audit = make_gate(tmp_path)
    gate.disarm("1234")
    clock.advance(100.0)  # countdown completes
    gate.status()
    assert gate.state == STATE_DISARMED
    clock.advance(1000.0)  # past auto-rearm
    gate.status()          # auto-rearm fires on any call
    assert gate.state == STATE_ARMED
    assert "auto_rearm" in audit.read_text()


def test_arm_is_instant_from_any_state(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    gate.disarm("1234")
    gate.arm()
    assert gate.state == STATE_ARMED
    gate.disarm("1234")
    gate.disarm("1234")  # re-enter pending
    gate.arm()
    assert gate.state == STATE_ARMED


def test_rate_limit_blocks_brute_force(tmp_path):
    gate, clock, _ = make_gate(tmp_path)
    for _ in range(5):
        gate.disarm("0000")
    # The 6th attempt (even with the correct PIN) is rate-limited.
    res = gate.disarm("1234")
    assert res["status"] == "refused"
    assert res["reason"] == "RATE_LIMITED"
    # Window slides -> correct PIN works again.
    clock.advance(61.0)
    res = gate.disarm("1234")
    assert res["status"] == "pending"


# ---------------------------------------------------------------------------
# Audit trail
# ---------------------------------------------------------------------------
def test_audit_entries_append_and_are_readable(tmp_path):
    gate, clock, audit = make_gate(tmp_path)
    gate.disarm("0000")  # wrong pin
    gate.disarm("1234")  # pending
    entries = gate.audit_entries()
    assert len(entries) == 2
    assert entries[0]["event"] == "disarm_attempt"  # newest first
    assert entries[0]["result"] == "PENDING"
    assert entries[1]["result"] == "WRONG_PIN"
    # Raw file is valid append-only JSONL, one object per line.
    lines = audit.read_text().splitlines()
    assert len(lines) == 2
    for line in lines:
        json.loads(line)


# ---------------------------------------------------------------------------
# Order gating
# ---------------------------------------------------------------------------
def test_order_fails_closed_without_snapshot(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "refused"
    assert res["reason"] == "NO_MECHANISM_SNAPSHOT"
    assert len(sent) == 0


def test_order_refused_when_cached_snapshot_degraded(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot(approved=False, refusal_reason="R_EECR_REFUSAL_MASS"))
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "refused"
    assert res["reason"] == "R_EECR_REFUSAL_MASS"
    assert len(sent) == 0


def test_order_refused_by_executiongate_on_stale_feed(tmp_path):
    # Even a snapshot that *claims* approved=True must be re-checked by the
    # layer-0 ExecutionGate (single refusal mechanism, not a trust-me flag).
    gate, _, _ = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot(approved=True, is_stale=True))
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "refused"
    assert res["reason"] == "STALE_MARKET_FEED"
    assert len(sent) == 0


def test_order_dispatches_when_armed_and_nominal(tmp_path):
    gate, _, audit = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot())
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "success"
    assert res["guarded"] is True
    assert len(sent) == 1
    assert "order_dispatched" in audit.read_text()


def test_order_forwards_unguarded_when_disarmed(tmp_path):
    gate, clock, audit = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot())
    gate.disarm("1234")
    clock.advance(100.0)  # countdown completes on the next call -> disarmed
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))  # ticks -> disarmed
    assert res["status"] == "success"
    assert res["guarded"] is False
    assert res["unguarded"] is True
    assert len(sent) == 1
    assert gate.armed is False
    lines = audit.read_text().splitlines()
    assert any("UNGUARDED" in line for line in lines)


def test_order_with_inline_snapshot(tmp_path):
    # The order endpoint can carry an inline snapshot (no prior push needed).
    gate, _, _ = make_gate(tmp_path)
    sent = []
    res = gate.order(req(), snapshot=nominal_snapshot(), send_fn=lambda: sent.append(1))
    assert res["status"] == "success"
    assert len(sent) == 1


def test_dispatch_error_is_refusal_never_partial(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot())

    def boom():
        raise RuntimeError("bridge down")

    res = gate.order(req(), send_fn=boom)
    assert res["status"] == "refused"
    assert res["reason"] == "DISPATCH_ERROR"
    assert "bridge down" in res.get("detail", "")


# ---------------------------------------------------------------------------
# vol_expansion_detected forwarding (journal §15 claim — was never wired)
# ---------------------------------------------------------------------------
def test_order_refused_on_missing_vol_expansion(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot(vol_expansion_detected=False))
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "refused"
    assert res["reason"] == "LOW_VOLATILITY_EXPANSION"
    assert len(sent) == 0


def test_order_dispatches_when_vol_expansion_detected(tmp_path):
    gate, _, _ = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot(vol_expansion_detected=True))
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "success"
    assert len(sent) == 1


def test_absent_vol_expansion_field_does_not_refuse(tmp_path):
    # None (field not provided) must NOT trigger the False-branch hard rule.
    gate, _, _ = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot())
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "success"
    assert len(sent) == 1


# ---------------------------------------------------------------------------
# Threshold parity: dispatch gates share the snapshot authority's u=0.60
# ---------------------------------------------------------------------------
def test_dispatch_guardian_matches_chain_threshold():
    from engine.mechanism_pipeline import MechanismChain
    from layer0_execution.execution_gate import ExecutionGate

    chain_u = MechanismChain().guardian.max_epistemic_uncertainty
    gate_u = ExecutionGate().guardian.max_epistemic_uncertainty
    armed_u = ArmedGate().guardian.max_epistemic_uncertainty
    assert chain_u == gate_u == armed_u == 0.60


def test_nominal_band_snapshot_not_re_refused_on_threshold(tmp_path):
    # u = 0.55 is approved by the chain (threshold 0.60). The dispatch
    # re-inspection must not disagree and refuse HIGH_EPISTEMIC_UNCERTAINTY.
    gate, _, _ = make_gate(tmp_path)
    gate.submit_snapshot(nominal_snapshot(epistemic_uncertainty=0.55))
    sent = []
    res = gate.order(req(), send_fn=lambda: sent.append(1))
    assert res["status"] == "success"
    assert len(sent) == 1