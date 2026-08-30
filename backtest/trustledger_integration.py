"""
TrustLedgerIntegration: prediction providers and signal filter.

Provides PredictionProvider ABC and concrete implementations:
- EDLPredictionProvider: wraps production MultiTfEDL
- PrecomputedPredictionProvider: reads from CSV
- SignalFilter: applies predictions as trade filter

Architecture: Section 9 of PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md (Rev 2).
"""
from __future__ import annotations

import csv
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

from state.replay_state import OHLCVBar
from backtest.replay_view import ReplayView


@dataclass(frozen=True)
class Prediction:
    """Prediction result at a point in time."""
    timestamp: str
    vol_expansion_prob: float
    belief_high_vol: float
    belief_trending: float
    belief_ranging: float
    uncertainty: float
    ood_score: float
    regime: str
    features: Optional[Dict[str, float]] = None


class PredictionProvider(ABC):
    """Abstract provider for regime/volatility predictions."""

    @abstractmethod
    def predict_at(self, timestamp: str, bar: OHLCVBar,
                   history: List[OHLCVBar]) -> Optional[Prediction]:
        """Return prediction available at the given timestamp.

        CRITICAL: This method must only use data available through `timestamp`.
        The `history` parameter contains bars up to and including the current bar.
        """
        ...

    @abstractmethod
    def get_feature_names(self) -> List[str]:
        """Return names of prediction features for analytics."""
        ...


class EDLPredictionProvider(PredictionProvider):
    """TrustLedger EDL-K2 model predictions.

    Wraps the production MultiTfEDL model without modifying it.
    """

    def __init__(self, model_dir: str, timeframe: str = "1H") -> None:
        """Initialize EDL prediction provider.

        Args:
            model_dir: Path to model directory (e.g., 'models/1h/')
            timeframe: Timeframe for model inference
        """
        self._model_dir = model_dir
        self._timeframe = timeframe
        self._model = None
        self._norm_stats = None
        self._feature_names = ["atr_close", "adx", "realised_vol", "log_return"]

    def _ensure_loaded(self) -> bool:
        """Lazy-load model on first prediction."""
        if self._model is not None:
            return True

        try:
            import sys
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from layer3_regime.multi_tf_edl import MultiTfEDL
            self._model = MultiTfEDL()
            return True
        except ImportError:
            return False

    def predict_at(self, timestamp: str, bar: OHLCVBar,
                   history: List[OHLCVBar]) -> Optional[Prediction]:
        """Run EDL inference for the given timestamp.

        Uses history to extract features, then runs EDL model.
        """
        if not self._ensure_loaded():
            return None

        if len(history) < 30:  # Need enough history for features
            return None

        try:
            import numpy as np
            from layer3_regime.multi_tf_features import extract_features

            # Extract OHLC arrays from history
            closes = np.array([b.close for b in history], dtype=np.float64)
            highs = np.array([b.high for b in history], dtype=np.float64)
            lows = np.array([b.low for b in history], dtype=np.float64)

            # Extract features
            X, meta = extract_features(closes, highs, lows)

            if X is None or len(X) == 0:
                return None

            # Use last feature vector
            features = X[-1]

            # Run EDL inference
            result = self._model.predict(features, self._timeframe)

            if result is None:
                return None

            # Extract VOL_EXPANSION probability
            beliefs = result.get("beliefs", {})
            vol_prob = beliefs.get("HIGH_VOLATILITY", 0.0)
            trending_prob = beliefs.get("TRENDING", 0.0)
            ranging_prob = beliefs.get("RANGING", 0.0)

            return Prediction(
                timestamp=timestamp,
                vol_expansion_prob=vol_prob,
                belief_high_vol=vol_prob,
                belief_trending=trending_prob,
                belief_ranging=ranging_prob,
                uncertainty=result.get("epistemic_uncertainty_u", 0.0),
                ood_score=result.get("ood_score", 0.0),
                regime=result.get("predicted_regime", "UNKNOWN"),
                features={
                    "atr_close": float(features[0]) if len(features) > 0 else 0.0,
                    "adx": float(features[1]) if len(features) > 1 else 0.0,
                    "realised_vol": float(features[2]) if len(features) > 2 else 0.0,
                    "log_return": float(features[3]) if len(features) > 3 else 0.0,
                },
            )
        except Exception:
            return None

    def get_feature_names(self) -> List[str]:
        return self._feature_names


class PrecomputedPredictionProvider(PredictionProvider):
    """Read precomputed predictions from CSV file.

    CSV format: timestamp,vol_expansion_prob,belief_high_vol,belief_trending,
                belief_ranging,uncertainty,ood_score,regime
    """

    def __init__(self, csv_path: str) -> None:
        self._predictions: Dict[str, Prediction] = {}
        self._load_csv(csv_path)

    def _load_csv(self, csv_path: str) -> None:
        """Load predictions from CSV file."""
        if not os.path.isfile(csv_path):
            return

        with open(csv_path, "r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                ts = row.get("timestamp", "").strip()
                if not ts:
                    continue
                try:
                    pred = Prediction(
                        timestamp=ts,
                        vol_expansion_prob=float(row.get("vol_expansion_prob", 0.0)),
                        belief_high_vol=float(row.get("belief_high_vol", 0.0)),
                        belief_trending=float(row.get("belief_trending", 0.0)),
                        belief_ranging=float(row.get("belief_ranging", 0.0)),
                        uncertainty=float(row.get("uncertainty", 0.0)),
                        ood_score=float(row.get("ood_score", 0.0)),
                        regime=row.get("regime", "UNKNOWN"),
                    )
                    self._predictions[ts] = pred
                except (ValueError, KeyError):
                    continue

    def predict_at(self, timestamp: str, bar: OHLCVBar,
                   history: List[OHLCVBar]) -> Optional[Prediction]:
        """Look up precomputed prediction by timestamp."""
        return self._predictions.get(timestamp)

    def get_feature_names(self) -> List[str]:
        return ["atr_close", "adx", "realised_vol", "log_return"]


class SignalFilter:
    """Applies TrustLedger predictions as a trade filter.

    Does NOT make trading decisions. Only filters strategy signals.

    Supports two modes:
    - min_vol_expansion: accept if vol >= threshold (for breakout strategies)
    - max_vol_expansion: accept if vol <= threshold (for mean-reversion strategies)
    """

    def __init__(self, provider: PredictionProvider,
                 min_vol_expansion: float = 0.0,
                 max_vol_expansion: float = 1.0,
                 max_uncertainty: float = 1.0) -> None:
        self._provider = provider
        self._min_vol_expansion = min_vol_expansion
        self._max_vol_expansion = max_vol_expansion
        self._max_uncertainty = max_uncertainty
        self._prediction_log: List[Dict] = []

    def should_trade(self, view: ReplayView) -> bool:
        """Check if current conditions meet filter criteria.

        Returns True if trade should proceed, False if filtered out.
        """
        prediction = self._provider.predict_at(
            view.current_time, view.current_bar, view.history(50)
        )

        if prediction is None:
            return True  # No prediction = don't filter (allow trade)

        # Log prediction for analytics
        self._prediction_log.append({
            "timestamp": view.current_time,
            "vol_expansion_prob": prediction.vol_expansion_prob,
            "uncertainty": prediction.uncertainty,
            "regime": prediction.regime,
            "accepted": True,  # updated below
        })

        # Filter logic: accept if vol_expansion within [min, max] range
        # and uncertainty below max
        vol_ok = (
            prediction.vol_expansion_prob >= self._min_vol_expansion
            and prediction.vol_expansion_prob <= self._max_vol_expansion
        )
        uncertainty_ok = prediction.uncertainty <= self._max_uncertainty
        accepted = vol_ok and uncertainty_ok

        # Update log
        if self._prediction_log:
            self._prediction_log[-1]["accepted"] = accepted

        return accepted

    def get_prediction(self, view: ReplayView) -> Optional[Prediction]:
        """Get raw prediction for analytics."""
        return self._provider.predict_at(
            view.current_time, view.current_bar, view.history(50)
        )

    @property
    def prediction_log(self) -> List[Dict]:
        return list(self._prediction_log)
