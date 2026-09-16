"""
Layer 0 — Execution Gate & Network Packet Invalidation Manager
Implementation of the hardware execution refusal gate coupling Meta-Cognitive Guardian
self-awareness metrics (M_t) to outbound network packet transmission and order socket dispatch.
"""
from typing import Callable, Any, Optional
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth, GuardianDecision
from layer3_regime.classifier import Regime


class ExecutionRefusalPacketException(Exception):
    """Raised when the Execution Gate physically inhibits outbound TCP/UDP order packet transmission."""
    def __init__(self, reason: str, metrics: dict[str, float] | None = None) -> None:
        self.reason = reason
        self.metrics = metrics or {}
        super().__init__(f"TCP Network Order Packet Inhibited by Execution Gate: {reason}")


class ExecutionGate:
    """
    Hardware Execution Control Gate.
    Couples Meta-Cognitive Guardian self-awareness hull (M_t) to order submission callbacks (send_fn).
    """
    def __init__(self, guardian: MetaCognitiveGuardian | None = None) -> None:
        self.guardian = guardian or MetaCognitiveGuardian()

    def inspect_and_dispatch(
        self,
        send_fn: Callable[..., Any],
        strategy_id: str,
        feed_health: MarketFeedHealth,
        conformal_radius: float,
        regime: Regime,
        *args: Any,
        epistemic_uncertainty: float = 0.0,
        vol_expansion_detected: Optional[bool] = None,
        **kwargs: Any
    ) -> Any:
        """
        Inspects decision safety before writing to the network wire.
        If approved == False, raises ExecutionRefusalPacketException and suppresses send_fn.
        """
        decision: GuardianDecision = self.guardian.inspect_decision(
            strategy_id=strategy_id,
            feed_health=feed_health,
            conformal_radius=conformal_radius,
            regime=regime,
            epistemic_uncertainty=epistemic_uncertainty,
            vol_expansion_detected=vol_expansion_detected
        )

        if not decision.approved:
            reason = decision.refusal_reason or "UNKNOWN_GUARDIAN_REFUSAL"
            raise ExecutionRefusalPacketException(reason=reason, metrics=decision.metrics)

        # Dispatch outbound network packet via execution callback
        return send_fn(*args, **kwargs)
