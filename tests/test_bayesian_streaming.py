"""
Unit Tests for Layer 3 Online Streaming Bayesian Updating (Continual Learning).
"""
import os
import tempfile
import numpy as np
import pytest
from layer3_regime.bayesian_streaming import DirichletBayesianTracker, _digamma, _lgamma


def test_tracker_initialization():
    tracker = DirichletBayesianTracker(num_classes=3, decay_lambda=0.98, gain_gamma=0.5)
    assert tracker.K == 3
    assert np.allclose(tracker.alpha_stream, [1.0, 1.0, 1.0])
    assert tracker.total_updates == 0
    snap = tracker.get_snapshot()
    assert snap.streaming_total_evidence_S == 3.0
    assert pytest.approx(snap.streaming_uncertainty_u, rel=1e-3) == 1.0
    assert pytest.approx(snap.kl_drift, abs=1e-4) == 0.0


def test_evidence_update_and_uncertainty_reduction():
    tracker = DirichletBayesianTracker(
        num_classes=3,
        decay_lambda=0.95,
        gain_gamma=1.0,
        class_names=['trending', 'ranging', 'high_volatility']
    )
    # Observe strong volatility expansion evidence
    new_alpha = tracker.update_from_evidence({'high_volatility': 5.0})
    assert tracker.total_updates == 1
    assert new_alpha[2] > new_alpha[0]
    assert new_alpha[2] > new_alpha[1]
    snap = tracker.get_snapshot()
    assert snap.streaming_total_evidence_S > 3.0
    assert snap.streaming_uncertainty_u < 1.0
    assert snap.kl_drift > 0.0  # prior drifted from uniform


def test_memory_decay_relaxation():
    tracker = DirichletBayesianTracker(num_classes=3, decay_lambda=0.90, gain_gamma=1.0)
    tracker.update_from_evidence([0.0, 0.0, 10.0])
    initial_alpha2 = tracker.alpha_stream[2]
    assert initial_alpha2 > 5.0

    # Stream 50 neutral/zero bars -> should exponentially relax towards 1.0
    for _ in range(50):
        tracker.update_from_evidence([0.0, 0.0, 0.0])

    assert tracker.alpha_stream[2] < initial_alpha2
    assert pytest.approx(tracker.alpha_stream[2], abs=0.1) == 1.0
    assert pytest.approx(tracker.compute_kl_drift(), abs=0.05) == 0.0


def test_bayesian_fusion():
    tracker = DirichletBayesianTracker(num_classes=3, decay_lambda=0.98, gain_gamma=0.5)
    tracker.update_from_evidence([0.0, 0.0, 2.0])  # streaming volatility bias

    dnn_evidence = [1.0, 0.5, 3.0]  # network detected features
    alpha_eff, S_eff, u_eff, beliefs = tracker.fuse(dnn_evidence)

    assert len(alpha_eff) == 3
    assert S_eff == float(np.sum(alpha_eff))
    assert pytest.approx(u_eff, rel=1e-4) == 3.0 / S_eff
    assert alpha_eff[2] == dnn_evidence[2] + tracker.alpha_stream[2]
    assert pytest.approx(sum(beliefs.values()), rel=1e-4) == 1.0


def test_analytical_kl_divergence_properties():
    tracker = DirichletBayesianTracker(num_classes=3)
    # Neutral state -> KL = 0
    assert pytest.approx(tracker.compute_kl_drift(), abs=1e-6) == 0.0

    # Slight drift -> KL > 0 and strictly positive
    tracker.update_from_outcome(class_index=0, confidence_weight=2.0)
    kl1 = tracker.compute_kl_drift()
    assert kl1 > 0.0

    # Greater drift -> higher KL
    tracker.update_from_outcome(class_index=0, confidence_weight=10.0)
    kl2 = tracker.compute_kl_drift()
    assert kl2 > kl1


def test_state_persistence():
    with tempfile.TemporaryDirectory() as tmpdir:
        state_path = os.path.join(tmpdir, 'bayes_state.json')
        t1 = DirichletBayesianTracker(num_classes=3, state_file=state_path)
        t1.update_from_outcome(class_index=1, confidence_weight=4.0)
        t1.save_state()

        t2 = DirichletBayesianTracker(num_classes=3, state_file=state_path)
        assert t2.total_updates == 1
        assert np.allclose(t1.alpha_stream, t2.alpha_stream)
        assert pytest.approx(t1.compute_kl_drift(), rel=1e-4) == t2.compute_kl_drift()
