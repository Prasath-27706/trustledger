"""
Unit Tests for Genetic Strategy Factory & 5-Stage Robustness Gauntlet
----------------------------------------------------------------------
Validates:
  - AST indicator and condition evaluation (RSI, IMBALANCE, CVD).
  - Isolated process candidate evaluation.
  - Monte Carlo perturbation and WFA efficiency gating.
  - GeneticAlgoFactory lifecycle.
"""

import pytest
from engine.algo_factory import (
    ASTNode,
    IndicatorNode,
    ConditionNode,
    CandidateGenome,
    GeneticAlgoFactory,
    evaluate_candidate_isolated,
)


def test_ast_indicator_evaluation():
    # 20 bars with rising prices
    bars = []
    p = 1.0800
    for i in range(25):
        p += 0.0005
        bars.append({"open": p - 0.0002, "high": p + 0.0003, "low": p - 0.0003, "close": p, "volume": 100, "delta": 30, "cvd": 30 * i})

    rsi_node = IndicatorNode("RSI", period=14)
    rsi_val = rsi_node.evaluate(bars, 20)
    assert rsi_val > 70.0  # Strongly overbought on steadily rising prices

    imb_node = IndicatorNode("IMBALANCE", period=1)
    imb_val = imb_node.evaluate(bars, 20)
    assert imb_val == 0.30

    cond = ConditionNode(left=rsi_node, op=">", right=70.0)
    assert cond.evaluate(bars, 20) is True


def test_candidate_genome_and_simulation():
    factory = GeneticAlgoFactory(max_workers=1)
    genome = factory.generate_random_genome(1, symbol="EURUSD")
    assert genome.id.startswith("TL-GEN-")
    assert len(genome.entry_long_conditions) > 0
    assert len(genome.entry_short_conditions) > 0

    bars = factory._generate_baseline_bars(300)
    from dataclasses import asdict
    res = evaluate_candidate_isolated(asdict(genome), bars)

    assert "in_sample_pf" in res
    assert "monte_carlo_pass_pct" in res
    assert "passed_gauntlet" in res


@pytest.mark.asyncio
async def test_genetic_algo_factory_evolution_cycle():
    factory = GeneticAlgoFactory(max_workers=1)
    results = await factory.evolve_generation(population_size=3)
    assert len(results) == 3
    assert factory.generation == 1
    assert factory.is_running is False
    status = factory.get_status()
    assert status["generation"] == 1

