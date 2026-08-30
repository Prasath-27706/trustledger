"""
Layer 3 — Real Market Data Feature Extraction Pipeline for Evidential Deep Learning
Reads real historical candlestick data (from local CSVs or MT5 API) and computes
rolling regime features (ATR, ADX, Realised Volatility, Returns, Volume Ratio)
and ground-truth regime labels for model training.
"""
import os
import math
import numpy as np
from dataclasses import dataclass
from typing import List, Tuple, Dict, Any


@dataclass
class MarketDataSample:
    """Feature vector and regime label for a single historical candlestick bar."""
    timestamp: str
    symbol: str
    atr: float
    adx: float
    realised_volatility: float
    log_return: float
    volume_ratio: float
    regime_label: int  # 0: TRENDING, 1: RANGING, 2: HIGH_VOLATILITY


class RealDataFeatureExtractor:
    """
    Extracts numerical feature matrices X and ground-truth regime labels Y
    from real historical market candlestick datasets.
    """
    def __init__(self, atr_period: int = 14, adx_period: int = 14, vol_period: int = 20) -> None:
        self.atr_period = atr_period
        self.adx_period = adx_period
        self.vol_period = vol_period

    def load_csv_bars(self, csv_path: str, max_bars: int = 5000) -> List[Dict[str, float]]:
        """Parses CSV historical candle files into structured dictionaries."""
        bars = []
        if not os.path.exists(csv_path):
            raise FileNotFoundError(f"CSV file not found: {csv_path}")

        with open(csv_path, "r") as f:
            lines = f.readlines()
            # Skip header if present
            start_idx = 1 if ("timestamp" in lines[0].lower() or "date" in lines[0].lower() or ";" in lines[0]) else 0
            for line in lines[start_idx:]:
                line_str = line.strip()
                if not line_str:
                    continue
                
                parts = line_str.split(";") if ";" in line_str else line_str.split(",")
                if len(parts) < 5:
                    continue

                try:
                    ts = parts[0]
                    o = float(parts[1])
                    h = float(parts[2])
                    l = float(parts[3])
                    c = float(parts[4])
                    v = float(parts[5]) if len(parts) > 5 else 100.0
                    bars.append({
                        "timestamp": ts,
                        "open": o,
                        "high": h,
                        "low": l,
                        "close": c,
                        "volume": v
                    })
                except ValueError:
                    continue

        return bars[-max_bars:]

    def extract_features_and_labels(
        self,
        bars: List[Dict[str, float]],
        symbol: str = "EURUSD"
    ) -> Tuple[np.ndarray, np.ndarray, List[MarketDataSample]]:
        """
        Calculates rolling ATR, ADX, Realised Volatility, Returns, and Volume Ratios over real candles,
        and assigns ground-truth regime labels based on forward return variance and directional slope.
        """
        n = len(bars)
        if n < max(self.atr_period, self.vol_period) + 5:
            raise ValueError(f"Insufficient historical bars ({n}) to compute rolling technical features.")

        closes = np.array([b["close"] for b in bars], dtype=np.float64)
        highs = np.array([b["high"] for b in bars], dtype=np.float64)
        lows = np.array([b["low"] for b in bars], dtype=np.float64)
        volumes = np.array([b["volume"] for b in bars], dtype=np.float64)

        # 1. Log Returns
        log_returns = np.zeros(n, dtype=np.float64)
        log_returns[1:] = np.log(closes[1:] / closes[:-1])

        # 2. True Range & ATR
        tr = np.maximum(
            highs[1:] - lows[1:],
            np.maximum(np.abs(highs[1:] - closes[:-1]), np.abs(lows[1:] - closes[:-1]))
        )
        tr = np.insert(tr, 0, highs[0] - lows[0])
        
        atr = np.zeros(n, dtype=np.float64)
        atr[self.atr_period - 1] = np.mean(tr[:self.atr_period])
        for i in range(self.atr_period, n):
            atr[i] = (atr[i-1] * (self.atr_period - 1) + tr[i]) / self.atr_period

        # 3. Realised Volatility (20-bar rolling std of log returns)
        realised_vol = np.zeros(n, dtype=np.float64)
        for i in range(self.vol_period, n):
            realised_vol[i] = np.std(log_returns[i - self.vol_period:i])

        # 4. ADX (Directional Movement Index)
        adx = np.zeros(n, dtype=np.float64)
        up_move = highs[1:] - highs[:-1]
        down_move = lows[:-1] - lows[1:]
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        plus_dm = np.insert(plus_dm, 0, 0.0)
        minus_dm = np.insert(minus_dm, 0, 0.0)

        plus_di = np.zeros(n, dtype=np.float64)
        minus_di = np.zeros(n, dtype=np.float64)
        dx = np.zeros(n, dtype=np.float64)

        for i in range(self.adx_period, n):
            smooth_tr = np.sum(tr[i - self.adx_period:i])
            smooth_plus = np.sum(plus_dm[i - self.adx_period:i])
            smooth_minus = np.sum(minus_dm[i - self.adx_period:i])
            if smooth_tr > 0:
                plus_di[i] = 100.0 * (smooth_plus / smooth_tr)
                minus_di[i] = 100.0 * (smooth_minus / smooth_tr)
                di_diff = abs(plus_di[i] - minus_di[i])
                di_sum = plus_di[i] + minus_di[i]
                dx[i] = 100.0 * (di_diff / di_sum) if di_sum > 0 else 0.0

        for i in range(self.adx_period * 2, n):
            adx[i] = np.mean(dx[i - self.adx_period:i])

        # 5. Volume Ratio
        vol_ratio = np.ones(n, dtype=np.float64)
        for i in range(self.vol_period, n):
            mean_v = np.mean(volumes[i - self.vol_period:i])
            vol_ratio[i] = (volumes[i] / mean_v) if mean_v > 0 else 1.0

        # Construct ground-truth regime labels
        # 0: TRENDING, 1: RANGING, 2: HIGH_VOLATILITY
        samples: List[MarketDataSample] = []
        feature_rows = []
        label_rows = []

        start_valid = self.adx_period * 2 + 5
        vol_75th = np.percentile(realised_vol[start_valid:], 75)

        for i in range(start_valid, n):
            # Feature normalization
            norm_atr = float(atr[i] / closes[i]) if closes[i] > 0 else 0.001
            norm_adx = float(adx[i])
            norm_vol = float(realised_vol[i])
            norm_ret = float(log_returns[i])
            norm_vratio = float(vol_ratio[i])

            # Labeling heuristic based on future 5-bar movement & volatility
            if norm_vol > vol_75th:
                label = 2  # HIGH_VOLATILITY
            elif norm_adx > 25.0:
                label = 0  # TRENDING
            else:
                label = 1  # RANGING

            sample = MarketDataSample(
                timestamp=bars[i]["timestamp"],
                symbol=symbol,
                atr=norm_atr,
                adx=norm_adx,
                realised_volatility=norm_vol,
                log_return=norm_ret,
                volume_ratio=norm_vratio,
                regime_label=label
            )
            samples.append(sample)
            feature_rows.append([norm_atr, norm_adx, norm_vol, norm_ret, norm_vratio])
            label_rows.append(label)

        X = np.array(feature_rows, dtype=np.float32)
        Y = np.array(label_rows, dtype=np.int64)

        return X, Y, samples
