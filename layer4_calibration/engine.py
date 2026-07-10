"""
Layer 4 — Calibration Engine
SRS refs: FR-5, FR-6, FR-11 (journal integration)
Capstone report: Section 5 (Layer 4), Section 8.1 (Beta-Bernoulli updating,
Kelly sizing, calibration self-audit)

Maintains a live, per-strategy, per-regime trust score using Beta-Bernoulli
conjugate updating, converts it to a position size via fractional Kelly,
and self-audits whether stated confidence corresponds to observed outcomes
(Brier score / reliability tracking).

Discretionary trades (Layer 7 journal) are treated as just another
strategy_id ("discretionary:<trader>") — no special-casing needed, which is
the whole point of the Section 5.7 design decision.
"""
from dataclasses import dataclass, field
from collections import defaultdict
from layer3_regime.classifier import Regime


@dataclass
class BetaTrustState:
    """Beta(alpha, beta) posterior over 'this signal is correct'.
    Starts at Beta(1,1) — uniform prior, i.e. no assumption of skill."""
    alpha: float = 1.0
    beta: float = 1.0

    def update(self, won: bool) -> None:
        if won:
            self.alpha += 1
        else:
            self.beta += 1

    def mean(self) -> float:
        return self.alpha / (self.alpha + self.beta)

    def conservative_estimate(self, z: float = 1.0) -> float:
        """
        Lower-confidence-bound estimate rather than the raw mean, so a
        strategy with only a handful of trades can't claim a large trust
        score purely from noise. TODO: replace this rough approximation
        with a proper Beta quantile (scipy.stats.beta.ppf).
        """
        n = self.alpha + self.beta
        mean = self.mean()
        return max(0.0, mean - z / (n ** 0.5))


@dataclass
class CalibrationRecord:
    """One (stated confidence, actual outcome) pair, for self-auditing."""
    stated_confidence: float
    outcome: bool


class CalibrationEngine:
    def __init__(self):
        # keyed by (strategy_id, regime)
        self._trust: dict[tuple[str, Regime], BetaTrustState] = defaultdict(BetaTrustState)
        self._calibration_history: dict[tuple[str, Regime], list[CalibrationRecord]] = defaultdict(list)

    def get_trust_score(self, strategy_id: str, regime: Regime) -> float:
        return self._trust[(strategy_id, regime)].conservative_estimate()

    def record_outcome(self, strategy_id: str, regime: Regime, stated_confidence: float, won: bool) -> None:
        key = (strategy_id, regime)
        self._trust[key].update(won)
        self._calibration_history[key].append(CalibrationRecord(stated_confidence, won))

    def brier_score(self, strategy_id: str, regime: Regime) -> float | None:
        """
        Self-audit: is a stated 70% confidence actually right ~70% of the
        time? Lower is better; 0 is perfect calibration. Returns None if
        not enough history yet. This is the number that goes in the
        dissertation (SRS Section 8.2).
        """
        history = self._calibration_history.get((strategy_id, regime), [])
        if len(history) < 10:
            return None
        return sum((r.stated_confidence - (1.0 if r.outcome else 0.0)) ** 2 for r in history) / len(history)

    def fractional_kelly_size(self, strategy_id: str, regime: Regime, win_loss_ratio: float, fraction: float = 0.5) -> float:
        """
        Converts trust score into a position size using fractional Kelly.
        win_loss_ratio: average win size / average loss size (from Layer 7
        journal history for this strategy_id).
        fraction: 0.5 = half-Kelly (standard practice — raw Kelly is too
        aggressive for non-stationary markets, per capstone report Section 8.1).
        """
        p = self.get_trust_score(strategy_id, regime)
        q = 1 - p
        b = win_loss_ratio
        if b <= 0:
            return 0.0
        raw_kelly = (b * p - q) / b
        return max(0.0, raw_kelly * fraction)
