"""
Layer 6 / Integration — Master End-to-End Closed-Loop Integration Test
Validates the complete closed-loop architecture:
1. Evidence Ingestion & R-EECR Dempster-Shafer Evidential Fusion (Assertion C: lambda_t < 1.0 under conflict)
2. P-CRC Conformal Quantile Calibration (Assertion B: interval expands under volatility shock)
3. Meta-Cognitive Guardian Vector Hull Evaluation (M_t) & Execution Gate (Assertion A: raises ExecutionRefusalPacketException on feed failure)
4. CCDRR Reservation Protocol & Evidential Correlation Netting
5. W3C PROV Graph Persistence & Restoration (Assertion D: graph state restores cleanly)
"""
import pytest
import os
import tempfile
import asyncio
from layer0_execution.execution_gate import ExecutionGate, ExecutionRefusalPacketException
from layer0_execution.idempotency import IdempotentOrderGateway
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth, Regime
from layer3_regime.conflict_resolver import RegimeConflictResolver, BeliefMassFunction
from layer4_calibration.pcrc import ProvenanceConformalController
from layer4_calibration.engine import CalibrationEngine
from layer4_calibration.provenance import ProvenanceGraphState, ProvenanceNode, CausalEdge
from layer5_accounts.account_agent import AccountAgent
from layer6_reconciliation.ccdrr import CCDRREngine, RiskClaim, ReservationStatus
from layer7_journal.provenance_db import ProvenanceDBRepository


def test_closed_loop_assertion_a_execution_gate_refusal():
    """
    Assertion A: Meta-Cognitive Guardian feed failure (is_stale=True) triggers
    ExecutionGate to raise ExecutionRefusalPacketException and suppress send_fn execution.
    """
    guardian = MetaCognitiveGuardian(min_composite_score=0.65)
    gate = ExecutionGate(guardian=guardian)

    sent_flags = []
    def dummy_send_fn(key, account_id, instrument, side, size):
        sent_flags.append(True)
        return True

    stale_feed = MarketFeedHealth(latency_ms=100.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001, is_stale=True)

    with pytest.raises(ExecutionRefusalPacketException) as excinfo:
        gate.inspect_and_dispatch(
            dummy_send_fn,
            "strat_alpha",
            stale_feed,
            0.010,
            Regime.TRENDING,
            "key_123", "acc_1", "EUR_USD", "buy", 1.0
        )

    assert "STALE_MARKET_FEED" in excinfo.value.reason
    assert len(sent_flags) == 0  # send_fn was NOT called


def test_closed_loop_assertion_b_pcrc_conformal_expansion():
    """
    Assertion B: P-CRC conformal prediction radius q_alpha widens after a high-volatility regime shift.
    """
    pcrc = ProvenanceConformalController(target_coverage=0.95, prov_scale=1.0)
    
    # Record normal executions (~0.0005 error)
    t = 1000.0
    for i in range(25):
        t += 60.0
        pcrc.record_execution(f"norm_{i}", 1.0500, 1.0501, 0.0001, timestamp=t)

    interval_normal = pcrc.calibrate_prediction(1.0500, current_time=t)
    q_normal = interval_normal.quantile_q

    # Record high-volatility shock executions (~0.0200 error)
    for j in range(15):
        t += 60.0
        pcrc.record_execution(f"shock_{j}", 1.0500, 1.0700, 0.0020, timestamp=t)

    interval_shock = pcrc.calibrate_prediction(1.0500, current_time=t)
    q_shock = interval_shock.quantile_q

    assert q_shock > q_normal * 1.5  # Conformal interval significantly expanded


def test_closed_loop_assertion_c_reecr_conflict_discounting():
    """
    Assertion C: R-EECR discount factor lambda_t < 1.0 when fusing conflicting evidence sources.
    """
    resolver = RegimeConflictResolver(beta=1.0)
    
    # Source 1 Bullish vs Source 2 Bearish (High Conflict)
    bmf1 = BeliefMassFunction(source_id="trend", masses={"RELIABLE": 0.80, "UNRELIABLE": 0.15, "THETA": 0.05})
    bmf2 = BeliefMassFunction(source_id="reversion", masses={"RELIABLE": 0.10, "UNRELIABLE": 0.80, "THETA": 0.10})

    result = resolver.resolve_fusion([bmf1, bmf2], regime=Regime.HIGH_VOLATILITY)
    
    assert result.conflict_k > 0.3
    assert result.discount_factor < 1.0
    assert 0.0 < result.discount_factor <= 0.80


def test_closed_loop_assertion_d_provenance_persistence_and_restoration():
    """
    Assertion D: W3C PROV graph state (nodes, causal edges, non-conformity scores)
    persists to database storage and restores cleanly into a new P-CRC instance.
    """
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        db_path = tmp.name

    try:
        repo = ProvenanceDBRepository(db_path=db_path)

        # 1. Populate graph and P-CRC state
        n1 = ProvenanceNode(node_id="exec_1", node_type="execution_outcome", timestamp=1000.0, depth=0)
        n2 = ProvenanceNode(node_id="exec_2", node_type="execution_outcome", timestamp=1060.0, depth=1)
        repo.save_node(n1)
        repo.save_node(n2)
        repo.save_edge(CausalEdge(source_id="exec_1", target_id="exec_2", relation_type="wasInformedBy"))

        pcrc_orig = ProvenanceConformalController(target_coverage=0.95)
        pcrc_orig.record_execution("exec_1", 1.0, 1.01, 0.001, timestamp=1000.0)
        pcrc_orig.record_execution("exec_2", 1.0, 1.02, 0.001, timestamp=1060.0)
        
        for record in pcrc_orig._history:
            repo.save_execution_outcome(record)

        # 2. Restore into fresh DB instance
        repo_restored = ProvenanceDBRepository(db_path=db_path)
        restored_graph = repo_restored.load_graph_state()
        pcrc_restored = repo_restored.load_pcrc_controller(target_coverage=0.95)

        # 3. Assert graph and P-CRC state match
        assert restored_graph.get_node("exec_1") is not None
        assert restored_graph.get_node("exec_2") is not None
        assert len(restored_graph._adjacency["exec_1"]) == 1
        assert len(pcrc_restored._history) == 2
        assert pcrc_restored._history[0].node_id == "exec_1"
        repo.close()
        repo_restored.close()
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


from layer5_accounts.account_agent import AccountAgent, ComplianceConstraints, AccountState


class MockAccountAgent(AccountAgent):
    def __init__(self, account_id: str, max_risk_cap: float = 1.0):
        super().__init__(account_id, ComplianceConstraints())
        self.max_risk_cap = max_risk_cap
        self._state = AccountState(account_id=account_id, equity=10000.0)
        self._state.used_risk_budget = 0.0

    def refresh_state(self) -> AccountState:
        return self._state


def test_closed_loop_end_to_end_pipeline():
    """
    Executes the full multi-layer closed loop:
    Ingest -> R-EECR Fusion -> P-CRC Calibration -> Guardian -> CCDRR Reconciliation -> Commitment
    """
    calib_engine = CalibrationEngine()
    guardian = MetaCognitiveGuardian(min_composite_score=0.65)
    ccdrr = CCDRREngine(calibration_engine=calib_engine, guardian=guardian)

    # Register strategy history
    calib_engine.record_outcome("strat_1", Regime.TRENDING, 0.85, True)
    calib_engine.record_outcome("strat_2", Regime.TRENDING, 0.75, True)

    agent_1 = MockAccountAgent(account_id="acc_1", max_risk_cap=1.0)
    agent_2 = MockAccountAgent(account_id="acc_2", max_risk_cap=1.0)

    regimes = {"strat_1": Regime.TRENDING, "strat_2": Regime.TRENDING}
    agents = {"acc_1": agent_1, "acc_2": agent_2}
    strat_to_acc = {"strat_1": "acc_1", "strat_2": "acc_2"}
    instruments = {"strat_1": "EUR_USD", "strat_2": "GBP_USD"}

    feed_map = {
        "strat_1": MarketFeedHealth(latency_ms=50.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001),
        "strat_2": MarketFeedHealth(latency_ms=80.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)
    }

    ledger_entry = ccdrr.propose_and_commit(
        strategy_regimes=regimes,
        account_agents=agents,
        strategy_to_account=strat_to_acc,
        instrument_by_strategy=instruments,
        feed_health_map=feed_map
    )

    assert len(ledger_entry.claims) == 2
    assert len(ledger_entry.responses) == 2
    assert ledger_entry.responses[0].status == ReservationStatus.ACCEPTED
    assert "acc_1" in ledger_entry.final_allocation
    assert ledger_entry.final_allocation["acc_1"] > 0.0
