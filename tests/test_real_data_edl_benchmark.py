"""
Real-market verification for currently deployed K=2 binary expansion inference.
"""
from pathlib import Path

from benchmarks.real_data_edl_benchmark import _resolve_eurusd_csv
from layer3_regime.binary_edl import BinaryExpansionHead, extract_features_for_head
from layer3_regime.real_data_pipeline import RealDataFeatureExtractor


def test_real_data_edl_benchmark_execution():
    csv_path = _resolve_eurusd_csv()
    assert Path(csv_path).exists()

    bars = RealDataFeatureExtractor().load_csv_bars(csv_path, max_bars=300)
    assert len(bars) == 300

    head = BinaryExpansionHead.resolve("EURUSD", "1H")
    assert head is not None
    features = extract_features_for_head(head, bars)
    assert features is not None
    assert features.shape == (head.input_dim,)

    result = head.predict(features)
    assert 0.0 <= result.u <= 1.0
    assert 0.0 <= result.p_expand <= 1.0
    assert result.expansion == (result.p_expand >= head.threshold)
