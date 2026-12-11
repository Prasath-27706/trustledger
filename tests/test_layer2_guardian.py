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


def test_atr_radius_ceiling_fails_closed_without_a_volatility_ratio():
    """An ATR ceiling must never be compared against a price-relative radius:
    that is the E9/B4 unit confusion. With no ATR yet (warm-up) it refuses."""
    guardian = MetaCognitiveGuardian(max_conformal_radius_atr=6.0)
    feed = MarketFeedHealth(latency_ms=50.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)

    decision = guardian.inspect_decision(
        strategy_id="s", feed_health=feed, conformal_radius=0.01,
        regime=Regime.TRENDING, volatility_ratio=None)

    assert decision.approved is False
    assert decision.refusal_reason == "RADIUS_SCALE_UNAVAILABLE"


def test_atr_radius_is_judged_against_current_volatility():
    """The same relative interval is a different number of ATRs in a quiet tape
    and in a shock, which is the whole point of normalising by ATR."""
    guardian = MetaCognitiveGuardian(max_conformal_radius_atr=4.0)
    feed = MarketFeedHealth(latency_ms=50.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)

    quiet = guardian.inspect_decision(
        strategy_id="s", feed_health=feed, conformal_radius=0.004,
        regime=Regime.TRENDING, volatility_ratio=0.002)
    shocked = guardian.inspect_decision(
        strategy_id="s", feed_health=feed, conformal_radius=0.012,
        regime=Regime.TRENDING, volatility_ratio=0.001)

    # q/atr = 2.0 -> inside 4 ATR ; q/atr = 12.0 -> outside
    assert quiet.metrics["radius_units"] == pytest.approx(2.0)
    assert quiet.approved is True
    assert shocked.metrics["radius_units"] == pytest.approx(12.0)
    assert shocked.approved is False
    assert shocked.refusal_reason == "CONFORMAL_RADIUS_EXCEEDED"


def test_brier_score_reduces_calibration_health():
    """The Brier self-audit is wired into M_t, not carried as a dead parameter."""
    guardian = MetaCognitiveGuardian()
    base = guardian.evaluate_calibration_drift(0.005, None)
    penalised = guardian.evaluate_calibration_drift(0.005, 0.20)
    capped = guardian.evaluate_calibration_drift(0.005, 0.90)

    assert penalised == pytest.approx(base - 0.20)
    assert capped == pytest.approx(base - 0.30)  # penalty is capped at 0.3

    feed = MarketFeedHealth(latency_ms=50.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)
    clean = guardian.inspect_decision(
        strategy_id="s", feed_health=feed, conformal_radius=0.005,
        regime=Regime.TRENDING)
    degraded = guardian.inspect_decision(
        strategy_id="s", feed_health=feed, conformal_radius=0.005,
        regime=Regime.TRENDING, brier_score=0.25)
    assert degraded.composite_score < clean.composite_score
    assert degraded.metrics["brier_score"] == pytest.approx(0.25)
