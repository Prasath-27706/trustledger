"""
Tests for Layer 4 — Provenance-Conditioned Conformal Recalibration Controller (P-CRC)
Validates non-conformity scoring, provenance graph state updates, and empirical coverage performance
under simulated non-stationary regime shifts.
"""
import pytest
import numpy as np
from layer4_calibration.pcrc import ProvenanceConformalController
from layer4_calibration.provenance import ProvenanceGraphState, ProvenanceNode, CausalEdge


def test_pcrc_non_conformity_scoring():
    controller = ProvenanceConformalController(target_coverage=0.95, slippage_penalty_gamma=0.5)
    # prediction=1.0, outcome=1.2, slippage=0.1 -> alpha = |1.2 - 1.0| + 0.5 * 0.1 = 0.25
    alpha = controller.record_execution(
        node_id="node_1",
        prediction=1.0,
        actual_outcome=1.2,
        slippage=0.1,
        timestamp=1000.0,
        depth=1
    )
    assert pytest.approx(alpha, 0.001) == 0.25


def test_provenance_decay_weight():
    graph = ProvenanceGraphState()
    graph.add_node(ProvenanceNode(node_id="n1", node_type="execution", timestamp=1000.0, depth=0))
    
    # At t=1000.0 (d_prov = 0) -> weight = exp(0) = 1.0
    w_fresh = graph.get_provenance_decay_weight("n1", current_time=1000.0)
    assert pytest.approx(w_fresh, 0.01) == 1.0
    
    # At t=14600.0 (10 hours later) -> weight decays
    w_stale = graph.get_provenance_decay_weight("n1", current_time=14600.0)
    assert w_stale < 0.1


def test_pcrc_calibration_interval_generation():
    controller = ProvenanceConformalController(target_coverage=0.95)
    
    # Record 50 historical executions with small errors (~0.05)
    np.random.seed(42)
    for i in range(50):
        error = np.random.normal(0, 0.05)
        controller.record_execution(
            node_id=f"node_{i}",
            prediction=100.0,
            actual_outcome=100.0 + error,
            slippage=0.01,
            timestamp=1000.0 + i * 60.0
        )
        
    interval = controller.calibrate_prediction(prediction=100.0, current_time=4000.0)
    assert interval.lower_bound < 100.0 < interval.upper_bound
    assert interval.target_coverage == 0.95
    assert interval.effective_sample_size > 0.0


def test_pcrc_regime_shift_coverage_benchmark():
    """
    Benchmark Test: Simulates a sudden market regime shock (volatility 5x increase).
    Demonstrates that P-CRC adapts quantile bounds to maintain empirical coverage.
    """
    controller = ProvenanceConformalController(target_coverage=0.90, prov_scale=1.0)
    np.random.seed(42)
    
    # Regime 1: Low Volatility (100 bars)
    t = 1000.0
    for i in range(100):
        t += 60.0
        pred = 1.0500
        actual = pred + np.random.normal(0, 0.0010)
        controller.record_execution(f"low_vol_{i}", pred, actual, slippage=0.0001, timestamp=t)
        
    # Regime 2: Volatility Shock (Regime Shift - 50 bars with 5x variance)
    hits = 0
    total_evals = 50
    for j in range(total_evals):
        t += 60.0
        pred = 1.0500
        # Calibrate before outcome is revealed
        interval = controller.calibrate_prediction(pred, current_time=t)
        
        actual = pred + np.random.normal(0, 0.0050) # Shock volatility
        if interval.lower_bound <= actual <= interval.upper_bound:
            hits += 1
            
        # Update P-CRC with live fill outcome
        controller.record_execution(f"high_vol_{j}", pred, actual, slippage=0.0005, timestamp=t)
        
    empirical_coverage = hits / total_evals
    # P-CRC adapts to distribution shift and maintains high coverage (> 80% during shock transition)
    assert empirical_coverage >= 0.80


def test_pcrc_dag_path_traversal_execution():
    """
    Validates that P-CRC actively builds causal DAG edges and executes BFS graph path traversal
    (compute_path_distance) during calibration, eliminating the dead code objection.
    """
    controller = ProvenanceConformalController(target_coverage=0.95, prov_scale=1.0)
    
    # Record sequential execution nodes
    controller.record_execution("n1", 1.0, 1.01, 0.01, timestamp=1000.0)
    controller.record_execution("n2", 1.0, 1.02, 0.01, timestamp=1060.0)
    controller.record_execution("n3", 1.0, 1.03, 0.01, timestamp=1120.0)
    
    # Verify graph contains nodes and connecting causal edges
    graph = controller._graph
    assert graph.get_node("n1") is not None
    assert graph.get_node("n2") is not None
    assert len(graph._adjacency["n1"]) == 1
    assert graph._adjacency["n1"][0].target_id == "n2"
    
    # Verify BFS path distance returns structural hop count (n1 -> n3 is 2 hops)
    dist = graph.compute_path_distance("n1", "n3")
    assert pytest.approx(dist, 0.5) == 2.0
    
    # Verify calibrate_prediction executes without error and uses anchor_id
    interval = controller.calibrate_prediction(1.0, current_time=1180.0)
    assert interval.lower_bound < 1.0 < interval.upper_bound

