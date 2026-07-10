"""
Layer 3 — Regime Classifier
SRS refs: FR-4

HMM/clustering-based trending / ranging / high-volatility classification.
Kept deliberately simple here (a placeholder rule) — replace the `classify`
body with a real HMM (hmmlearn) or clustering model trained on ATR/ADX/
realised-volatility features, per capstone report Section 8.1.
"""
from dataclasses import dataclass
from enum import Enum


class Regime(str, Enum):
    TRENDING = "trending"
    RANGING = "ranging"
    HIGH_VOLATILITY = "high_volatility"


@dataclass
class RegimeFeatures:
    atr: float
    adx: float
    realised_volatility: float


class RegimeClassifier:
    """
    TODO (Month 6, per SRS Section 9 timeline): replace this placeholder
    with a trained HMM or clustering model. Definition of Done (SRS
    Section 10): regime labels visibly change at points a human would
    agree are real regime shifts on historical data — spot-check, don't
    just trust the numbers.
    """

    def classify(self, features: RegimeFeatures) -> Regime:
        if features.realised_volatility > 0.02:      # placeholder threshold
            return Regime.HIGH_VOLATILITY
        if features.adx > 25:                          # placeholder threshold
            return Regime.TRENDING
        return Regime.RANGING
