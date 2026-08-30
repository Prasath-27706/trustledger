"""
Contract tests for the patent inspector API surface consumed by the frontend
visualizer modals:
  - GET /api/v1/benchmark  (live empirical evidence for the Claims Docket)
  - GET /api/v1/guardian   (metrics key contract read by the radar cockpit)
"""
import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)


def test_api_benchmark_returns_three_methods():
    res = client.get("/api/v1/benchmark")
    assert res.status_code == 200
    data = res.json()
    assert "target_coverage" in data
    keys = {m["key"] for m in data["methods"]}
    assert keys == {"standard_conformal", "ewma_conformal", "pcrc_controller"}


def test_api_benchmark_pcrc_beats_ewma_on_recovery():
    res = client.get("/api/v1/benchmark")
    data = res.json()
    by_key = {m["key"]: m for m in data["methods"]}

    ewma = by_key["ewma_conformal"]
    pcrc = by_key["pcrc_controller"]

    assert pcrc["recovery_bars"] < ewma["recovery_bars"]
    assert pcrc["execution_loss_reduction"] > ewma["execution_loss_reduction"]
    assert 0.0 <= pcrc["empirical_coverage"] <= 1.0


def test_api_benchmark_branching_dag_isolation():
    res = client.get("/api/v1/benchmark")
    data = res.json()
    dag = data["branching_dag"]

    assert dag["pcrc_branch_b_avg_width"] < dag["ewma_branch_b_avg_width"]
    assert dag["interval_sharpness_gain_pct"] > 20.0
    assert dag["cross_branch_noise_pollution_ewma"] > dag["cross_branch_noise_pollution_pcrc"]
    assert dag["cross_branch_noise_pollution_pcrc"] == 0.0


def test_api_guardian_metrics_key_contract():
    res = client.get("/api/v1/guardian?latency_ms=100&spread=0.0001&radius=0.010&is_stale=false")
    assert res.status_code == 200
    data = res.json()
    metrics = data["metrics"]

    # Keys the radar cockpit + gate UI consume
    assert "s_feed" in metrics
    assert "s_drift" in metrics
    assert "s_regime" in metrics
    assert "m_t" in metrics
    assert "vector_hull_distance" in metrics
    assert 0.0 <= metrics["m_t"] <= 1.0
    assert data["composite_score"] == metrics["m_t"]
