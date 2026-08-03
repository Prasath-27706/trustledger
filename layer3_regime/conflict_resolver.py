"""
Layer 3 — Regime-Aware Evidential Entropy Conflict Resolver (R-EECR)
Implementation of Invention B (R-EECR) for Dempster-Shafer Evidence Fusion under Market Regime Shifts.

Resolves Zadeh's Paradox (evidence conflict explosion) by dynamically calculating conflict entropy
K_t across heterogeneous signals and redistributing conflicting mass to unallocated uncertainty frame Theta
conditioned on regime transition entropy H(R_t).
"""
import math
from dataclasses import dataclass, field
from typing import Dict, List, Set, Optional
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

    def compute_regime_entropy(self, regime: Regime, mass_functions: Optional[List[BeliefMassFunction]] = None) -> float:
        """
        Computes dynamic Shannon Information Entropy H(R_t) = -sum(p_i * log2(p_i))
        over empirical evidence mass distributions and regime state transitions.
        """
        if mass_functions and len(mass_functions) > 0:
            # Calculate dynamic Shannon entropy across hypothesis mass distributions
            probs: Dict[str, float] = {}
            for mf in mass_functions:
                for hyp, mass in mf.masses.items():
                    probs[hyp] = probs.get(hyp, 0.0) + mass
            
            total = sum(probs.values())
            if total > 0:
                entropy = 0.0
                for mass in probs.values():
                    p = mass / total
                    if p > 1e-6:
                        entropy -= p * math.log2(p)
                # Normalize entropy to [0.0, 1.0] by log2(3) for 3-hypothesis frame
                norm_entropy = min(1.0, entropy / math.log2(3.0))
                return norm_entropy

        regime_entropy_map = {
            Regime.TRENDING: 0.2,
            Regime.RANGING: 0.4,
            Regime.HIGH_VOLATILITY: 0.8
        }
        return regime_entropy_map.get(regime, 0.5)

    def resolve_fusion(self, mass_functions: List[BeliefMassFunction], regime: Regime) -> FusedEvidenceOutcome:
        """
        Fuses multiple belief mass functions m_1, m_2, ..., m_n using Dempster's rule
        modified by regime-aware entropy discounting lambda_t.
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
                regime_entropy=self.compute_regime_entropy(regime),
                refusal_mass=mass_functions[0].masses.get("THETA", 0.0)
            )

        current_m = dict(mass_functions[0].masses)

        for next_mf in mass_functions[1:]:
            next_m = next_mf.masses
            combined_m: Dict[str, float] = {}
            k_conflict = 0.0

            # Compute intersections for Dempster combination
            for hyp1, m1 in current_m.items():
                for hyp2, m2 in next_m.items():
                    if hyp1 == hyp2:
                        combined_m[hyp1] = combined_m.get(hyp1, 0.0) + m1 * m2
                    elif hyp1 == "THETA":
                        combined_m[hyp2] = combined_m.get(hyp2, 0.0) + m1 * m2
                    elif hyp2 == "THETA":
                        combined_m[hyp1] = combined_m.get(hyp1, 0.0) + m1 * m2
                    else:
                        # Contradictory hypotheses (e.g. UP vs DOWN)
                        k_conflict += m1 * m2

            # Compute R-EECR discount factor lambda_t = exp(-beta * K_t / (1 - H(R_t)))
            h_regime = self.compute_regime_entropy(regime, mass_functions)
            entropy_denom = max(0.05, 1.0 - h_regime)
            discount_factor = math.exp(-self.beta * k_conflict / entropy_denom)

            # Apply discount factor: scale informative hypothesis masses and transfer remaining to THETA
            final_m: Dict[str, float] = {}
            if 1.0 - k_conflict > 1e-6:
                norm_factor = 1.0 - k_conflict
                for hyp, mass in combined_m.items():
                    if hyp != "THETA":
                        final_m[hyp] = (mass / norm_factor) * discount_factor
                
                # Allocate residual mass to uncertainty frame THETA
                assigned_mass = sum(final_m.values())
                final_m["THETA"] = max(0.0, 1.0 - assigned_mass)
            else:
                final_m = {"THETA": 1.0}

            current_m = final_m

        refusal_m = current_m.get("THETA", 0.0)
        return FusedEvidenceOutcome(
            fused_masses=current_m,
            conflict_k=k_conflict,
            discount_factor=discount_factor,
            regime_entropy=h_regime,
            refusal_mass=refusal_m
        )
