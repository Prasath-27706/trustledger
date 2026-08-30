"""
Unit tests for Layer 3 Dirichlet Evidential Deep Learning (EDL) Network Head.
"""
import pytest
from layer3_regime.classifier import Regime, RegimeFeatures
from layer3_regime.evidential_edl import DirichletEvidentialNN, EvidentialDLOutcome
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth


def test_edl_dirichlet_evidence_output():
    edl = DirichletEvidentialNN(num_classes=3, seed=42)
    features = RegimeFeatures(atr=0.0050, adx=35.0, realised_volatility=0.0350)
    
    outcome = edl.predict(features)
    
    assert outcome.total_evidence_S > 3.0
    assert 0.0 <= outcome.epistemic_uncertainty_u <= 1.0
    assert sum(outcome.beliefs.values()) == pytest.approx(1.0 - outcome.epistemic_uncertainty_u, abs=1e-5)


def test_edl_guardian_integration():
    edl = DirichletEvidentialNN(num_classes=3, seed=42)
    guardian = MetaCognitiveGuardian(min_composite_score=0.65)
    
    features = RegimeFeatures(atr=0.0100, adx=10.0, realised_volatility=0.0500)
    outcome = edl.predict(features)
    
    feed = MarketFeedHealth(latency_ms=150.0, bid_ask_spread=0.0002, normal_spread_baseline=0.0001)
    
    decision = guardian.inspect_decision(
        strategy_id="strat_1",
        feed_health=feed,
        conformal_radius=0.0100,
        regime=outcome.predicted_regime,
        epistemic_uncertainty=outcome.epistemic_uncertainty_u
    )
    
    assert "epistemic_uncertainty_u" in decision.metrics
    assert decision.metrics["epistemic_uncertainty_u"] == outcome.epistemic_uncertainty_u
