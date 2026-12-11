"""
Layer 2 — Meta-Cognitive Invalidation Guardian (Module C)
Implementation of the Meta-Cognitive Vector Evaluator for real-time trade refusal and signal invalidation.

Evaluates a composite vector hull M_t assessing:
1. Feed Sanity (S_feed): Stale data, tick latency, bid-ask spread spikes.
2. Calibration Drift (S_drift): Conformal prediction interval expansion and historical error drift.
3. Regime Fit (S_regime): Market volatility transition chaos.

If composite score M_t falls below threshold or conformal interval radius exceeds max allowable risk,
the Guardian inhibits automated signal execution (Refusal Mode).
"""
import math
from dataclasses import dataclass, field
from typing import Optional, Dict
from layer3_regime.classifier import Regime


@dataclass
class MarketFeedHealth:
    """Attributes measuring incoming broker market feed health."""
    latency_ms: float
    bid_ask_spread: float
    normal_spread_baseline: float
    is_stale: bool = False


@dataclass
class GuardianDecision:
    """Output decision of the Meta-Cognitive Guardian."""
    approved: bool
    composite_score: float
    refusal_reason: Optional[str] = None
    metrics: Dict[str, float] = field(default_factory=dict)


class MetaCognitiveGuardian:
    """
    Meta-Cognitive Invalidation Guardian: Evaluates system self-awareness vector M_t
    to prevent trade dispatch under corrupted feed data, calibration drift, or regime panic.
    """
    def __init__(
        self,
        min_composite_score: float = 0.65,
        max_conformal_radius: float = 0.02,
        max_epistemic_uncertainty: float = 0.50,
        max_conformal_radius_atr: Optional[float] = None
    ) -> None:
        self.min_composite_score = min_composite_score
        # Radius ceiling in PRICE-RELATIVE units (fraction of price). Used when
        # no volatility normaliser is configured.
        self.max_conformal_radius = max_conformal_radius
        # Radius ceiling in ATR units. Setting it switches this guardian to the
        # volatility-normalised unit: the interval is judged against the
        # instrument's current ATR instead of a fixed percentage of price, so
        # the same ceiling means the same thing in a quiet tape and in a shock.
        # Exactly one unit is ever active, and the active ceiling is the one
        # matching it -- never a fixed percentage silently compared to an ATR
        # ratio (the B4 class of bug).
        if max_conformal_radius_atr is not None and max_conformal_radius_atr <= 0.0:
            raise ValueError("max_conformal_radius_atr must be > 0 when set")
        self.max_conformal_radius_atr = max_conformal_radius_atr
        self.max_epistemic_uncertainty = max_epistemic_uncertainty

    @property
    def radius_unit(self) -> str:
        """Unit of the ACTIVE radius ceiling: 'relative' or 'atr'."""
        return "atr" if self.max_conformal_radius_atr is not None else "relative"

    def evaluate_feed_sanity(self, feed: MarketFeedHealth) -> float:
        """Computes feed sanity score S_feed in [0.0, 1.0]."""
        if feed.is_stale or feed.latency_ms > 2000.0:  # Latency > 2s
            return 0.0
        
        spread_ratio = feed.bid_ask_spread / max(1e-6, feed.normal_spread_baseline)
        if spread_ratio > 3.0:  # Spread 3x normal baseline
            return max(0.1, 1.0 - (spread_ratio - 1.0) * 0.3)
            
        return max(0.0, 1.0 - (feed.latency_ms / 2000.0) * 0.3)

    def evaluate_calibration_drift(self, conformal_radius: float,
                                   brier_score: Optional[float] = None,
                                   radius_ceiling: Optional[float] = None) -> float:
        """Computes calibration health score S_drift in [0.0, 1.0].

        `conformal_radius` must already be in the ACTIVE unit (relative or ATR)
        and `radius_ceiling` must be the matching ceiling; when omitted the
        price-relative ceiling is assumed, which keeps the historical signature
        meaningful for direct callers.
        """
        ceiling = self.max_conformal_radius if radius_ceiling is None else radius_ceiling
        if conformal_radius > ceiling:
            return 0.1  # Significant interval expansion / high risk

        radius_ratio = conformal_radius / max(ceiling, 1e-12)
        score = 1.0 - radius_ratio * 0.5

        if brier_score is not None:
            # Penalize high Brier score (poor calibration). This is the
            # self-audit signal: stated confidence that does not match realised
            # outcomes must reduce how much the system trusts its own output.
            score -= min(0.3, max(0.0, float(brier_score)))

        return max(0.0, score)

    def evaluate_regime_fit(self, regime: Regime, regime_entropy: float) -> float:
        """Computes regime stability score S_regime in [0.0, 1.0]."""
        if regime == Regime.HIGH_VOLATILITY and regime_entropy > 0.7:
            return 0.3  # Severe chaotic transition
        elif regime == Regime.HIGH_VOLATILITY:
            return 0.5
        elif regime == Regime.TRENDING:
            return 0.95
        return 0.85

    def inspect_decision(
        self,
        strategy_id: str,
        feed_health: MarketFeedHealth,
        conformal_radius: float,
        regime: Regime,
        regime_entropy: float = 0.2,
        brier_score: Optional[float] = None,
        epistemic_uncertainty: float = 0.0,
        vol_expansion_detected: Optional[bool] = None,
        volatility_ratio: Optional[float] = None
    ) -> GuardianDecision:
        """Evaluate the self-awareness vector and return a gate decision.

        `conformal_radius` is always a PRICE-RELATIVE radius (q / price).
        When this guardian has `max_conformal_radius_atr` set, `volatility_ratio`
        (ATR / price) is required and the radius is converted to ATR units so it
        is judged against the instrument's current volatility rather than a
        fixed percentage of price.
        """
        if self.max_conformal_radius_atr is not None:
            if volatility_ratio is None or volatility_ratio <= 0.0:
                # No ATR yet (warm-up) or a malformed scale. Fail CLOSED rather
                # than fall back to the price-relative test: comparing a
                # relative radius against an ATR ceiling is the E9/B4 defect.
                return GuardianDecision(
                    approved=False, composite_score=0.0,
                    refusal_reason="RADIUS_SCALE_UNAVAILABLE",
                    metrics={"radius_unit": self.radius_unit,
                             "radius_ceiling": self.max_conformal_radius_atr,
                             "conformal_radius": conformal_radius,
                             "volatility_ratio": volatility_ratio})
            radius_units = conformal_radius / max(float(volatility_ratio), 1e-12)
            radius_ceiling = self.max_conformal_radius_atr
        else:
            radius_units = conformal_radius
            radius_ceiling = self.max_conformal_radius

        s_feed = self.evaluate_feed_sanity(feed_health)
        s_drift = self.evaluate_calibration_drift(
            radius_units, brier_score, radius_ceiling=radius_ceiling)
        s_regime = self.evaluate_regime_fit(regime, regime_entropy)
        
        # Penalize regime health if EDL model exhibits high epistemic uncertainty u
        if epistemic_uncertainty > 0.0:
            s_regime = max(0.0, s_regime - epistemic_uncertainty * 0.4)

        # Compute Non-Linear Convex Vector Hull distance from nominal safety origin (1,1,1)
        # M_t = 1 - sqrt( 0.4 * (1 - S_feed)^2 + 0.4 * (1 - S_drift)^2 + 0.2 * (1 - S_regime)^2 )
        dist_sq = 0.4 * ((1.0 - s_feed) ** 2) + 0.4 * ((1.0 - s_drift) ** 2) + 0.2 * ((1.0 - s_regime) ** 2)
        m_t = max(0.0, 1.0 - math.sqrt(dist_sq))
        metrics = {
            "s_feed": s_feed,
            "s_drift": s_drift,
            "s_regime": s_regime,
            "epistemic_uncertainty_u": epistemic_uncertainty,
            "vector_hull_distance": math.sqrt(dist_sq),
            "m_t": m_t,
            "conformal_radius": conformal_radius,
            "radius_units": radius_units,
            "radius_ceiling": radius_ceiling,
            "radius_unit": self.radius_unit,
            "volatility_ratio": volatility_ratio,
            "brier_score": brier_score,
            "vol_expansion_detected": vol_expansion_detected
        }

        # Hard Invalidation Rules
        if feed_health.is_stale:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="STALE_MARKET_FEED", metrics=metrics)

        if radius_units > radius_ceiling:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="CONFORMAL_RADIUS_EXCEEDED", metrics=metrics)

        if epistemic_uncertainty > self.max_epistemic_uncertainty:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="HIGH_EPISTEMIC_UNCERTAINTY", metrics=metrics)

        if vol_expansion_detected is False:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="LOW_VOLATILITY_EXPANSION", metrics=metrics)

        if m_t < self.min_composite_score:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="META_COGNITIVE_SCORE_TOO_LOW", metrics=metrics)

        return GuardianDecision(approved=True, composite_score=m_t, metrics=metrics)
