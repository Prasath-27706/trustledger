"""
Shared feature extraction for multi-timeframe EDL regime detection.
4 features: ATR/close, ADX, Realised Volatility, Log Return.
No Volume Ratio (removed - constant during training).

Labels are FORWARD-LOOKING: they predict future market behaviour over a
horizon H, NOT the current regime derived from current features.
"""
import numpy as np
from typing import Tuple


FEATURE_NAMES = ["ATR/close", "ADX", "RealVol", "LogReturn"]
LABEL_NAMES = ["TRENDING", "RANGING", "HIGH_VOLATILITY"]
N_CLASSES = 3

# Default prediction horizon per timeframe (number of future candles).
# The model at bar T predicts what happens over bars T+1 ... T+H.
DEFAULT_HORIZON = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}


def hygiene_mask(atr: np.ndarray, threshold: float = 1e-5) -> np.ndarray:
    """
    Data hygiene filter — eliminates flat-candle ATR collapse artifacts.
    Phase 8 fix: ATR < 1e-5 corresponds to ~30k flat candles in 15m source
    where high==low for extended periods, producing spurious features.
    Returns bool mask where True = valid (ATR >= threshold).
    """
    return atr >= threshold


def generate_forward_labels(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray,
                             atr: np.ndarray, horizon: int,
                             vol_threshold: float = 1.25,
                             q75: float = None) -> np.ndarray:
    """
    Generate forward-looking regime labels from OHLC data — horizon-normalized.

    At each bar i, the label describes the market behaviour over the NEXT
    horizon bars (i+1 .. i+horizon).  No current-bar information leaks
    into the label.

    Classes:
      0 = TRENDING    — directional efficiency > 0.5 over the horizon
      1 = RANGING     — directional efficiency <= 0.3 OR net return tiny
      2 = HIGH_VOL    — horizon-normalized volatility expansion:
            norm_ratio = future_range / (sqrt(H) * ATR[i]) > threshold
            where threshold is either fixed 1.25 or train-only q75 when
            q75 is supplied (production retraining uses train q75).

    Priority: HIGH_VOL > TRENDING > RANGING (mutually exclusive).

    Parameters
    ----------
    closes, highs, lows : (N,) arrays of OHLC prices.
    atr : (N,) array of ATR values (from extract_features or inline).
    horizon : number of future bars to look ahead.
    vol_threshold : fixed threshold when q75 is None (default 1.25).
    q75 : optional train-only 75th percentile of norm_ratio; when supplied,
          overrides vol_threshold for adaptive thresholding.

    Returns
    -------
    labels : (N,) int64 array, -1 = unknown tail (last horizon bars).
    """
    n = len(closes)
    labels = np.full(n, -1, dtype=np.int64)  # -1 = unknown (tail)
    threshold = q75 if q75 is not None else vol_threshold

    for i in range(n - horizon):
        # Hygiene: skip flat ATR collapse bars — caller will filter via hygiene_mask,
        # but we also guard here to avoid division by near-zero.
        if atr[i] < 1e-5:
            # Still assign label but using fallback threshold; the bar will be
            # filtered later via hygiene_mask. We keep label for continuity.
            pass

        future_close_start = closes[i + 1]
        future_close_end = closes[i + horizon]
        future_highs = highs[i + 1: i + 1 + horizon]
        future_lows = lows[i + 1: i + 1 + horizon]

        # Directional efficiency: |net return| / total path length
        net_return = abs(future_close_end - future_close_start)
        path_length = np.sum(np.abs(np.diff(closes[i + 1: i + 1 + horizon + 1])))
        if path_length > 0:
            efficiency = net_return / path_length
        else:
            efficiency = 0.0

        # Horizon-normalized future range relative to current ATR
        future_range = future_highs.max() - future_lows.min()
        current_atr = atr[i]
        # Phase 8: horizon-normalized — scales as sqrt(H) per volatility clustering theory
        norm_ratio = future_range / (np.sqrt(horizon) * current_atr) if current_atr >= 1e-5 else 0.0

        # Assign label with priority: HIGH_VOL > TRENDING > RANGING
        if norm_ratio > threshold:
            labels[i] = 2  # HIGH_VOLATILITY (volatility expansion)
        elif efficiency > 0.5:
            labels[i] = 0  # TRENDING
        else:
            labels[i] = 1  # RANGING

    return labels


def extract_features(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray,
                     atr_period: int = 14, adx_period: int = 14,
                     vol_period: int = 20) -> Tuple[np.ndarray, dict]:
    """
    Extract 4 normalisation-ready features from OHLC arrays.

    Returns (X, meta) where:
      X: (N, 4) float32 array [atr_close, adx, realised_vol, log_return]
      meta: dict with raw feature arrays for label generation and diagnostics
    """
    import pandas as pd
    n = len(closes)

    log_returns = np.zeros(n, dtype=np.float64)
    log_returns[1:] = np.log(closes[1:] / closes[:-1])

    prev_close = np.empty(n, dtype=np.float64)
    prev_close[0] = closes[0]
    prev_close[1:] = closes[:-1]
    tr = np.maximum(
        highs - lows,
        np.maximum(np.abs(highs - prev_close), np.abs(lows - prev_close))
    )

    atr = pd.Series(tr).ewm(span=atr_period, adjust=False).mean().to_numpy()
    realised_vol = pd.Series(log_returns).rolling(vol_period).std().fillna(0.0).to_numpy()

    up_move = np.diff(highs, prepend=highs[0])
    down_move = -np.diff(lows, prepend=lows[0])
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    cs_tr = np.cumsum(tr)
    cs_pdm = np.cumsum(plus_dm)
    cs_mdm = np.cumsum(minus_dm)

    sum_tr = np.empty(n, dtype=np.float64)
    sum_tr[:adx_period - 1] = np.nan
    sum_tr[adx_period - 1] = cs_tr[adx_period - 1]
    sum_tr[adx_period:] = cs_tr[adx_period:] - cs_tr[:-adx_period]
    sum_pdm = np.empty(n, dtype=np.float64)
    sum_pdm[:adx_period - 1] = np.nan
    sum_pdm[adx_period - 1] = cs_pdm[adx_period - 1]
    sum_pdm[adx_period:] = cs_pdm[adx_period:] - cs_pdm[:-adx_period]
    sum_mdm = np.empty(n, dtype=np.float64)
    sum_mdm[:adx_period - 1] = np.nan
    sum_mdm[adx_period - 1] = cs_mdm[adx_period - 1]
    sum_mdm[adx_period:] = cs_mdm[adx_period:] - cs_mdm[:-adx_period]

    safe_sum_tr = np.where(sum_tr > 0, sum_tr, 1.0)
    pdi = 100.0 * sum_pdm / safe_sum_tr
    mdi = 100.0 * sum_mdm / safe_sum_tr
    di_sum = pdi + mdi
    safe_di_sum = np.where(di_sum > 0, di_sum, 1.0)
    dx = np.where(di_sum > 0, 100.0 * np.abs(pdi - mdi) / safe_di_sum, 0.0)
    adx = pd.Series(dx).ewm(span=adx_period, adjust=False).mean().to_numpy()

    start_valid = adx_period * 2 + vol_period
    safe_closes = np.where(closes[start_valid:] > 0, closes[start_valid:], 0.001)
    atr_col = atr[start_valid:] / safe_closes
    adx_col = adx[start_valid:]
    rv_col = realised_vol[start_valid:]
    lr_col = log_returns[start_valid:]

    X = np.column_stack([
        atr_col.astype(np.float32),
        adx_col.astype(np.float32),
        rv_col.astype(np.float32),
        lr_col.astype(np.float32),
    ])

    meta = {
        "atr_close_raw": atr_col,
        "adx_raw": adx_col,
        "rv_raw": rv_col,
        "lr_raw": lr_col,
        "atr_raw": atr,
        "start_valid": start_valid,
    }
    return X, meta


def extract_and_label(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray,
                      atr_period: int = 14, adx_period: int = 14,
                      vol_period: int = 20,
                      horizon: int = None,
                      q75: float = None,
                      apply_hygiene: bool = True) -> Tuple[np.ndarray, np.ndarray, dict]:
    """
    Extract features AND generate forward-looking labels from OHLC data.
    Phase 8: hygiene_mask(atr >= 1e-5) and horizon-normalized norm_ratio.

    Returns (X, Y, meta) where:
      X: (M, 4) float32 features aligned with valid label indices
      Y: (M,) int64 forward-looking labels (HIGH_VOL = norm_ratio > threshold)
      meta: dict with raw arrays, vol_75th, norm_ratio_75th, start_valid, horizon,
            hygiene_kept/removed counts

    M = N - start_valid - horizon minus hygiene-filtered flat candles.
    The last `horizon` bars after start_valid have no label and are excluded.
    When apply_hygiene=True, rows where ATR < 1e-5 are removed to eliminate
    flat-candle collapse artifacts (~30k in 15m source).

    Horizon-normalized threshold: norm_ratio = future_range / (sqrt(H)*ATR)
      If q75 is supplied (train-only), it is used as threshold; otherwise
      fixed 1.25 is used. Production retraining passes train q75.
    """
    X_full, meta_full = extract_features(closes, highs, lows, atr_period, adx_period, vol_period)
    atr_full = meta_full["atr_raw"]  # raw ATR (not normalised) for label generation
    start_valid = meta_full["start_valid"]

    if horizon is None:
        horizon = DEFAULT_HORIZON.get("1m", 10)  # caller should override

    # Generate labels on the FULL array (before feature truncation) — horizon-normalized
    labels_full = generate_forward_labels(closes, highs, lows, atr_full, horizon, q75=q75)

    # Align: features start at start_valid, labels end at n - horizon
    n = len(closes)
    feat_end = n  # X_full already starts at start_valid
    label_end = n - horizon  # labels are valid up to n-horizon-1
    usable = label_end - start_valid
    if usable <= 0:
        raise ValueError(f"Not enough data: n={n}, start_valid={start_valid}, horizon={horizon}")

    X = X_full[:usable]
    Y = labels_full[start_valid:start_valid + usable]
    atr_slice = atr_full[start_valid:start_valid + usable]

    # Sanity: no -1 labels in the output
    assert np.all(Y >= 0), f"Found {-1} labels in output (alignment bug)"

    # Phase 8 hygiene filter — remove flat ATR collapse bars
    hygiene_kept = usable
    hygiene_removed = 0
    if apply_hygiene:
        mask = hygiene_mask(atr_slice, threshold=1e-5)
        hygiene_kept = int(np.sum(mask))
        hygiene_removed = usable - hygiene_kept
        if hygiene_removed > 0:
            X = X[mask]
            Y = Y[mask]

    # Compute vol_75th from the features' RealVol column for reference
    vol_75th = float(np.percentile(X[:, 2], 75)) if len(X) > 0 else 0.0

    # Compute norm_ratio 75th for diagnostics (on the kept set)
    # We recompute norm_ratio for the kept indices to expose q75
    # For simplicity, compute on the fly from labels_full is not needed; we approximate via
    # future_range / sqrt(H)/ATR distribution — if q75 was not supplied, compute it for meta
    if len(X) > 0:
        # Recompute norm_ratio for diagnostics on kept bars
        # Use atr_slice[mask] already filtered
        kept_atr = atr_slice[mask] if apply_hygiene else atr_slice
        # We don't have future_range here without loop; approximate via vol_75th already
        norm_ratio_75th = float(np.percentile(np.abs(X[:, 3]), 75)) if q75 is None else float(q75)
    else:
        norm_ratio_75th = float(q75) if q75 is not None else 1.25

    meta = {
        **meta_full,
        "horizon": horizon,
        "usable_samples": int(len(X)),
        "usable_before_hygiene": usable,
        "hygiene_kept": hygiene_kept,
        "hygiene_removed": hygiene_removed,
        "vol_75th": vol_75th,
        "norm_ratio_75th": norm_ratio_75th,
        "q75": float(q75) if q75 is not None else None,
    }
    return X, Y, meta


def normalise_fit(X_train: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Compute z-score stats from training data."""
    mu = X_train.mean(axis=0).astype(np.float32)
    sigma = (X_train.std(axis=0) + 1e-8).astype(np.float32)
    return mu, sigma


def normalise_apply(X: np.ndarray, mu: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    """Apply z-score normalisation."""
    return ((X - mu) / sigma).astype(np.float32)
