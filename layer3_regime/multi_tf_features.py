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


def generate_forward_labels(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray,
                            atr: np.ndarray, horizon: int) -> np.ndarray:
    """
    Generate forward-looking regime labels from OHLC data.

    At each bar i, the label describes the market behaviour over the NEXT
    horizon bars (i+1 .. i+horizon).  No current-bar information leaks
    into the label.

    Classes:
      0 = TRENDING    — directional efficiency > 0.5 over the horizon
      1 = RANGING     — directional efficiency <= 0.3 OR net return tiny
      2 = HIGH_VOL    — future range (max_high - min_low) > 2 * current ATR

    Priority: HIGH_VOL > TRENDING > RANGING (mutually exclusive).

    Parameters
    ----------
    closes, highs, lows : (N,) arrays of OHLC prices.
    atr : (N,) array of ATR values (from extract_features or inline).
    horizon : number of future bars to look ahead.

    Returns
    -------
    labels : (N - horizon,) int64 array.
      labels[i] is the regime label for bar i, based on future bars
      i+1 .. i+horizon.  The last `horizon` bars have no label (NaN).
    """
    n = len(closes)
    labels = np.full(n, -1, dtype=np.int64)  # -1 = unknown (tail)

    for i in range(n - horizon):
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

        # Future range relative to current ATR
        future_range = future_highs.max() - future_lows.min()
        current_atr = atr[i]
        range_ratio = future_range / current_atr if current_atr > 0 else 0.0

        # Assign label with priority: HIGH_VOL > TRENDING > RANGING
        if range_ratio > 2.0:
            labels[i] = 2  # HIGH_VOLATILITY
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
                      horizon: int = None) -> Tuple[np.ndarray, np.ndarray, dict]:
    """
    Extract features AND generate forward-looking labels from OHLC data.

    Returns (X, Y, meta) where:
      X: (M, 4) float32 features aligned with valid label indices
      Y: (M,) int64 forward-looking labels
      meta: dict with raw arrays, vol_75th, start_valid, horizon

    M = N - start_valid - horizon, where start_valid = adx_period*2 + vol_period.
    The last `horizon` bars after start_valid have no label and are excluded.
    """
    X_full, meta_full = extract_features(closes, highs, lows, atr_period, adx_period, vol_period)
    atr_full = meta_full["atr_raw"]  # raw ATR (not normalised) for label generation
    start_valid = meta_full["start_valid"]

    if horizon is None:
        horizon = DEFAULT_HORIZON.get("1m", 10)  # caller should override

    # Generate labels on the FULL array (before feature truncation)
    labels_full = generate_forward_labels(closes, highs, lows, atr_full, horizon)

    # Align: features start at start_valid, labels end at n - horizon
    # We need the intersection: features from start_valid..N-horizon-1
    n = len(closes)
    feat_end = n  # X_full already starts at start_valid
    label_end = n - horizon  # labels are valid up to n-horizon-1
    # X_full has rows 0..(n-start_valid-1), corresponding to bars start_valid..n-1
    # labels_full has rows 0..n-1, valid where labels_full[i] >= 0
    # We need X_full rows where the corresponding bar index < label_end
    # Bar index for X_full row j is: start_valid + j
    # Condition: start_valid + j < label_end  =>  j < label_end - start_valid
    usable = label_end - start_valid
    if usable <= 0:
        raise ValueError(f"Not enough data: n={n}, start_valid={start_valid}, horizon={horizon}")

    X = X_full[:usable]
    Y = labels_full[start_valid:start_valid + usable]

    # Sanity: no -1 labels in the output
    assert np.all(Y >= 0), f"Found {-1} labels in output (alignment bug)"

    # Compute vol_75th from the features' RealVol column for reference
    vol_75th = float(np.percentile(X[:, 2], 75))

    meta = {
        **meta_full,
        "horizon": horizon,
        "usable_samples": usable,
        "vol_75th": vol_75th,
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
