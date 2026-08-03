"""
Tests for Master Empirical Benchmark Suite
Validates comparative benchmark execution and empirical metric generation.
"""
import pytest
from benchmarks.empirical_benchmark_suite import EmpiricalBenchmarkSuite


def test_empirical_benchmark_suite_execution():
    suite = EmpiricalBenchmarkSuite(target_coverage=0.95, seed=42)
    results = suite.run_benchmark(num_samples=150)
    
    assert "standard_conformal" in results
    assert "pcrc_controller" in results
    
    std_res = results["standard_conformal"]
    pcrc_res = results["pcrc_controller"]
    
    assert pcrc_res.empirical_coverage >= 0.90
    assert pcrc_res.recovery_bars < std_res.recovery_bars


def test_branching_dag_benchmark_execution():
    suite = EmpiricalBenchmarkSuite(target_coverage=0.95, seed=42)
    dag_res = suite.run_branching_dag_benchmark(num_samples=100)
    
    assert "ewma_branch_b_avg_width" in dag_res
    assert "pcrc_branch_b_avg_width" in dag_res
    assert dag_res["pcrc_branch_b_avg_width"] < dag_res["ewma_branch_b_avg_width"]
    assert dag_res["interval_sharpness_gain_pct"] > 20.0
    assert dag_res["cross_branch_noise_pollution_pcrc"] == 0.0

