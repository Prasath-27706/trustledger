"""
Layer 6 — CCDRR Reconciliation Engine
*** THIS MODULE IS THE PATENT CLAIM. Read Appendix A of the capstone report
    (Claims 1-5) before modifying this file. Every method below is named
    to match a specific claim; keep that traceability intact. ***

SRS refs: FR-7, FR-8; capstone report Section 6.1 (mechanism, steps 1-6)

Two-phase reservation/commit protocol:
  Phase 1 (Propose)  -> each AccountAgent validates locally, independently
  Correlation netting -> adjust for related exposure across accounts
  Phase 2 (Commit)   -> resolve conflicts by priority rule, write ledger
  Stale-state recovery -> re-run Phase 1 for ONLY the affected account
"""
from dataclasses import dataclass, field
from enum import Enum
import math

from layer5_accounts.account_agent import AccountAgent
from layer4_calibration.engine import CalibrationEngine
from layer3_regime.classifier import Regime
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth, GuardianDecision
from layer3_regime.conflict_resolver import RegimeConflictResolver, BeliefMassFunction


class ReservationStatus(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    PARTIAL = "partial"


@dataclass
class RiskClaim:
    strategy_id: str
    account_id: str
    instrument: str
    proposed_fraction: float   # fraction of that account's risk budget requested


@dataclass
class ReservationResponse:
    claim: RiskClaim
    status: ReservationStatus
    reason: str
    account_version_seen: int   # for stale-state detection


@dataclass
class LedgerEntry:
    claims: list[RiskClaim]
    responses: list[ReservationResponse]
    final_allocation: dict[str, float]   # account_id -> committed fraction
    note: str = ""


class CCDRREngine:
    """
    Claim 1 (independent): see propose_and_commit() — implements the full
    receive-state -> compute-trust -> propose -> validate -> resolve ->
    commit sequence in one method for clarity; a production implementation
    should likely split these into separate pipeline stages.

    Claim 2 (correlation netting): see _apply_correlation_netting()
    Claim 3 (stale-state recovery): see _detect_stale and the re-propose loop
    Claim 5 (hard constraint override): see _resolve_conflicts() priority rule
    """

    def __init__(
        self,
        calibration_engine: CalibrationEngine,
        guardian: MetaCognitiveGuardian | None = None,
        conflict_resolver: RegimeConflictResolver | None = None,
        correlation_matrix: dict[tuple[str, str], float] | None = None
    ):
        self.calibration_engine = calibration_engine
        self.guardian = guardian or MetaCognitiveGuardian()
        self.conflict_resolver = conflict_resolver or RegimeConflictResolver()
        self.correlation_matrix = correlation_matrix or {}
        self.ledger: list[LedgerEntry] = []

    # --- Claim 1: global proposal (softmax share of pool) ---
    def _compute_proposed_fractions(self, strategy_regimes: dict[str, Regime]) -> dict[str, float]:
        scores = {
            sid: self.calibration_engine.get_trust_score(sid, regime)
            for sid, regime in strategy_regimes.items()
        }
        total = sum(math.exp(v) for v in scores.values()) or 1.0
        return {sid: math.exp(v) / total for sid, v in scores.items()}

    # --- Claim 2: evidential correlation netting & entropy discounting ---
    def _apply_correlation_netting(self, claims: list[RiskClaim], strategy_regimes: dict[str, Regime]) -> list[RiskClaim]:
        if not claims or not self.conflict_resolver:
            return claims

        # Convert strategy trust scores into Dempster-Shafer belief mass functions
        mass_functions = []
        for claim in claims:
            regime = strategy_regimes.get(claim.strategy_id, Regime.TRENDING)
            trust_score = self.calibration_engine.get_trust_score(claim.strategy_id, regime)
            
            # Map trust score T into mass distribution
            m_reliable = max(0.01, min(0.95, trust_score))
            m_unreliable = (1.0 - m_reliable) * 0.8
            m_theta = (1.0 - m_reliable) * 0.2
            
            bmf = BeliefMassFunction(
                source_id=claim.strategy_id,
                masses={"RELIABLE": m_reliable, "UNRELIABLE": m_unreliable, "THETA": m_theta}
            )
            mass_functions.append(bmf)

        # Execute evidential conflict resolution
        fusion_result = self.conflict_resolver.resolve_fusion(mass_functions, regime=Regime.TRENDING)
        discount_factor = fusion_result.discount_factor

        # Scale proposed fractions by evidential discount factor lambda_t
        netted_claims = []
        for claim in claims:
            netted_claims.append(RiskClaim(
                strategy_id=claim.strategy_id,
                account_id=claim.account_id,
                instrument=claim.instrument,
                proposed_fraction=claim.proposed_fraction * discount_factor
            ))
        return netted_claims

    # --- Claim 5: hard constraint override (priority rule & partial-accept sizing) ---
    def _resolve_conflicts(self, responses: list[ReservationResponse], account_agents: dict[str, AccountAgent]) -> dict[str, float]:
        final: dict[str, float] = {}
        for r in responses:
            agent = account_agents.get(r.claim.account_id)
            if r.status == ReservationStatus.REJECTED:
                final[r.claim.account_id] = 0.0
            elif r.status == ReservationStatus.PARTIAL:
                # Partial accept sizing based on remaining available risk budget
                if agent:
                    used = agent.current_state().used_risk_budget
                    max_cap = agent.max_risk_cap
                    avail = max(0.0, max_cap - used)
                    sized_fraction = min(r.claim.proposed_fraction, avail)
                else:
                    sized_fraction = r.claim.proposed_fraction * 0.5
                final[r.claim.account_id] = final.get(r.claim.account_id, 0.0) + sized_fraction
            else:
                final[r.claim.account_id] = final.get(r.claim.account_id, 0.0) + r.claim.proposed_fraction
        return final

    # --- Claim 3: stale-state detection ---
    def _detect_stale(self, agent: AccountAgent, version_seen: int) -> bool:
        return agent.current_state().version != version_seen

    def propose_and_commit(
        self,
        strategy_regimes: dict[str, Regime],
        account_agents: dict[str, AccountAgent],
        strategy_to_account: dict[str, str],
        instrument_by_strategy: dict[str, str],
        feed_health_map: dict[str, MarketFeedHealth] | None = None,
        conformal_radii: dict[str, float] | None = None
    ) -> LedgerEntry:
        fractions = self._compute_proposed_fractions(strategy_regimes)

        claims = [
            RiskClaim(strategy_id=sid, account_id=strategy_to_account[sid],
                      instrument=instrument_by_strategy[sid], proposed_fraction=frac)
            for sid, frac in fractions.items()
        ]
        claims = self._apply_correlation_netting(claims, strategy_regimes)

        feed_health_map = feed_health_map or {}
        conformal_radii = conformal_radii or {}

        # Phase 1 — Propose & Guardian Inspection
        responses = []
        for claim in claims:
            agent = account_agents[claim.account_id]
            version_seen = agent.current_state().version

            # Guardian Invalidation Gate Inspection
            feed = feed_health_map.get(
                claim.strategy_id,
                MarketFeedHealth(latency_ms=100.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)
            )
            radius = conformal_radii.get(claim.strategy_id, 0.010)
            regime = strategy_regimes.get(claim.strategy_id, Regime.TRENDING)

            guardian_decision = self.guardian.inspect_decision(
                strategy_id=claim.strategy_id,
                feed_health=feed,
                conformal_radius=radius,
                regime=regime
            )

            if not guardian_decision.approved:
                # Guardian refused signal execution
                status = ReservationStatus.REJECTED
                reason = f"GUARDIAN_REFUSAL ({guardian_decision.refusal_reason})"
            else:
                accepted, reason = agent.validate_claim(claim.proposed_fraction)
                status = ReservationStatus.ACCEPTED if accepted else ReservationStatus.REJECTED

            responses.append(ReservationResponse(claim, status, reason, version_seen))

        # Stale-state recovery: re-validate ONLY accounts whose version moved
        # during Phase 1 (e.g. a manual trade placed outside the system)
        for i, resp in enumerate(responses):
            if resp.status == ReservationStatus.REJECTED and "GUARDIAN_REFUSAL" in resp.reason:
                continue

            agent = account_agents[resp.claim.account_id]
            if self._detect_stale(agent, resp.account_version_seen):
                accepted, reason = agent.validate_claim(resp.claim.proposed_fraction)
                new_status = ReservationStatus.ACCEPTED if accepted else ReservationStatus.REJECTED
                responses[i] = ReservationResponse(
                    resp.claim, new_status, f"re-validated after stale state: {reason}",
                    agent.current_state().version,
                )

        # Phase 2 — Commit
        final_allocation = self._resolve_conflicts(responses, account_agents)
        entry = LedgerEntry(claims=claims, responses=responses, final_allocation=final_allocation)
        self.ledger.append(entry)  # append-only audit ledger (SRS FR-9)
        return entry

