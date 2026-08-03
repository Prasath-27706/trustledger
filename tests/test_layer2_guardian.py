"""
Tests for Layer 2 — Meta-Cognitive Invalidation Guardian (Module C)
Validates real-time trade refusal under stale feeds, spread spikes, and conformal radius expansion.
"""
import pytest
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth
from layer3_regime.classifier import Regime


def test_guardian_approves_healthy_conditions():
    guardian = MetaCognitiveGuardian(min_composite_score=0.65, max_conformal_radius=0.02)
    feed = MarketFeedHealth(latency_ms=50.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)
    
    decision = guardian.inspect_decision(
        strategy_id="stat_arb_1",
        feed_health=feed,
        conformal_radius=0.005,
        regime=Regime.TRENDING
    )
    
    assert decision.approved is True
    assert decision.refusal_reason is None
    assert decision.composite_score > 0.80


def test_guardian_refuses_stale_feed():
    guardian = MetaCognitiveGuardian()
    feed = MarketFeedHealth(latency_ms=3000.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001, is_stale=True)
    
    decision = guardian.inspect_decision(
        strategy_id="stat_arb_1",
        feed_health=feed,
        conformal_radius=0.005,
        regime=Regime.TRENDING
    )
    
    assert decision.approved is False
    assert decision.refusal_reason == "STALE_MARKET_FEED"


def test_guardian_refuses_exceeded_conformal_radius():
    guardian = MetaCognitiveGuardian(max_conformal_radius=0.015)
    feed = MarketFeedHealth(latency_ms=50.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)
    
    # Conformal radius 0.025 exceeds max allowed 0.015
    decision = guardian.inspect_decision(
        strategy_id="stat_arb_1",
        feed_health=feed,
        conformal_radius=0.025,
        regime=Regime.TRENDING
    )
    
    assert decision.approved is False
    assert decision.refusal_reason == "CONFORMAL_RADIUS_EXCEEDED"


def test_guardian_refuses_spread_spike_and_regime_chaos():
    guardian = MetaCognitiveGuardian(min_composite_score=0.65)
    # Spread spike (5x baseline) + High latency
    feed = MarketFeedHealth(latency_ms=1800.0, bid_ask_spread=0.0005, normal_spread_baseline=0.0001)
    
    decision = guardian.inspect_decision(
        strategy_id="stat_arb_1",
        feed_health=feed,
        conformal_radius=0.012,
        regime=Regime.HIGH_VOLATILITY,
        regime_entropy=0.85
    )
    
    assert decision.approved is False
    assert decision.refusal_reason == "META_COGNITIVE_SCORE_TOO_LOW"
