"""
Tests for Layer 7 — Provenance Database Persistence Adapter
Validates SQLite/PostgreSQL persistence of W3C-PROV graph nodes, edges, and P-CRC state restoration.
"""
import pytest
from layer4_calibration.provenance import ProvenanceNode, CausalEdge
from layer4_calibration.pcrc import ProvenanceConformalController
from layer7_journal.provenance_db import ProvenanceDBRepository


def test_provenance_db_save_and_load_graph():
    repo = ProvenanceDBRepository(":memory:")
    node1 = ProvenanceNode(node_id="ev_1", node_type="evidence", timestamp=1000.0, depth=0)
    node2 = ProvenanceNode(node_id="sig_1", node_type="signal", timestamp=1005.0, depth=1)
    edge = CausalEdge(source_id="ev_1", target_id="sig_1", relation_type="wasDerivedFrom")
    
    repo.save_node(node1)
    repo.save_node(node2)
    repo.save_edge(edge)
    
    graph = repo.load_graph_state()
    assert graph.get_node("ev_1") is not None
    assert graph.get_node("sig_1") is not None
    assert graph.compute_path_distance("ev_1", "sig_1") < 5.0
    repo.close()


def test_provenance_db_pcrc_state_restoration():
    repo = ProvenanceDBRepository(":memory:")
    controller_orig = ProvenanceConformalController(target_coverage=0.95)
    
    # Record execution and save to DB
    alpha = controller_orig.record_execution(
        node_id="exec_100",
        prediction=1.2000,
        actual_outcome=1.2015,
        slippage=0.0002,
        timestamp=2000.0
    )
    
    # Persist node and outcome
    p_node = controller_orig._graph.get_node("exec_100")
    repo.save_node(p_node)
    repo.save_execution_outcome(controller_orig._history[0])
    
    # Restore new controller from DB
    controller_restored = repo.load_pcrc_controller(target_coverage=0.95)
    
    assert len(controller_restored._history) == 1
    assert controller_restored._history[0].node_id == "exec_100"
    assert controller_restored._history[0].non_conformity_score == alpha
    
    q_orig, _ = controller_orig.compute_provenance_quantile(current_time=2100.0)
    q_rest, _ = controller_restored.compute_provenance_quantile(current_time=2100.0)
    assert pytest.approx(q_orig) == q_rest
    repo.close()
