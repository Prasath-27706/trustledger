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
        max_epistemic_uncertainty: float = 0.50
    ) -> None:
        self.min_composite_score = min_composite_score
        self.max_conformal_radius = max_conformal_radius  # Maximum allowable risk interval radius
        self.max_epistemic_uncertainty = max_epistemic_uncertainty

    def evaluate_feed_sanity(self, feed: MarketFeedHealth) -> float:
        """Computes feed sanity score S_feed in [0.0, 1.0]."""
        if feed.is_stale or feed.latency_ms > 2000.0:  # Latency > 2s
            return 0.0
        
        spread_ratio = feed.bid_ask_spread / max(1e-6, feed.normal_spread_baseline)
        if spread_ratio > 3.0:  # Spread 3x normal baseline
            return max(0.1, 1.0 - (spread_ratio - 1.0) * 0.3)
            
        return max(0.0, 1.0 - (feed.latency_ms / 2000.0) * 0.3)

    def evaluate_calibration_drift(self, conformal_radius: float, brier_score: Optional[float] = None) -> float:
        """Computes calibration health score S_drift in [0.0, 1.0]."""
        if conformal_radius > self.max_conformal_radius:
            return 0.1  # Significant interval expansion / high risk
            
        radius_ratio = conformal_radius / self.max_conformal_radius
        score = 1.0 - radius_ratio * 0.5
        
        if brier_score is not None:
            # Penalize high Brier score (poor calibration)
            score -= min(0.3, brier_score)
            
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
        vol_expansion_detected: Optional[bool] = None
    ) -> GuardianDecision:
        s_feed = self.evaluate_feed_sanity(feed_health)
        s_drift = self.evaluate_calibration_drift(conformal_radius, brier_score)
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
            "vol_expansion_detected": vol_expansion_detected
        }

        # Hard Invalidation Rules
        if feed_health.is_stale:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="STALE_MARKET_FEED", metrics=metrics)

        if conformal_radius > self.max_conformal_radius:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="CONFORMAL_RADIUS_EXCEEDED", metrics=metrics)

        if epistemic_uncertainty > self.max_epistemic_uncertainty:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="HIGH_EPISTEMIC_UNCERTAINTY", metrics=metrics)

        if vol_expansion_detected is False:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="LOW_VOLATILITY_EXPANSION", metrics=metrics)

        if m_t < self.min_composite_score:
            return GuardianDecision(approved=False, composite_score=m_t, refusal_reason="META_COGNITIVE_SCORE_TOO_LOW", metrics=metrics)

        return GuardianDecision(approved=True, composite_score=m_t, metrics=metrics)
