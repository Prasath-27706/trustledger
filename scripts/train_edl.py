#!/usr/bin/env python3
"""
Training script for the TrustLedger EDL Regime Classifier.

Fetches real MT5 historical data via the bridge, extracts features,
trains the Dirichlet Evidential Deep Learning model, and saves weights.

Usage:
    python scripts/train_edl.py                    # default: 10 symbols, 2000 bars each
    python scripts/train_edl.py --bars 5000        # more history per symbol
    python scripts/train_edl.py --symbols EURUSD GBPUSD USDJPY  # specific symbols
    python scripts/train_edl.py --epochs 200       # more epochs
"""
import os
import sys
import json
import time
import logging
import argparse
import numpy as np

# Add project root to path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, PROJECT_ROOT)

from layer3_regime.real_data_pipeline import RealDataFeatureExtractor
from layer3_regime.edl_loss_trainer import DirichletEvidentialModel, train_model

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("train_edl")

# Default symbols to train on (major FX, metals, indices)
DEFAULT_SYMBOLS = [
    "EURUSD.m", "GBPUSD.m", "USDJPY.m", "AUDUSD.m",
    "XAUUSD.m", "US30.std", "US500.std", "US100.std",
]

BRIDGE_URL = os.getenv("MT5_BRIDGE_URL", "http://localhost:8001")


def fetch_bars(symbol: str, timeframe: str = "1m", count: int = 2000) -> list:
    """Fetch historical bars from MT5 bridge."""
    import httpx
    try:
        r = httpx.get(
            f"{BRIDGE_URL}/history",
            params={"symbol": symbol, "timeframe": timeframe, "count": count},
            timeout=15.0,
        )
        if r.status_code == 200:
            data = r.json()
            if data.get("status") == "success":
                return data.get("bars", [])
    except Exception as e:
        logger.warning(f"Failed to fetch {symbol}: {e}")
    return []


def collect_training_data(
    symbols: list,
    bars_per_symbol: int = 2000,
    timeframe: str = "1m",
) -> tuple:
    """
    Fetch real data from all symbols, extract features and labels.
    Returns (X_all, Y_all, sample_count_per_symbol).
    """
    extractor = RealDataFeatureExtractor()
    all_X = []
    all_Y = []
    stats = {}

    for sym in symbols:
        logger.info(f"Fetching {bars_per_symbol} bars for {sym}...")
        bars = fetch_bars(sym, timeframe, bars_per_symbol)
        if len(bars) < 100:
            logger.warning(f"  {sym}: only {len(bars)} bars, skipping")
            stats[sym] = 0
            continue

        try:
            X, Y, samples = extractor.extract_features_and_labels(bars, symbol=sym)
            all_X.append(X)
            all_Y.append(Y)
            stats[sym] = len(X)
            logger.info(f"  {sym}: {len(X)} samples extracted")
        except Exception as e:
            logger.warning(f"  {sym}: extraction failed: {e}")
            stats[sym] = 0

        time.sleep(0.2)  # be gentle to the bridge

    if not all_X:
        raise RuntimeError("No training data collected from any symbol")

    X_all = np.concatenate(all_X, axis=0)
    Y_all = np.concatenate(all_Y, axis=0)
    return X_all, Y_all, stats


def normalize_features(X_train: np.ndarray, X_val: np.ndarray = None) -> tuple:
    """Z-score normalize features (fit on train, apply to both)."""
    mu = np.mean(X_train, axis=0)
    sigma = np.std(X_train, axis=0) + 1e-8
    X_train_norm = (X_train - mu) / sigma
    X_val_norm = (X_val - mu) / sigma if X_val is not None else None

    # Save normalization stats
    norm_path = os.path.join(PROJECT_ROOT, "models", "edl_norm_stats.npz")
    os.makedirs(os.path.dirname(norm_path), exist_ok=True)
    np.savez(norm_path, mu=mu, sigma=sigma)
    logger.info(f"Normalization stats saved to {norm_path}")
    return X_train_norm, X_val_norm, mu, sigma


def main():
    parser = argparse.ArgumentParser(description="Train TrustLedger EDL Regime Classifier")
    parser.add_argument("--symbols", nargs="*", default=None, help="Symbols to train on")
    parser.add_argument("--bars", type=int, default=2000, help="Historical bars per symbol")
    parser.add_argument("--timeframe", type=str, default="1m", help="MT5 timeframe")
    parser.add_argument("--epochs", type=int, default=100, help="Training epochs")
    parser.add_argument("--batch-size", type=int, default=64, help="Mini-batch size")
    parser.add_argument("--lr", type=float, default=0.005, help="Learning rate")
    parser.add_argument("--patience", type=int, default=15, help="Early stopping patience")
    parser.add_argument("--hidden", type=int, default=16, help="Hidden layer dimension")
    parser.add_argument("--val-split", type=float, default=0.15, help="Validation split ratio")
    args = parser.parse_args()

    symbols = args.symbols or DEFAULT_SYMBOLS
    weights_path = os.path.join(PROJECT_ROOT, "models", "_archive_3class", "edl_weights.npz")

    logger.info("=" * 60)
    logger.info("TrustLedger EDL Regime Classifier — Training")
    logger.info(f"Symbols: {symbols}")
    logger.info(f"Bars per symbol: {args.bars}")
    logger.info(f"Timeframe: {args.timeframe}")
    logger.info("=" * 60)

    # 1. Collect training data
    X_all, Y_all, stats = collect_training_data(symbols, args.bars, args.timeframe)
    logger.info(f"Total samples: {X_all.shape[0]}  Features: {X_all.shape[1]}")
    for sym, count in stats.items():
        logger.info(f"  {sym}: {count} samples")

    # 2. Split train/val
    N = X_all.shape[0]
    perm = np.random.permutation(N)
    X_all = X_all[perm]
    Y_all = Y_all[perm]
    val_size = max(1, int(N * args.val_split))
    X_train, X_val = X_all[:-val_size], X_all[-val_size:]
    Y_train, Y_val = Y_all[:-val_size], Y_all[-val_size:]
    logger.info(f"Train: {X_train.shape[0]}  Val: {X_val.shape[0]}")

    # 3. Normalize features
    X_train_norm, X_val_norm, mu, sigma = normalize_features(X_train, X_val)

    # 4. Create model
    model = DirichletEvidentialModel(
        input_dim=5,
        hidden_dim=args.hidden,
        num_classes=3,
        seed=42,
    )

    # 5. Train
    logger.info("Starting training...")
    t0 = time.time()
    result = train_model(
        model,
        X_train_norm, Y_train,
        X_val_norm, Y_val,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        kl_weight=0.1,
        patience=args.patience,
        weights_path=weights_path,
        verbose=True,
    )
    elapsed = time.time() - t0

    # 6. Report
    logger.info("=" * 60)
    logger.info("Training complete!")
    logger.info(f"Time: {elapsed:.1f}s")
    logger.info(f"Best epoch: {result.best_epoch}/{result.total_epochs}")
    logger.info(f"Best val loss: {result.best_val_loss:.6f}")
    logger.info(f"Final train accuracy: {result.final_train_metrics.accuracy:.3f}")
    logger.info(f"Final train epistemic_u: {result.final_train_metrics.mean_epistemic_u:.4f}")
    if result.final_val_metrics:
        logger.info(f"Final val accuracy: {result.final_val_metrics.accuracy:.3f}")
        logger.info(f"Final val epistemic_u: {result.final_val_metrics.mean_epistemic_u:.4f}")
    logger.info(f"Weights saved to: {weights_path}")
    logger.info("=" * 60)

    # 7. Quick sanity check: predict on a few samples
    logger.info("Sanity check — predictions on last 5 training samples:")
    X_check = X_train_norm[-5:]
    Y_check = Y_train[-5:]
    alphas, probs, u = model.predict(X_check)
    regime_names = ["TRENDING", "RANGING", "HIGH_VOL"]
    for i in range(5):
        pred = np.argmax(probs[i])
        logger.info(
            f"  Sample {i}: pred={regime_names[pred]} "
            f"true={regime_names[Y_check[i]]} "
            f"u={u[i]:.4f} "
            f"probs=[{probs[i][0]:.3f}, {probs[i][1]:.3f}, {probs[i][2]:.3f}]"
        )


if __name__ == "__main__":
    main()
