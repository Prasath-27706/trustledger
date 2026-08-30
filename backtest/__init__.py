"""
Phase 10 — TrustLedger Backtesting Engine.

Causally-safe, deterministic, reproducible algorithmic backtesting platform.
BAR_CLOSE is the canonical/default decision timing mode.
"""
from backtest.bar_series import BarSeries, DataValidationReport, GapInfo
from backtest.data_engine import DataEngine
from backtest.replay_core import ReplayCore, ReplayCursor
from backtest.replay_view import ReplayView
from backtest.execution_simulator import (
    ExecutionConfig, ExecutionSimulator, Order, Fill, Position,
    ClosedTrade, PendingOrder,
)
from backtest.portfolio_risk_engine import (
    RiskConfig, PortfolioRiskEngine, AccountState, RiskCheckResult,
    PositionSizer, FixedLotSizer, RiskPercentSizer, KellySizer,
    CompoundingSizer,
)
from backtest.strategy import Strategy, StrategyConfig
from backtest.top_bottom_strategy import TopBottomStrategy
from backtest.trustledger_integration import (
    PredictionProvider, Prediction, EDLPredictionProvider,
    PrecomputedPredictionProvider, SignalFilter,
)
from backtest.runner import (
    BacktestConfig, BacktestRunner, BacktestResults, ExperimentManifest,
    ManifestGenerator,
)
from backtest.analytics import (
    AnalyticsEngine, FinancialMetrics, TradeRecord, SignalAnalysis,
    DisagreementAnalysis, ComparisonTable, PeriodicMetrics,
)
from backtest.experiment import (
    ExperimentRunner, ExperimentResults, ArmResult, ArmConfig,
    RFPredictionProvider, EDLK2PredictionProvider,
)
from backtest.report import ReportGenerator
