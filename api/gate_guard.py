"""
Phase B — Armed Safety Gate.

A tamper-resistant gate that resists emotional override. State survives the
frontend (it lives server-side) and **auto-rearms on API restart** (the module
singleton resets to ``armed``). Disarming requires a PIN plus a mandatory
countdown; cancellation is instant; a fully-disarmed gate auto-rearms itself
after ``GATE_MAX_DISARMED_S``.

Decisions are NOT recomputed on the order click. Live mechanism snapshots are
pushed asynchronously (``submit_snapshot`` / ``POST /api/v1/gate/snapshot``) and
``order()`` evaluates the cached snapshot through the existing
``ExecutionGate`` (the examiner-validated layer-0 hard refusal) — ONE refusal
mechanism, ONE audit trail. This module only orchestrates.

Env knobs:
  GATE_DISARM_PIN        — required to disarm; if unset the gate is fail-closed
  GATE_DISARM_DELAY_S    — countdown before disarm completes (default 300)
  GATE_MAX_DISARMED_S    — auto-rearm after this long disarmed (default 4h)
"""
import json
import logging
import os
import time
from collections import deque
from typing import Callable, Dict, List, Optional

from layer2_validation.guardian import MarketFeedHealth, MetaCognitiveGuardian
from layer3_regime.classifier import Regime
from layer0_execution.execution_gate import (
    ExecutionGate,
    ExecutionRefusalPacketException,
)

logger = logging.getLogger(__name__)

# Wrong-PIN sliding-window rate limit: MAX_ATTEMPTS per WINDOW_S.
MAX_ATTEMPTS = 5
ATTEMPT_WINDOW_S = 60.0

STATE_ARMED = "armed"
STATE_PENDING = "pending_disarm"
STATE_DISARMED = "disarmed"

_AUDIT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state")
_DEFAULT_AUDIT_PATH = os.path.join(_AUDIT_DIR, "gate_audit.jsonl")


def _to_regime(value) -> Regime:
    if isinstance(value, Regime):
        return value
    try:
        return Regime(str(value).lower())
    except ValueError:
        return Regime.RANGING


class ArmedGate:
    """Server-side armed execution gate (module-level singleton ``GATE``)."""

    def __init__(
        self,
        guardian: Optional[MetaCognitiveGuardian] = None,
        gate: Optional[ExecutionGate] = None,
        clock: Optional[Callable[[], float]] = None,
        audit_path: Optional[str] = None,
        pin: Optional[str] = None,
        disarm_delay_s: float = 300.0,
        max_disarmed_s: float = 14400.0,
    ) -> None:
        # Must match engine/mechanism_pipeline.py (the snapshot authority):
        # both the chain and the dispatch re-inspection refuse above u=0.60,
        # so an approved snapshot can never be re-refused on threshold alone.
        self.guardian = guardian or MetaCognitiveGuardian(max_epistemic_uncertainty=0.60)
        self.gate = gate or ExecutionGate(guardian=self.guardian)
        self._clock = clock or time.time
        self.audit_path = audit_path or os.getenv("GATE_AUDIT_PATH", _DEFAULT_AUDIT_PATH)

        self.pin = pin if pin is not None else os.getenv("GATE_DISARM_PIN")
        # Env overrides beat constructor defaults unless an explicit float was
        # passed by a caller that already resolved env.
        self.disarm_delay_s = disarm_delay_s if disarm_delay_s else float(
            os.getenv("GATE_DISARM_DELAY_S", "300"))
        self.max_disarmed_s = max_disarmed_s if max_disarmed_s else float(
            os.getenv("GATE_MAX_DISARMED_S", "14400"))

        self.state = STATE_ARMED
        self.pending_until: Optional[float] = None
        self.disarmed_until: Optional[float] = None
        self._attempts: deque = deque()
        self._latest_snapshot: Optional[Dict] = None
        self._closed_integrity = False  # kept for future tamper-evidence wiring

    # ------------------------------------------------------------------
    # Time + audit
    # ------------------------------------------------------------------
    def _now(self) -> float:
        return self._clock()

    def _audit(self, event: str, result: str, **meta) -> None:
        entry = {
            "ts": self._now(),
            "event": event,
            "result": result,
            "state_after": self.state,
            "meta": meta,
        }
        try:
            os.makedirs(os.path.dirname(self.audit_path), exist_ok=True)
            with open(self.audit_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
                f.flush()
        except Exception as e:  # auditing must never block trading
            logger.warning("gate audit write failed: %s", e)

    # ------------------------------------------------------------------
    # State transitions
    # ------------------------------------------------------------------
    def _tick(self) -> None:
        """Let the countdown and auto-rearm timers fire. Checked on every call."""
        now = self._now()
        if self.state == STATE_PENDING and self.pending_until and now >= self.pending_until:
            self.state = STATE_DISARMED
            self.disarmed_until = now + self.max_disarmed_s
            self.pending_until = None
            self._audit("disarm_completed", "DISARMED", disarmed_until=self.disarmed_until)
        elif self.state == STATE_DISARMED and self.disarmed_until and now >= self.disarmed_until:
            self.state = STATE_ARMED
            self.disarmed_until = None
            self._audit("auto_rearm", "ARMED")

    def disarm(self, pin: str) -> Dict:
        """Request disarm: requires the configured PIN; a correct PIN only moves
        the gate to ``pending_disarm`` for the mandatory countdown."""
        self._tick()
        now = self._now()
        if not self.pin:
            self._audit("disarm_attempt", "FAIL_CLOSED_NO_PIN")
            return {"status": "refused", "reason": "FAIL_CLOSED_NO_PIN",
                    "state": self.state, "guarded": self.armed}

        self._attempts.append(now)
        while self._attempts and now - self._attempts[0] > ATTEMPT_WINDOW_S:
            self._attempts.popleft()
        if len(self._attempts) > MAX_ATTEMPTS:
            self._audit("disarm_attempt", "RATE_LIMITED", pin_ok=False)
            return {"status": "refused", "reason": "RATE_LIMITED",
                    "state": self.state, "guarded": self.armed,
                    "retry_after_s": int(ATTEMPT_WINDOW_S - (now - self._attempts[0])) if self._attempts else 0}

        if pin != self.pin:
            self._audit("disarm_attempt", "WRONG_PIN", pin_ok=False)
            return {"status": "refused", "reason": "WRONG_PIN",
                    "state": self.state, "guarded": self.armed,
                    "attempts_remaining": max(0, MAX_ATTEMPTS + 1 - len(self._attempts))}

        # Correct PIN: mandatory countdown, not instant disarm.
        self._attempts.clear()
        self.state = STATE_PENDING
        self.pending_until = now + self.disarm_delay_s
        self._audit("disarm_attempt", "PENDING", pin_ok=True,
                    pending_until=self.pending_until, delay_s=self.disarm_delay_s)
        return {"status": "pending", "reason": "DELAY_ACTIVE",
                "state": self.state, "guarded": self.armed,
                "pending_until": self.pending_until,
                "delay_s": self.disarm_delay_s}

    def cancel_disarm(self) -> Dict:
        """Instantly undo a pending disarm."""
        self._tick()
        if self.state == STATE_PENDING:
            self.state = STATE_ARMED
            self.pending_until = None
            self._audit("disarm_cancelled", "ARMED")
            return {"status": "success", "state": self.state, "guarded": self.armed}
        return {"status": "success", "state": self.state, "guarded": self.armed,
                "message": "no pending disarm"}

    def arm(self) -> Dict:
        """Instantly arm from any state."""
        self._tick()
        self.state = STATE_ARMED
        self.pending_until = None
        self.disarmed_until = None
        self._audit("arm", "ARMED")
        return {"status": "success", "state": self.state, "guarded": self.armed}

    @property
    def armed(self) -> bool:
        # pending_disarm is still guarded: the countdown delay is the protection.
        return self.state in (STATE_ARMED, STATE_PENDING)

    def status(self) -> Dict:
        self._tick()
        now = self._now()
        snap = self._latest_snapshot or {}
        return {
            "status": "success",
            "state": self.state,
            "guarded": self.armed,
            "fail_closed": not self.pin,
            "pending_until": self.pending_until,
            "pending_remaining_s": max(0, int(self.pending_until - now)) if self.state == STATE_PENDING and self.pending_until else None,
            "disarmed_until": self.disarmed_until,
            "auto_rearm_in_s": max(0, int(self.disarmed_until - now)) if self.state == STATE_DISARMED and self.disarmed_until else None,
            "disarm_delay_s": self.disarm_delay_s,
            "max_disarmed_s": self.max_disarmed_s,
            "snapshot_available": self._latest_snapshot is not None,
            "snapshot": {
                "strategy_id": snap.get("strategy_id"),
                "timestamp": snap.get("timestamp"),
                "m_t": snap.get("m_t"),
                "approved": snap.get("approved"),
                "refusal_reason": snap.get("refusal_reason"),
            } if snap else None,
        }

    # ------------------------------------------------------------------
    # Mechanism snapshot caching (live pushes, never computed on the click)
    # ------------------------------------------------------------------
    def submit_snapshot(self, snapshot: Dict) -> Dict:
        self._latest_snapshot = dict(snapshot or {})
        return {"status": "success", "cached": True}

    def clear_snapshot(self) -> Dict:
        self._latest_snapshot = None
        self._audit("snapshot_cleared", result="NONE")
        return {"status": "success"}

    # ------------------------------------------------------------------
    # Order gating
    # ------------------------------------------------------------------
    def order(
        self,
        req: Dict,
        snapshot: Optional[Dict] = None,
        send_fn: Optional[Callable[[], object]] = None,
    ) -> Dict:
        """Gate an order dispatch.

        - armed/pending_disarm: evaluate the cached mechanism snapshot (no
          synchronous recompute) and forward through ExecutionGate — the real
          hard refusal; refuse with the Guardian reason if degraded.
        - disarmed: forward unguarded and audit ``unguarded: true``.
        - no snapshot at all: fail closed (``NO_MECHANISM_SNAPSHOT``).
        """
        self._tick()
        now = self._now()
        meta = {k: req.get(k) for k in ("account_id", "symbol", "side", "volume")}
        meta = {k: v for k, v in meta.items() if v is not None}

        snap = snapshot or self._latest_snapshot
        if not snap:
            self._audit("order_refused", "NO_MECHANISM_SNAPSHOT", **meta)
            return {"status": "refused", "reason": "NO_MECHANISM_SNAPSHOT",
                    "guarded": self.armed, "timestamp": now}

        feed = MarketFeedHealth(
            latency_ms=float(snap.get("latency_ms", 0.0) or 0.0),
            bid_ask_spread=float(snap.get("bid_ask_spread", 0.0) or 0.0),
            normal_spread_baseline=max(float(snap.get("normal_spread_baseline", 0.0) or 0.0), 1e-6),
            is_stale=bool(snap.get("is_stale", False)),
        )
        strategy_id = str(snap.get("strategy_id", "gate"))
        regime = _to_regime(snap.get("regime", "ranging"))
        radius = float(snap.get("conformal_radius", snap.get("quantile_q", 0.01)) or 0.01)
        u = float(snap.get("epistemic_uncertainty", 0.0) or 0.0)

        if self.armed:
            # Fast path: the pushed snapshot already refused.
            if snap.get("approved") is False:
                reason = str(snap.get("refusal_reason") or "GUARDIAN_REFUSED")
                self._audit("order_refused", reason, unguarded=False, **meta)
                return {"status": "refused", "reason": reason,
                        "guarded": True, "m_t": snap.get("m_t"),
                        "timestamp": now}
            # Authoritative hard refusal at the ExecutionGate layer (same cached
            # feed/regime/radius — one refusal mechanism, zero recompute).
            if send_fn is None:
                self._audit("order_refused", "NO_DISPATCH_TARGET", unguarded=False, **meta)
                return {"status": "refused", "reason": "NO_DISPATCH_TARGET",
                        "guarded": True, "timestamp": now}
            try:
                self.gate.inspect_and_dispatch(
                    send_fn=send_fn,
                    strategy_id=strategy_id,
                    feed_health=feed,
                    conformal_radius=radius,
                    regime=regime,
                    epistemic_uncertainty=u,
                    vol_expansion_detected=snap.get("vol_expansion_detected"),
                )
            except ExecutionRefusalPacketException as e:
                self._audit("order_refused", e.reason, unguarded=False,
                            m_t=e.metrics.get("m_t"), **meta)
                return {"status": "refused", "reason": e.reason,
                        "guarded": True, "m_t": e.metrics.get("m_t"),
                        "timestamp": now}
            except Exception as e:
                # Network/bridge failure — refusal, never a partial state.
                self._audit("order_refused", f"DISPATCH_ERROR", unguarded=False,
                            detail=f"{type(e).__name__}: {e}", **meta)
                return {"status": "refused", "reason": "DISPATCH_ERROR",
                        "detail": f"{type(e).__name__}: {e}",
                        "guarded": True, "timestamp": now}
            self._audit("order_dispatched", "APPROVED", unguarded=False, **meta)
            return {"status": "success", "guarded": True, "approved": True,
                    "timestamp": now}

        # Disarmed: forward unguarded but keep the trail.
        if send_fn is not None:
            try:
                send_fn()
            except Exception as e:
                self._audit("order_forwarded", "DISPATCH_ERROR", unguarded=True,
                            detail=f"{type(e).__name__}: {e}", **meta)
                return {"status": "error", "message": f"{type(e).__name__}: {e}",
                        "guarded": False, "unguarded": True, "timestamp": now}
        self._audit("order_forwarded", "UNGUARDED", unguarded=True, **meta)
        return {"status": "success", "guarded": False, "unguarded": True,
                "timestamp": now}

    # ------------------------------------------------------------------
    # Audit trail
    # ------------------------------------------------------------------
    def audit_entries(self, limit: int = 200) -> List[Dict]:
        entries: List[Dict] = []
        try:
            with open(self.audit_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            entries.append(json.loads(line))
                        except ValueError:
                            continue
        except FileNotFoundError:
            return []
        except Exception as e:
            logger.warning("gate audit read failed: %s", e)
            return []
        entries.reverse()
        return entries[:limit]


# Module-level singleton: survives the frontend, auto-rearms on API restart.
GATE = ArmedGate()