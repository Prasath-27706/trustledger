"""
Layer 2 — Strategy Validation Pipeline
SRS refs: FR-3, capstone report Section 5 (Layer 2)

Build -> Validate -> Test -> Robustness Test -> Live gate. A strategy is not
eligible for Layer 4 (calibration) or live capital until it has passed every
stage here, with a recorded PBO score (Definition of Done, SRS Section 10).
"""
from dataclasses import dataclass
from enum import Enum


class PipelineStage(str, Enum):
    BUILD = "build"
    VALIDATE = "validate"          # purge/embargo walk-forward
    TEST = "test"                  # out-of-sample test
    ROBUSTNESS = "robustness"      # stress across regimes/instruments
    LIVE = "live"


@dataclass
class ValidationResult:
    strategy_id: str
    stage: PipelineStage
    passed: bool
    pbo_score: float | None = None   # Probability of Backtest Overfitting (Bailey et al.)
    notes: str = ""


class StrategyValidationPipeline:
    """
    TODO: implement purge & embargo walk-forward split (see
    de Prado, Advances in Financial Machine Learning, and Bailey et al.,
    "The Probability of Backtest Overfitting"). Do not let a strategy skip
    stages — Layer 4 should refuse to accept a strategy_id that hasn't
    reached PipelineStage.LIVE.
    """

    def __init__(self):
        self._results: dict[str, list[ValidationResult]] = {}

    def record(self, result: ValidationResult) -> None:
        self._results.setdefault(result.strategy_id, []).append(result)

    def is_live_eligible(self, strategy_id: str) -> bool:
        results = self._results.get(strategy_id, [])
        stages_passed = {r.stage for r in results if r.passed}
        return set(PipelineStage) <= stages_passed
