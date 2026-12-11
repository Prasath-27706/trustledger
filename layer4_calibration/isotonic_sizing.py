"""Walk-forward isotonic sizing for an uncertainty signal.

The deployed sizing rules are fixed cuts on the EDL epistemic uncertainty u
(0.5x above 0.38, 0.25/1.5x below 0.25). Those numbers are neither calibrated nor
walk-forward validated: measured on 1,895 XAUUSD entries, u spans 0.19-0.43, so the
0.60 veto never fires and the 1.5x rung is reached 3 times, while 72% of trades sit
on the 0.5x rung (docs/EXPERIMENTS_E1_E4.md, E3).

This module replaces the cuts with a fitted map from the signal to P(loss):

    score --isotonic (PAVA), fitted only on outcomes strictly in the past--> P(loss)

and sizes from the trailing terciles of that probability, optionally refusing the
worst fraction. Isotonic regression is the right shape here because the only
assumption it needs is "a higher u should not mean a lower loss probability"; it
needs no link function and cannot produce non-monotone sizing.

Contract:
  * observe(score, loss) must be called once per settled outcome, in time order.
  * probability(score) returns None until `min_samples` outcomes exist, so callers
    fall back to their previous sizing rather than acting on an empty fit.
  * Nothing here reads a future outcome: every fit for time t uses only the
    observations passed before it, and refits are periodic (not per call) purely
    for cost.
"""
from __future__ import annotations

from bisect import bisect_right
from typing import List, Optional, Sequence, Tuple

# Trailing probability window for terciles / refusal cuts. Bounded so a long
# session does not resort an unbounded list on every decision.
_PROB_WINDOW = 2000

DEFAULT_MIN_SAMPLES = 300
DEFAULT_REFIT_EVERY = 25
DEFAULT_LADDER = (0.5, 1.0, 1.5)
DEFAULT_TERCILES = (1.0 / 3.0, 2.0 / 3.0)


def fit_isotonic(scores: Sequence[float], losses: Sequence[float]) -> Tuple[List[float], List[float]]:
    """Pool-adjacent-violators. Returns (knot_scores, fitted_probability) with
    fitted_probability non-decreasing in knot_scores."""
    if len(scores) != len(losses):
        raise ValueError("scores and losses must be aligned")
    if not scores:
        return [], []
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    xs = [float(scores[i]) for i in order]
    ys = [float(losses[i]) for i in order]

    # Each block carries (weighted_sum, weight, count); merge while the previous
    # block mean exceeds the current one (violation of monotonicity).
    sums: List[float] = []
    weights: List[float] = []
    counts: List[int] = []
    for y in ys:
        sums.append(y)
        weights.append(1.0)
        counts.append(1)
        while len(sums) > 1 and sums[-2] / weights[-2] > sums[-1] / weights[-1]:
            s = sums.pop()
            w = weights.pop()
            c = counts.pop()
            sums[-1] += s
            weights[-1] += w
            counts[-1] += c

    knots: List[float] = []
    fitted: List[float] = []
    pos = 0
    for s, w, c in zip(sums, weights, counts):
        block = xs[pos:pos + c]
        knots.append(sum(block) / len(block))
        fitted.append(s / w)
        pos += c
    return knots, fitted


def predict_isotonic(knots: Sequence[float], fitted: Sequence[float], score: float) -> float:
    """Step-function interpolation: the fitted value of the block containing score."""
    if not knots:
        return 0.0
    idx = bisect_right(list(knots), float(score)) - 1
    idx = max(0, min(idx, len(fitted) - 1))
    return float(fitted[idx])


class WalkForwardIsotonicSizer:
    """Signal -> P(loss) -> size multiplier, fitted strictly on past outcomes."""

    def __init__(
        self,
        min_samples: int = DEFAULT_MIN_SAMPLES,
        refit_every: int = DEFAULT_REFIT_EVERY,
        ladder: Sequence[float] = DEFAULT_LADDER,
        terciles: Sequence[float] = DEFAULT_TERCILES,
        refuse_quantile: Optional[float] = None,
        min_prob_spread: float = 0.05,
    ) -> None:
        if len(ladder) != 3:
            raise ValueError("ladder must be three multipliers (low, nominal, high)")
        if len(terciles) != 2:
            raise ValueError("terciles must be two cut points")
        self.min_samples = int(min_samples)
        self.refit_every = max(1, int(refit_every))
        self.ladder = tuple(float(x) for x in ladder)
        self.terciles = tuple(float(x) for x in terciles)
        self.refuse_quantile = refuse_quantile
        # Isotonic regression always returns a monotone staircase, even when the
        # signal carries no information: on pure noise it still puts ~25% of scores
        # on an extreme 0.0 block. Sizing from that manufactures leverage out of
        # nothing, so the ladder only engages when the calibrated P(loss) actually
        # separates outcomes (p90 - p10 of the trailing distribution).
        self.min_prob_spread = float(min_prob_spread)

        self._scores: List[float] = []
        self._losses: List[float] = []
        self._knots: List[float] = []
        self._fitted: List[float] = []
        self._probs: List[float] = []
        self._since_refit = 0

    # ------------------------------------------------------------------
    @property
    def samples(self) -> int:
        return len(self._scores)

    def ready(self) -> bool:
        return len(self._knots) > 0

    def observe(self, score: float, loss: bool) -> None:
        """Record a settled outcome. Call in time order, once per outcome.

        The calibrated probability of this outcome is captured from the CURRENT
        (pre-update) map, so the trailing distribution used for terciles and
        refusal is strictly out-of-sample. It also means the distribution grows
        with settled outcomes rather than with decision calls.
        """
        p = self.probability(score)
        if p is not None:
            self._probs.append(p)
            if len(self._probs) > _PROB_WINDOW:
                del self._probs[:-_PROB_WINDOW]
        self._scores.append(float(score))
        self._losses.append(1.0 if loss else 0.0)
        self._since_refit += 1
        if len(self._scores) >= self.min_samples and self._since_refit >= self.refit_every:
            self._refit()

    def _refit(self) -> None:
        self._knots, self._fitted = fit_isotonic(self._scores, self._losses)
        self._since_refit = 0

    def probability(self, score: float) -> Optional[float]:
        """Calibrated P(loss) for `score`, or None before the fit is available."""
        if not self._knots:
            return None
        return predict_isotonic(self._knots, self._fitted, score)

    def _trailing_cuts(self) -> Optional[Tuple[float, float]]:
        if len(self._probs) < self.min_samples:
            return None
        ordered = sorted(self._probs)
        n = len(ordered)
        spread = ordered[min(n - 1, int(0.90 * n))] - ordered[min(n - 1, int(0.10 * n))]
        if spread < self.min_prob_spread:
            return None
        lo = ordered[min(n - 1, max(0, int(self.terciles[0] * n)))]
        hi = ordered[min(n - 1, max(0, int(self.terciles[1] * n)))]
        return lo, hi

    def size_scale(self, score: float) -> float:
        """Size multiplier from the trailing terciles of calibrated P(loss).

        Falls back to the nominal rung until the sizer is ready: acting on an
        unfitted map would be arbitrary leverage, which is what the fixed cuts did.
        """
        p = self.probability(score)
        if p is None:
            return self.ladder[1]
        cuts = self._trailing_cuts()
        if cuts is None:
            return self.ladder[1]
        lo, hi = cuts
        # Strict comparisons on purpose: when the map is flat every probability is
        # tied with the cut points, and a `>=` test would put the whole book on the
        # low rung. Ties therefore resolve to nominal size (and to no refusal).
        if p > hi:
            return self.ladder[0]
        if p < lo:
            return self.ladder[2]
        return self.ladder[1]

    def should_refuse(self, score: float) -> bool:
        """True when the calibrated P(loss) is above the trailing refusal quantile."""
        if self.refuse_quantile is None or self._trailing_cuts() is None:
            return False
        p = self.probability(score)
        if p is None:
            return False
        ordered = sorted(self._probs)
        cut = ordered[min(len(ordered) - 1, max(0, int(self.refuse_quantile * len(ordered))))]
        return p > cut
