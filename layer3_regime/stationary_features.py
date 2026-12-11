"""
Unified Causal Stationary OHLCV Feature Extractor (19 features, zero lookahead).

Single shared implementation used identically by:
  - offline BarEDL training (vectorized / batch extraction)
  - runtime MechanismChain / ReplayEngine / RealtimeExecutionPipeline (O(1) stream)

Every feature is dimensionless (volatility-normalized, relative log-ratios,
causal z-scores, bounded efficiencies, and UTC cyclic session time) so a model
generalizes across price scales ($600 -> $4,500 gold, 1.05 EURUSD) and regimes.
"""
from __future__ import annotations

import math
from collections import deque
from datetime import datetime, timezone
from typing import Deque, Optional, Sequence, Tuple

import numpy as np

FEATURE_NAMES_19F: Tuple[str, ...] = (
    "atr_z240",
    "rv_z240",
    "rv6_120",
    "atr6_48",
    "park14_48",
    "adx14_scaled",
    "eff10",
    "eff24",
    "ret3_rv",
    "ret6_rv",
    "range_atr",
    "dist_hi24",
    "dist_lo24",
    "z_ema24",
    "body_ratio",
    "vol_ratio",
    "sin_hr",
    "cos_hr",
    "london_ny",
)
N_FEATURES_19F: int = len(FEATURE_NAMES_19F)
MIN_WARMUP_BARS: int = 50

_LN2_4: float = 4.0 * math.log(2.0)
_TWO_PI_24: float = (2.0 * math.pi) / 24.0


def utc_hour_from_timestamp(ts: object) -> float:
    """Extract UTC hour [0..23] deterministically from a bar timestamp."""
    s = str(ts or "").strip()
    if len(s) >= 13 and s[10] in (" ", "T") and s[11:13].isdigit():
        # Fast path for standard ISO/MT5 'YYYY-MM-DD HH:MM:SS' when no tz suffix shifts hour
        if len(s) == 19 or (len(s) > 19 and s[19:] in ("Z", "+00:00", "+0000", "-00:00")):
            return float(int(s[11:13]) % 24)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.fromisoformat(s.replace(" ", "T"))
        except ValueError:
            return 0.0
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return float(dt.hour)


class StationaryFeatureStream:
    """Strictly causal O(1)-amortized incremental 19-D feature extractor.

    Produces values numerically identical (bar-for-bar) to
    `extract_stationary_features_batch`.
    """

    def __init__(self, min_warmup: int = MIN_WARMUP_BARS) -> None:
        self.min_warmup = int(min_warmup)
        self.reset()

    def reset(self) -> None:
        self.count: int = 0
        self._prev_close: float = 0.0
        self._prev_high: float = 0.0
        self._prev_low: float = 0.0

        # Wilder ATR14 & ADX14 scalars
        self._tr_init: list[float] = []
        self._pdm_init: list[float] = []
        self._mdm_init: list[float] = []
        self._dx_init: list[float] = []
        self._atr14: float = 0.0
        self._spdm: float = 0.0
        self._smdm: float = 0.0
        self._adx14: float = 0.0

        # EWM scalars (adjust=False)
        self._atr6: float = 0.0
        self._atr48: float = 0.0
        self._ema24: float = 0.0
        self._vol_ema48: float = 0.0

        # Bounded trailing buffers
        self._closes: Deque[float] = deque(maxlen=25)
        self._abs_dcloses: Deque[float] = deque(maxlen=24)
        self._highs24: Deque[float] = deque(maxlen=24)
        self._lows24: Deque[float] = deque(maxlen=24)
        self._lrs: Deque[float] = deque(maxlen=120)
        self._lrs_prev14: Deque[float] = deque(maxlen=15)
        self._hl_sq: Deque[float] = deque(maxlen=48)
        self._atr_rel_hist: Deque[float] = deque(maxlen=240)
        self._rv14_hist: Deque[float] = deque(maxlen=240)

        self._last_features: Optional[np.ndarray] = None
        self._last_atr14: float = 0.0
        self._last_adx14: float = 0.0
        self._last_rv14: float = 0.0

    @property
    def atr14(self) -> float:
        return self._last_atr14

    @property
    def adx14(self) -> float:
        return self._last_adx14

    @property
    def rv14(self) -> float:
        return self._last_rv14

    def current(self) -> Optional[np.ndarray]:
        """Read-only copy of the latest computed 19-D vector (or None during warmup)."""
        if self._last_features is None:
            return None
        return self._last_features.copy()

    def push_bar(self, bar) -> Optional[np.ndarray]:
        """Advance state with an OHLCVBar or dict-like bar."""
        if isinstance(bar, dict):
            return self.push(
                open_p=float(bar["open"]),
                high_p=float(bar["high"]),
                low_p=float(bar["low"]),
                close_p=float(bar["close"]),
                volume=float(bar.get("volume", 100.0) or 1.0),
                timestamp=bar.get("timestamp", ""),
            )
        return self.push(
            open_p=float(bar.open),
            high_p=float(bar.high),
            low_p=float(bar.low),
            close_p=float(bar.close),
            volume=float(getattr(bar, "volume", 100.0) or 1.0),
            timestamp=getattr(bar, "timestamp", ""),
        )

    def push(
        self,
        open_p: float,
        high_p: float,
        low_p: float,
        close_p: float,
        volume: float = 100.0,
        timestamp: object = "",
    ) -> Optional[np.ndarray]:
        i = self.count
        o = float(open_p)
        h = float(high_p)
        l = float(low_p)
        c = float(close_p)
        v = max(float(volume), 1.0)

        if i == 0:
            lr1 = 0.0
            tr = h - l
            pdm = 0.0
            mdm = 0.0
            self._atr6 = tr
            self._atr48 = tr
            self._ema24 = c
            self._vol_ema48 = v
        else:
            lr1 = math.log(max(c, 1e-4) / max(self._prev_close, 1e-4))
            tr = max(h - l, abs(h - self._prev_close), abs(l - self._prev_close))
            up = h - self._prev_high
            dn = self._prev_low - l
            pdm = up if (up > dn and up > 0.0) else 0.0
            mdm = dn if (dn > up and dn > 0.0) else 0.0
            a6 = 2.0 / 7.0
            a48 = 2.0 / 49.0
            a24 = 2.0 / 25.0
            self._atr6 = a6 * tr + (1.0 - a6) * self._atr6
            self._atr48 = a48 * tr + (1.0 - a48) * self._atr48
            self._ema24 = a24 * c + (1.0 - a24) * self._ema24
            self._vol_ema48 = a48 * v + (1.0 - a48) * self._vol_ema48

        # Wilder ATR14 & ADX14
        if i < 13:
            self._tr_init.append(tr)
            self._pdm_init.append(pdm)
            self._mdm_init.append(mdm)
        elif i == 13:
            self._tr_init.append(tr)
            self._pdm_init.append(pdm)
            self._mdm_init.append(mdm)
            self._atr14 = sum(self._tr_init) / 14.0
            self._spdm = sum(self._pdm_init) / 14.0
            self._smdm = sum(self._mdm_init) / 14.0
        else:
            self._atr14 = (self._atr14 * 13.0 + tr) / 14.0
            self._spdm = (self._spdm * 13.0 + pdm) / 14.0
            self._smdm = (self._smdm * 13.0 + mdm) / 14.0
            safe_atr_adx = max(self._atr14, 1e-6)
            pdi = 100.0 * (self._spdm / safe_atr_adx)
            mdi = 100.0 * (self._smdm / safe_atr_adx)
            dx = 100.0 * abs(pdi - mdi) / max(pdi + mdi, 1e-6)
            if i < 27:
                self._dx_init.append(dx)
            elif i == 27:
                self._dx_init.append(dx)
                self._adx14 = sum(self._dx_init) / 14.0
            else:
                self._adx14 = (self._adx14 * 13.0 + dx) / 14.0

        # Rolling realised vol matching compute_indicators (std of prev 14 log_ret)
        self._lrs_prev14.append(lr1)
        if i >= 14:
            # First 14 of the 15-len buffer corresponds to [i-14 : i]
            prev14 = list(self._lrs_prev14)[:-1]
            rv14 = float(np.std(prev14))
        else:
            rv14 = 0.0

        self._lrs.append(lr1)
        self._closes.append(c)
        if i > 0:
            self._abs_dcloses.append(abs(c - self._prev_close))
        self._highs24.append(h)
        self._lows24.append(l)

        log_hl = math.log(max(h, 1e-8) / max(l, 1e-8))
        self._hl_sq.append(log_hl * log_hl)

        self._prev_close = c
        self._prev_high = h
        self._prev_low = l
        self.count = i + 1

        self._last_atr14 = self._atr14
        self._last_adx14 = self._adx14
        self._last_rv14 = rv14

        if i >= 13:
            self._atr_rel_hist.append(self._atr14 / max(c, 1e-6))
        if i >= 14:
            self._rv14_hist.append(rv14)

        if self.count < self.min_warmup:
            self._last_features = None
            return None

        # --- Multi-horizon vol & Parkinson ratios ---
        lrs_list = list(self._lrs)
        rv6 = float(np.std(lrs_list[-6:], ddof=1)) if len(lrs_list) >= 6 else 0.0
        rv120 = float(np.std(lrs_list, ddof=1)) if len(lrs_list) >= 20 else 0.0
        rv6_120 = math.log(max(rv6, 1e-9) / max(rv120, 1e-9))
        atr6_48 = math.log(max(self._atr6, 1e-8) / max(self._atr48, 1e-8))

        hl_list = list(self._hl_sq)
        park14 = math.sqrt(float(np.mean(hl_list[-14:])) / _LN2_4) if len(hl_list) >= 14 else 0.0
        park48 = math.sqrt(float(np.mean(hl_list)) / _LN2_4) if len(hl_list) >= 20 else 0.0
        park14_48 = math.log(max(park14, 1e-9) / max(park48, 1e-9))

        # --- Causal z-scores (240 bars, min_periods=24) ---
        atr_z240 = _trailing_z(self._atr_rel_hist, min_periods=24)
        rv_z240 = _trailing_z(self._rv14_hist, min_periods=24)

        # --- Kaufman Efficiency Ratio (10, 24) & volatility-normalized momentum (3, 6) ---
        cls = list(self._closes)
        abs_dc = list(self._abs_dcloses)
        eff10 = abs(c - cls[-11]) / max(sum(abs_dc[-10:]), 1e-12) if len(cls) >= 11 else 0.0
        eff24 = abs(c - cls[-25]) / max(sum(abs_dc[-24:]), 1e-12) if len(cls) >= 25 else 0.0

        ret3 = math.log(max(c, 1e-8) / max(cls[-4], 1e-8)) if len(cls) >= 4 else 0.0
        ret6 = math.log(max(c, 1e-8) / max(cls[-7], 1e-8)) if len(cls) >= 7 else 0.0
        safe_rv14 = max(rv14, 1e-6)
        ret3_rv = ret3 / safe_rv14
        ret6_rv = ret6 / safe_rv14

        # --- Candle structure & micro-position ---
        safe_atr = max(self._atr14, 1e-8)
        range_atr = (h - l) / safe_atr
        dist_hi24 = (max(self._highs24) - c) / safe_atr
        dist_lo24 = (c - min(self._lows24)) / safe_atr
        z_ema24 = (c - self._ema24) / safe_atr
        body_ratio = (c - o) / max(h - l, 1e-8)
        vol_ratio = math.log1p(v / max(self._vol_ema48, 1.0))

        # --- Cyclic UTC session ---
        hr = utc_hour_from_timestamp(timestamp)
        sin_hr = math.sin(_TWO_PI_24 * hr)
        cos_hr = math.cos(_TWO_PI_24 * hr)
        london_ny = 1.0 if (12.0 <= hr <= 16.0) else 0.0

        vec = np.array(
            [
                atr_z240,
                rv_z240,
                rv6_120,
                atr6_48,
                park14_48,
                self._adx14 / 100.0,
                eff10,
                eff24,
                ret3_rv,
                ret6_rv,
                range_atr,
                dist_hi24,
                dist_lo24,
                z_ema24,
                body_ratio,
                vol_ratio,
                sin_hr,
                cos_hr,
                london_ny,
            ],
            dtype=np.float64,
        )
        self._last_features = vec
        return vec.copy()


def _trailing_z(buf: Deque[float], min_periods: int = 24) -> float:
    if len(buf) < min_periods:
        return 0.0
    arr = np.fromiter(buf, dtype=np.float64, count=len(buf))
    m = float(arr.mean())
    sd = max(float(arr.std(ddof=1)), 1e-9)
    return (float(arr[-1]) - m) / sd


def extract_stationary_features_batch(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Optional[Sequence[float]] = None,
    timestamps: Optional[Sequence[object]] = None,
    min_warmup: int = MIN_WARMUP_BARS,
) -> Tuple[np.ndarray, np.ndarray, dict]:
    """Compute the 19-D stationary feature matrix using StationaryFeatureStream.

    Using the exact same incremental object guarantees zero train/serve skew.
    Returns (X, valid_mask, meta) where X has shape (N, 19) with zeros on
    warmup rows (valid_mask=False for rows < min_warmup - 1).
    """
    n = len(closes)
    X = np.zeros((n, N_FEATURES_19F), dtype=np.float64)
    atr14 = np.zeros(n, dtype=np.float64)
    adx14 = np.zeros(n, dtype=np.float64)
    rv14 = np.zeros(n, dtype=np.float64)
    valid = np.zeros(n, dtype=bool)

    vols = volumes if volumes is not None else np.full(n, 100.0)
    ts_seq = timestamps if timestamps is not None else [""] * n

    stream = StationaryFeatureStream(min_warmup=min_warmup)
    for i in range(n):
        vec = stream.push(
            open_p=float(opens[i]),
            high_p=float(highs[i]),
            low_p=float(lows[i]),
            close_p=float(closes[i]),
            volume=float(vols[i]),
            timestamp=ts_seq[i],
        )
        atr14[i] = stream.atr14
        adx14[i] = stream.adx14
        rv14[i] = stream.rv14
        if vec is not None:
            X[i] = vec
            valid[i] = True

    return X, valid, {"atr14": atr14, "adx14": adx14, "rv14": rv14}
