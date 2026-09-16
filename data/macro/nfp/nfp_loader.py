"""
TrustLedger Algorithmic Trading Suite — NFP Macroeconomic Helper Module
=======================================================================
Provides structured access to historical Non-Farm Payrolls (NFP),
Unemployment Rate, and Average Hourly Earnings datasets (1939–2026).

Features:
- Sub-second release timestamps in UTC and US Eastern.
- Historical consensus forecasts, actuals, previous figures, and surprises (2007–2025).
- Volatility event window detection (blackout / breakout filters).
- 3-factor macroeconomic confluence scoring (NFP, Unemployment, Wage Growth).
"""

from __future__ import annotations
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, Union
import pandas as pd
import numpy as np

_MODULE_DIR = Path(__file__).resolve().parent
MASTER_CSV_PATH = _MODULE_DIR / "nfp_master_dataset_1939_2026.csv"
CALENDAR_CSV_PATH = _MODULE_DIR / "nfp_algo_calendar_2007_2025.csv"

_CACHED_MASTER: Optional[pd.DataFrame] = None
_CACHED_CALENDAR: Optional[pd.DataFrame] = None


def load_nfp_master(as_utc_index: bool = True) -> pd.DataFrame:
    """
    Load the master NFP dataset spanning 1939 through 2026 (1,052 monthly observations).
    
    Args:
        as_utc_index: If True, sets release_time_utc as a timezone-aware DatetimeIndex.
    """
    global _CACHED_MASTER
    if _CACHED_MASTER is None:
        if not MASTER_CSV_PATH.exists():
            raise FileNotFoundError(f"NFP master dataset not found at: {MASTER_CSV_PATH}")
        df = pd.read_csv(MASTER_CSV_PATH)
        df['release_time_utc'] = pd.to_datetime(df['release_time_utc'], utc=True)
        df['release_date'] = pd.to_datetime(df['release_date']).dt.date
        df['observation_date'] = pd.to_datetime(df['observation_date']).dt.date
        _CACHED_MASTER = df

    df = _CACHED_MASTER.copy()
    if as_utc_index:
        df = df.set_index('release_time_utc')
    return df


def load_nfp_calendar(as_utc_index: bool = True) -> pd.DataFrame:
    """
    Load the modern algorithmic NFP calendar (2007–2025, 220 releases)
    with 100% complete consensus forecasts, actuals, surprises, and revisions.
    
    Args:
        as_utc_index: If True, sets release_time_utc as a timezone-aware DatetimeIndex.
    """
    global _CACHED_CALENDAR
    if _CACHED_CALENDAR is None:
        if not CALENDAR_CSV_PATH.exists():
            raise FileNotFoundError(f"NFP algo calendar not found at: {CALENDAR_CSV_PATH}")
        df = pd.read_csv(CALENDAR_CSV_PATH)
        df['release_time_utc'] = pd.to_datetime(df['release_time_utc'], utc=True)
        df['release_date'] = pd.to_datetime(df['release_date']).dt.date
        df['observation_date'] = pd.to_datetime(df['observation_date']).dt.date
        _CACHED_CALENDAR = df

    df = _CACHED_CALENDAR.copy()
    if as_utc_index:
        df = df.set_index('release_time_utc')
    return df


def _normalize_dt(ts: Union[datetime, str, int, float, pd.Timestamp]) -> pd.Timestamp:
    """Convert input timestamp into a timezone-aware UTC pandas Timestamp."""
    if isinstance(ts, (int, float)):
        if ts > 1e11:
            ts = ts / 1000.0
        return pd.to_datetime(ts, unit='s', utc=True)
    dt = pd.to_datetime(ts)
    if dt.tzinfo is None:
        return dt.tz_localize('UTC')
    return dt.tz_convert('UTC')


def get_nearest_nfp(timestamp: Union[datetime, str, int, float, pd.Timestamp], max_delta_days: int = 45) -> Optional[Dict[str, Any]]:
    """
    Find the NFP release closest to the provided timestamp.
    
    Returns a dictionary of release metrics, including:
    - delta_minutes: Positive if the release occurred in the past; negative if yet to occur.
    - Full macroeconomic indicators and surprises.
    """
    target_dt = _normalize_dt(timestamp)
    df = load_nfp_master(as_utc_index=False)
    
    sec_diffs = (target_dt - df['release_time_utc']).dt.total_seconds()
    abs_seconds = np.abs(sec_diffs)
    nearest_idx = np.argmin(abs_seconds)
    
    nearest_row = df.iloc[nearest_idx]
    delta_sec = float(sec_diffs.iloc[nearest_idx])
    
    if abs(delta_sec) > (max_delta_days * 86400):
        return None
        
    res = nearest_row.to_dict()
    res['delta_minutes'] = round(delta_sec / 60.0, 2)
    res['delta_seconds'] = round(delta_sec, 1)
    return res


def is_nfp_window(
    timestamp: Union[datetime, str, int, float, pd.Timestamp],
    pre_minutes: float = 30.0,
    post_minutes: float = 60.0
) -> bool:
    """
    Check if a trading bar or tick falls within an NFP volatility window.
    
    Useful for:
    - Pre-release trade pauses / order cancellation (blackout).
    - Post-release breakout strategy initiation.
    """
    info = get_nearest_nfp(timestamp, max_delta_days=5)
    if not info:
        return False
    delta_min = info['delta_minutes']
    return (-pre_minutes <= delta_min <= post_minutes)


def get_nfp_multi_factor_signal(timestamp: Union[datetime, str, int, float, pd.Timestamp]) -> Dict[str, Any]:
    """
    Compute a multi-factor macroeconomic directional signal for the USD
    by assessing all three simultaneous Employment Situation metrics:
    
    1. Non-Farm Payrolls Surprise (Headline jobs vs consensus)
    2. Unemployment Rate Surprise (Lower than forecast = USD Bullish)
    3. Average Hourly Earnings Surprise (Higher wage growth = Hawkish/USD Bullish)
    
    Returns:
        composite_score: Float from -3.0 (Extremely Bearish USD) to +3.0 (Extremely Bullish USD)
        signal: Enum string ('STRONG_BULLISH_USD', 'MODERATE_BULLISH_USD', 'CONFLICTED_OR_NEUTRAL', 'MODERATE_BEARISH_USD', 'STRONG_BEARISH_USD')
    """
    info = get_nearest_nfp(timestamp, max_delta_days=5)
    if not info or pd.isna(info.get('nfp_forecast_k')):
        return {"signal": "UNKNOWN", "score": 0.0, "details": "No consensus forecast available"}

    score = 0.0
    components = {}

    # 1. NFP Headline delta
    nfp_surp = info['nfp_surprise_k']
    if pd.notna(nfp_surp):
        if nfp_surp >= 50.0:
            score += 1.0
            components['nfp'] = f"Strong Beat (+{nfp_surp}k)"
        elif nfp_surp > 10.0:
            score += 0.5
            components['nfp'] = f"Moderate Beat (+{nfp_surp}k)"
        elif nfp_surp <= -50.0:
            score -= 1.0
            components['nfp'] = f"Strong Miss ({nfp_surp}k)"
        elif nfp_surp < -10.0:
            score -= 0.5
            components['nfp'] = f"Moderate Miss ({nfp_surp}k)"
        else:
            components['nfp'] = f"In-line ({nfp_surp}k)"

    # 2. Unemployment Rate delta (lower is bullish USD)
    unemp_surp = info['unemployment_surprise_pct']
    if pd.notna(unemp_surp):
        if unemp_surp <= -0.2:
            score += 1.0
            components['unemployment'] = f"Strong Drop ({unemp_surp}%)"
        elif unemp_surp <= -0.1:
            score += 0.5
            components['unemployment'] = f"Moderate Drop ({unemp_surp}%)"
        elif unemp_surp >= 0.2:
            score -= 1.0
            components['unemployment'] = f"Strong Rise (+{unemp_surp}%)"
        elif unemp_surp >= 0.1:
            score -= 0.5
            components['unemployment'] = f"Moderate Rise (+{unemp_surp}%)"
        else:
            components['unemployment'] = f"In-line ({unemp_surp}%)"

    # 3. Wage Growth (Average Hourly Earnings m/m)
    wage_surp = info['avg_hourly_earnings_surprise_pct']
    if pd.notna(wage_surp):
        if wage_surp >= 0.2:
            score += 1.0
            components['wages'] = f"Hot Wages (+{wage_surp}%)"
        elif wage_surp >= 0.1:
            score += 0.5
            components['wages'] = f"Firm Wages (+{wage_surp}%)"
        elif wage_surp <= -0.2:
            score -= 1.0
            components['wages'] = f"Cooling Wages ({wage_surp}%)"
        elif wage_surp <= -0.1:
            score -= 0.5
            components['wages'] = f"Soft Wages ({wage_surp}%)"
        else:
            components['wages'] = f"In-line ({wage_surp}%)"

    # Classification
    if score >= 1.5:
        sig = "STRONG_BULLISH_USD"
    elif score >= 0.5:
        sig = "MODERATE_BULLISH_USD"
    elif score <= -1.5:
        sig = "STRONG_BEARISH_USD"
    elif score <= -0.5:
        sig = "MODERATE_BEARISH_USD"
    else:
        sig = "CONFLICTED_OR_NEUTRAL"

    return {
        "signal": sig,
        "composite_score": round(score, 2),
        "release_time_utc": str(info['release_time_utc']),
        "delta_minutes": info['delta_minutes'],
        "components": components,
        "nfp_surprise_k": nfp_surp,
        "unrate_surprise_pct": unemp_surp,
        "wages_surprise_pct": wage_surp
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="TrustLedger NFP Data Helper")
    parser.add_argument("--date", type=str, default="2024-03-08 13:30:00", help="Datetime to query")
    args = parser.parse_args()

    print(f"Querying NFP release for: {args.date}")
    info = get_nearest_nfp(args.date)
    if info:
        print(f"Nearest Release: {info['release_date']} at {info['release_time_utc']}")
        print(f"Delta: {info['delta_minutes']} min")
        print(f"Headline NFP: {info['nfp_headline_change_k']}k (Fcst: {info['nfp_forecast_k']}k, Surp: {info['nfp_surprise_k']}k -> {info['nfp_surprise_direction']})")
        print(f"Unemployment: {info['unemployment_rate_pct']}% (Fcst: {info['unemployment_forecast_pct']}%, Surp: {info['unemployment_surprise_pct']}%)")
        print(f"Hourly Earnings: {info['avg_hourly_earnings_mom_pct']}% (Fcst: {info['avg_hourly_earnings_forecast_pct']}%, Surp: {info['avg_hourly_earnings_surprise_pct']}%)")
        sig = get_nfp_multi_factor_signal(args.date)
        print(f"Multi-Factor Signal: {sig['signal']} (Score: {sig['composite_score']})")
    else:
        print("No matching NFP release found.")
