"""
Tests for Layer 3 — Regime-Aware Evidential Entropy Conflict Resolver (R-EECR)
Validates evidence fusion, Zadeh's conflict paradox resolution, and regime entropy discounting.
"""
import itertools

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


def test_fusion_is_order_invariant():
    """Dempster's rule is commutative; the fused masses must not depend on the
    order the sources arrive in. The old pairwise loop renormalised and
    discounted after every pairing step, so it did."""
    resolver = RegimeConflictResolver()
    sources = [
        BeliefMassFunction(source_id="edl", masses={"UP": 0.6, "THETA": 0.4}),
        BeliefMassFunction(source_id="rule", masses={"UP": 0.9, "THETA": 0.1}),
        BeliefMassFunction(source_id="momentum", masses={"DOWN": 0.7, "THETA": 0.3}),
    ]
    base = resolver.resolve_fusion(list(sources), Regime.TRENDING)
    for perm in itertools.permutations(sources):
        out = resolver.resolve_fusion(list(perm), Regime.TRENDING)
        for hyp in ("UP", "DOWN", "THETA"):
            assert out.fused_masses.get(hyp, 0.0) == pytest.approx(
                base.fused_masses.get(hyp, 0.0), abs=1e-12)
        assert out.conflict_k == pytest.approx(base.conflict_k, abs=1e-12)
        assert out.refusal_mass == pytest.approx(base.refusal_mass, abs=1e-12)


def test_vacuous_source_leaves_the_fusion_unchanged():
    """A THETA=1 source carries no information: Dempster's rule must ignore it.
    A per-pair counter would instead report the last pair's conflict (zero) and
    hide the conflict the informative sources produced."""
    resolver = RegimeConflictResolver()
    a = BeliefMassFunction(source_id="a", masses={"UP": 0.7, "THETA": 0.3})
    b = BeliefMassFunction(source_id="b", masses={"DOWN": 0.4, "THETA": 0.6})
    vacuous = BeliefMassFunction(source_id="c", masses={"THETA": 1.0})

    two = resolver.resolve_fusion([a, b], Regime.TRENDING)
    three = resolver.resolve_fusion([a, b, vacuous], Regime.TRENDING)

    assert three.conflict_k == pytest.approx(two.conflict_k, abs=1e-12)
    for hyp in ("UP", "DOWN", "THETA"):
        assert three.fused_masses.get(hyp, 0.0) == pytest.approx(
            two.fused_masses.get(hyp, 0.0), abs=1e-12)


def test_conflict_is_aggregated_over_all_pairs_not_the_last_one():
    """UP vs DOWN is total conflict; adding a vacuous third source must not
    erase it. The reported conflict has to describe the whole fusion."""
    resolver = RegimeConflictResolver()
    up = BeliefMassFunction(source_id="up", masses={"UP": 1.0})
    down = BeliefMassFunction(source_id="down", masses={"DOWN": 1.0})
    vacuous = BeliefMassFunction(source_id="vac", masses={"THETA": 1.0})

    out = resolver.resolve_fusion([up, down, vacuous], Regime.RANGING)

    assert out.conflict_k == pytest.approx(1.0, abs=1e-12)
    assert out.refusal_mass == pytest.approx(1.0, abs=1e-12)
    assert out.fused_masses["THETA"] == pytest.approx(1.0, abs=1e-12)


def test_measured_regime_entropy_conditions_the_discount():
    """An explicitly supplied H(R_t) must drive lambda: the same conflict under
    a more uncertain regime is discounted harder."""
    resolver = RegimeConflictResolver(beta=1.0)
    sources = [
        BeliefMassFunction(source_id="a", masses={"UP": 0.8, "THETA": 0.2}),
        BeliefMassFunction(source_id="b", masses={"DOWN": 0.5, "THETA": 0.5}),
    ]
    calm = resolver.resolve_fusion(list(sources), Regime.TRENDING, regime_entropy=0.0)
    mixed = resolver.resolve_fusion(list(sources), Regime.TRENDING, regime_entropy=0.9)

    assert calm.conflict_k == pytest.approx(mixed.conflict_k, abs=1e-12)
    assert mixed.discount_factor < calm.discount_factor
    assert mixed.refusal_mass > calm.refusal_mass
