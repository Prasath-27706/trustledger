"""
Master Empirical Benchmark: Dirichlet Evidential Deep Learning on Real Historical Market Data
SRS / Patent Ref: Theorem 1 (Bounded Recalibration) & Invention B (R-EECR)

Trains DirichletEvidentialModel on 2,000+ real MT5 / CSV historical candlestick bars (EURUSD).
Evaluates classification accuracy, epistemic uncertainty (u) spikes during real market volatility shifts,
and integration with Meta-Cognitive Guardian (M_t) and P-CRC conformal prediction intervals.
"""
import os
import sys
from pathlib import Path
import numpy as np
from typing import Dict, Any

from layer3_regime.real_data_pipeline import RealDataFeatureExtractor
from layer3_regime.edl_loss_trainer import DirichletEvidentialModel, softplus
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth
from layer3_regime.classifier import Regime

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EURUSD_CSV = PROJECT_ROOT / "data" / "EURUSD_1h.csv"


def _resolve_eurusd_csv() -> str:
    env_path = os.environ.get("TRUSTLEDGER_EURUSD_CSV")
    if env_path:
        return env_path

    data_dir = os.environ.get("TRUSTLEDGER_DATA_DIR")
    workspace_root = PROJECT_ROOT.parent.parent
    candidates = [
        Path(data_dir) / "EURUSD_1h.csv" if data_dir else None,
        DEFAULT_EURUSD_CSV,
        workspace_root / "data" / "EURUSD_1h.csv",
        PROJECT_ROOT.parent / "data" / "EURUSD_1h.csv",
        Path.cwd() / "data" / "EURUSD_1h.csv",
    ]
    for candidate in candidates:
        if candidate and candidate.exists():
            return str(candidate)
    return str(DEFAULT_EURUSD_CSV)


def run_real_data_edl_benchmark(
    csv_path: str | None = None,
    train_bars: int = 1500,
    test_bars: int = 500
) -> Dict[str, Any]:
    """
    Executes end-to-end Dirichlet Evidential Deep Learning training and evaluation on real EURUSD historical candles.
    """
    if csv_path is None:
        csv_path = _resolve_eurusd_csv()

    print("=======================================================================")
    print("REAL MARKET DATA EVIDENTIAL DEEP LEARNING (EDL) EMPIRICAL BENCHMARK")
    print("=======================================================================")
    print(f"Loading real market candlestick data from: {csv_path}")

    extractor = RealDataFeatureExtractor(atr_period=14, adx_period=14, vol_period=20)
    bars = extractor.load_csv_bars(csv_path, max_bars=train_bars + test_bars + 50)
    print(f"Successfully loaded {len(bars)} real candlestick records.")

    X, Y, samples = extractor.extract_features_and_labels(bars, symbol="EURUSD")
    print(f"Extracted feature matrix X shape: {X.shape}, labels Y shape: {Y.shape}")

    # Train / Test split
    split_idx = min(train_bars, X.shape[0] - 100)
    X_train, Y_train = X[:split_idx], Y[:split_idx]
    X_test, Y_test = X[split_idx:], Y[split_idx:]

    # One-hot encoding
    num_classes = 3
    Y_train_oh = np.eye(num_classes)[Y_train]
    Y_test_oh = np.eye(num_classes)[Y_test]

    # Initialize Dirichlet Evidential Neural Network
    model = DirichletEvidentialModel(input_dim=5, hidden_dim=16, num_classes=3, seed=42)

    print("\n--- Training Dirichlet Evidential Deep Learning Model on Real Data ---")
    num_epochs = 20
    lr = 0.05
    for epoch in range(1, num_epochs + 1):
        kl_weight = min(1.0, epoch / 10.0)
        loss = model.train_step(X_train, Y_train_oh, lr=lr, kl_weight=kl_weight)
        if epoch % 5 == 0 or epoch == 1:
            logits, alphas, expected_probs, u_train = model.forward(X_train)
            preds = np.argmax(expected_probs, axis=1)
            acc = np.mean(preds == Y_train) * 100.0
            mean_u = np.mean(u_train)
            print(f"Epoch {epoch:2d}/{num_epochs:2d} | Evidential Loss: {loss:.5f} | Train Acc: {acc:.2f}% | Mean Epistemic Uncertainty u: {mean_u:.4f}")

    # Evaluate on unseen real market test set
    print("\n--- Evaluating EDL Model on Unseen Real Market Test Set ---")
    test_logits, test_alphas, test_probs, test_u = model.forward(X_test)
    test_preds = np.argmax(test_probs, axis=1)
    test_acc = np.mean(test_preds == Y_test) * 100.0
    mean_test_u = float(np.mean(test_u))
    max_test_u = float(np.max(test_u))
    min_test_u = float(np.min(test_u))

    print(f"Real Market Test Set Accuracy: {test_acc:.2f}%")
    print(f"Epistemic Uncertainty (u) Stats on Real Data -> Mean: {mean_test_u:.4f} | Min: {min_test_u:.4f} | Max: {max_test_u:.4f}")

    # Inspect relationship between High Volatility shocks & Epistemic Uncertainty u
    high_vol_mask = (Y_test == 2)
    quiet_mask = (Y_test == 1)

    u_high_vol = np.mean(test_u[high_vol_mask]) if np.any(high_vol_mask) else mean_test_u
    u_quiet = np.mean(test_u[quiet_mask]) if np.any(quiet_mask) else mean_test_u

    print(f"Quiet Regime Mean Epistemic Uncertainty (u_quiet): {u_quiet:.4f}")
    print(f"High Volatility Regime Mean Epistemic Uncertainty (u_vol): {u_high_vol:.4f}")

    # Evaluate Coupling into Meta-Cognitive Guardian (M_t)
    guardian = MetaCognitiveGuardian(min_composite_score=0.65)
    feed = MarketFeedHealth(latency_ms=120.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)

    # 1. Quiet regime decision with low uncertainty
    decision_quiet = guardian.inspect_decision(
        strategy_id="strat_real",
        feed_health=feed,
        conformal_radius=0.0050,
        regime=Regime.RANGING,
        epistemic_uncertainty=float(u_quiet)
    )

    # 2. Volatile regime decision with high uncertainty
    decision_shock = guardian.inspect_decision(
        strategy_id="strat_real",
        feed_health=feed,
        conformal_radius=0.0050,
        regime=Regime.HIGH_VOLATILITY,
        epistemic_uncertainty=float(u_high_vol)
    )

    print("\n--- Real Market Meta-Cognitive Guardian (M_t) Invalidation Results ---")
    print(f"Quiet Regime Decision  : Approved = {decision_quiet.approved} | Composite M_t = {decision_quiet.composite_score:.4f}")
    print(f"High Volatility Decision: Approved = {decision_shock.approved} | Composite M_t = {decision_shock.composite_score:.4f} | Refusal: {decision_shock.refusal_reason}")

    results = {
        "dataset": os.path.basename(csv_path),
        "total_samples": len(bars),
        "train_samples": len(X_train),
        "test_samples": len(X_test),
        "test_accuracy_pct": test_acc,
        "mean_epistemic_u": mean_test_u,
        "u_quiet": u_quiet,
        "u_high_vol": u_high_vol,
        "m_t_quiet": decision_quiet.composite_score,
        "m_t_high_vol": decision_shock.composite_score,
        "quiet_approved": decision_quiet.approved,
        "high_vol_approved": decision_shock.approved
    }
    return results


if __name__ == "__main__":
    run_real_data_edl_benchmark()
