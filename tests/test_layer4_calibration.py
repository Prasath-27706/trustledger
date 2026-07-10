from layer4_calibration.engine import CalibrationEngine
from layer3_regime.classifier import Regime


def test_trust_score_starts_conservative_with_no_history():
    engine = CalibrationEngine()
    score = engine.get_trust_score("strategy_a", Regime.TRENDING)
    assert 0.0 <= score <= 0.5   # uniform prior, conservative estimate should not be > 0.5


def test_trust_score_increases_after_wins():
    engine = CalibrationEngine()
    for _ in range(20):
        engine.record_outcome("strategy_a", Regime.TRENDING, stated_confidence=0.6, won=True)
    score_after_wins = engine.get_trust_score("strategy_a", Regime.TRENDING)
    assert score_after_wins > 0.5


def test_fractional_kelly_size_is_zero_for_untrusted_strategy():
    engine = CalibrationEngine()
    for _ in range(20):
        engine.record_outcome("bad_strategy", Regime.RANGING, stated_confidence=0.3, won=False)
    size = engine.fractional_kelly_size("bad_strategy", Regime.RANGING, win_loss_ratio=1.5)
    assert size == 0.0
