"""
Unit test suite verifying Real Market Data Dirichlet Evidential Deep Learning (EDL) benchmark execution.
"""
import pytest
from benchmarks.real_data_edl_benchmark import run_real_data_edl_benchmark


def test_real_data_edl_benchmark_execution():
    results = run_real_data_edl_benchmark(train_bars=500, test_bars=200)
    
    assert results["total_samples"] >= 700
    assert results["test_samples"] >= 150
    assert results["test_accuracy_pct"] > 40.0
    assert 0.0 <= results["mean_epistemic_u"] <= 1.0
    assert results["quiet_approved"] is True
    assert results["high_vol_approved"] is False
    assert results["m_t_quiet"] > results["m_t_high_vol"]
