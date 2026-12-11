"""
Layer 3 — Regime-Aware Evidential Entropy Conflict Resolver (R-EECR)
Implementation of Invention B (R-EECR) for Dempster-Shafer Evidence Fusion under Market Regime Shifts.

Resolves Zadeh's Paradox (evidence conflict explosion) by dynamically calculating conflict entropy
K_t across heterogeneous signals and redistributing conflicting mass to unallocated uncertainty frame Theta
conditioned on regime transition entropy H(R_t).
"""
import itertools
import math
from dataclasses import dataclass, field
from typing import Dict, List, Set, Optional, Tuple
from layer3_regime.classifier import Regime


@dataclass
class BeliefMassFunction:
    """
    Represents Dempster-Shafer basic probability assignment (BPA) mass function m(A).
    Frame of discernment Theta = {'UP', 'DOWN', 'THETA'}.
    'THETA' represents the uncommitted uncertainty / refusal frame.
    """
    source_id: str
    masses: Dict[str, float] = field(default_factory=dict)

    def normalize(self) -> None:
        total = sum(self.masses.values())
        if total > 0:
            for k in self.masses:
                self.masses[k] /= total


@dataclass
class FusedEvidenceOutcome:
    """Outcome of R-EECR evidence fusion."""
    fused_masses: Dict[str, float]
    conflict_k: float
    discount_factor: float
    regime_entropy: float
    refusal_mass: float  # Mass allocated to full uncertainty frame THETA


class RegimeConflictResolver:
    """
    R-EECR Engine: Combines Dempster-Shafer evidence functions with regime-conditioned entropy discounting.
    """
    def __init__(self, beta: float = 1.0) -> None:
        self.beta = beta  # Conflict sensitivity parameter

    def compute_regime_entropy(self, regime: Regime) -> float:
        """Regime entropy prior H(R_t) in [0, 1], keyed on the regime label.

        This is a COARSE PRIOR, not a measurement: three values for three
        states. It exists only for callers that cannot supply H themselves.

        The previous implementation ignored `regime` whenever mass functions
        were passed and instead used the Shannon entropy of the POOLED source
        masses. That was wrong twice over: (a) it is not a regime quantity, and
        (b) it made the discount depend on how many sources were fused and on
        their contents, so adding a vacuous THETA=1 source (which Dempster's
        rule must ignore) changed the fused masses through the discount. The
        real mechanism is the caller-supplied H: the chain measures the entropy
        of its recent regime labels and passes it to `resolve_fusion`.
        """
        regime_entropy_map = {
            Regime.TRENDING: 0.2,
            Regime.RANGING: 0.4,
            Regime.HIGH_VOLATILITY: 0.8
        }
        return regime_entropy_map.get(regime, 0.5)

    # ------------------------------------------------------------------
    # Dempster combination
    # ------------------------------------------------------------------
    @staticmethod
    def _normalised_items(mf: BeliefMassFunction) -> List[Tuple[str, float]]:
        """(hypothesis, mass) pairs with positive mass, renormalised to 1.

        A source that carries no usable mass is vacuous (THETA = 1): it must
        leave the fusion unchanged, which is exactly what Dempster's rule says
        a vacuous belief function does.
        """
        items = [(str(h), float(m))
                 for h, m in (mf.masses or {}).items() if float(m) > 0.0]
        total = sum(m for _, m in items)
        if total <= 0.0:
            return [("THETA", 1.0)]
        return [(h, m / total) for h, m in items]

    @classmethod
    def _combine(cls, mass_functions: List[BeliefMassFunction]) -> Tuple[Dict[str, float], float]:
        """Exhaustive Dempster product over the {UP, DOWN, THETA} frame.

        Enumerating the product (at most 3^n combinations, n = 3 in the chain)
        is exact and order-free. The previous pairwise loop renormalised AND
        discounted after every intermediate pairing, so permuting the same
        sources produced different fused masses, and the `conflict_k` it
        returned was only the LAST pair's conflict instead of the fusion's.

        THETA is the frame itself, so its intersection with any hypothesis is
        that hypothesis; only singleton-vs-singleton disagreement contributes
        to the conflict mass K.
        """
        combined: Dict[str, float] = {}
        conflict_k = 0.0
        for combo in itertools.product(*(cls._normalised_items(mf)
                                         for mf in mass_functions)):
            mass = 1.0
            for _, m in combo:
                mass *= m
            directional = {h for h, _ in combo if h != "THETA"}
            if len(directional) > 1:
                conflict_k += mass
            elif directional:
                (hyp,) = directional
                combined[hyp] = combined.get(hyp, 0.0) + mass
            else:
                combined["THETA"] = combined.get("THETA", 0.0) + mass
        return combined, min(1.0, conflict_k)

    def _resolve_entropy(self, regime: Regime, measured: Optional[float]) -> float:
        """Measured regime entropy when supplied, else the coarse regime prior."""
        if measured is not None:
            return min(1.0, max(0.0, float(measured)))
        return min(1.0, max(0.0, self.compute_regime_entropy(regime)))

    def resolve_fusion(self, mass_functions: List[BeliefMassFunction], regime: Regime,
                       regime_entropy: Optional[float] = None) -> FusedEvidenceOutcome:
        """Fuse m_1 .. m_n with Dempster's rule, then apply the R-EECR discount.

        The combination is performed once, over all sources at once (see
        `_combine`), so the result does not depend on the order of
        `mass_functions` and `conflict_k` is the total conflict mass. The
        discount lambda = exp(-beta * K / (1 - H)) is applied ONCE to the
        normalised directional masses; the residual (including 1 - lambda) is
        allocated to the refusal frame THETA.

        `regime_entropy` may carry a measured H(R_t) (e.g. the chain's empirical
        regime-label entropy). When omitted, the pooled-evidence dispersion is
        used as the proxy described in `compute_regime_entropy`.
        """
        if not mass_functions:
            return FusedEvidenceOutcome(
                fused_masses={"THETA": 1.0},
                conflict_k=0.0,
                discount_factor=1.0,
                regime_entropy=0.0,
                refusal_mass=1.0
            )

        if len(mass_functions) == 1:
            return FusedEvidenceOutcome(
                fused_masses=dict(mass_functions[0].masses),
                conflict_k=0.0,
                discount_factor=1.0,
                regime_entropy=self._resolve_entropy(regime, regime_entropy),
                refusal_mass=mass_functions[0].masses.get("THETA", 0.0)
            )

        combined_m, k_conflict = self._combine(mass_functions)

        # R-EECR discount factor lambda_t = exp(-beta * K_t / (1 - H(R_t))).
        # The 0.05 floor caps H at 0.95 so the denominator never collapses; it
        # is a documented clamp, not a second tuning knob.
        h_regime = self._resolve_entropy(regime, regime_entropy)
        entropy_denom = max(0.05, 1.0 - h_regime)
        discount_factor = math.exp(-self.beta * k_conflict / entropy_denom)

        final_m: Dict[str, float] = {}
        norm_factor = 1.0 - k_conflict
        if norm_factor > 1e-6:
            for hyp, mass in combined_m.items():
                if hyp != "THETA":
                    final_m[hyp] = (mass / norm_factor) * discount_factor
            # Residual (propagated ignorance + discount) goes to THETA.
            final_m["THETA"] = max(0.0, 1.0 - sum(final_m.values()))
        else:
            # Total conflict: nothing survives normalisation.
            final_m = {"THETA": 1.0}

        return FusedEvidenceOutcome(
            fused_masses=final_m,
            conflict_k=k_conflict,
            discount_factor=discount_factor,
            regime_entropy=h_regime,
            refusal_mass=final_m.get("THETA", 0.0)
        )
