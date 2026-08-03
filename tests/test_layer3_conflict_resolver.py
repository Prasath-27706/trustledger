"""
Tests for Layer 3 — Regime-Aware Evidential Entropy Conflict Resolver (R-EECR)
Validates evidence fusion, Zadeh's conflict paradox resolution, and regime entropy discounting.
"""
import pytest
from layer3_regime.classifier import Regime
from layer3_regime.conflict_resolver import RegimeConflictResolver, BeliefMassFunction


def test_conflict_resolver_single_source():
    resolver = RegimeConflictResolver()
    source1 = BeliefMassFunction(source_id="rsi", masses={"UP": 0.7, "DOWN": 0.1, "THETA": 0.2})
    outcome = resolver.resolve_fusion([source1], Regime.TRENDING)
    
    assert outcome.fused_masses["UP"] == 0.7
    assert outcome.conflict_k == 0.0
    assert outcome.discount_factor == 1.0


def test_conflict_resolver_agreeing_sources():
    resolver = RegimeConflictResolver()
    source1 = BeliefMassFunction(source_id="rsi", masses={"UP": 0.6, "THETA": 0.4})
    source2 = BeliefMassFunction(source_id="macd", masses={"UP": 0.7, "THETA": 0.3})
    
    outcome = resolver.resolve_fusion([source1, source2], Regime.TRENDING)
    # Mass for UP should reinforce (0.6 * 0.7 + 0.6 * 0.3 + 0.4 * 0.7 = 0.88)
    assert outcome.fused_masses["UP"] > 0.80
    assert outcome.conflict_k == 0.0  # No contradictory evidence


def test_conflict_resolver_high_conflict_resolution():
    """
    Zadeh's Paradox Test: High conflict between Technical Signal (UP=0.9) and News Sentiment (DOWN=0.9).
    R-EECR prevents false certainty by allocating conflicting mass to uncertainty frame THETA.
    """
    resolver = RegimeConflictResolver(beta=1.0)
    source_tech = BeliefMassFunction(source_id="technical", masses={"UP": 0.9, "THETA": 0.1})
    source_news = BeliefMassFunction(source_id="news", masses={"DOWN": 0.9, "THETA": 0.1})
    
    outcome = resolver.resolve_fusion([source_tech, source_news], Regime.HIGH_VOLATILITY)
    
    # Conflict K should be high (~0.81)
    assert outcome.conflict_k > 0.75
    # Refusal mass THETA should be non-zero (protecting system from false confidence)
    assert outcome.refusal_mass > 0.20
