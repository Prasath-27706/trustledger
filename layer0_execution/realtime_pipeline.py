"""
Layer 0 — Real-Time Closed-Loop Execution Pipeline (Real MT5 Data)

Binds the full patent architecture to a live MetaTrader 5 feed through the
Wine bridge (:8001):

    real MT5 bars/tick
        -> RealDataFeatureExtractor (ATR/ADX/realised-vol/log-ret/vol-ratio)
        -> rule-based regime + BinaryExpansionHead (u + P(expansion); sensor-only
           when no head is trained for this symbol/timeframe)
        -> ProvenanceConformalController (P-CRC interval, provenance-weighted q)
        -> MetaCognitiveGuardian (M_t vector hull) via ExecutionGate
        -> MT5ExecutionGateway.submit_order  (real mt5.order_send through /order)

Prediction target: next-bar close. Slippage: the REAL bid-ask spread read from
the live tick. Outcomes: the real next-bar close. Nothing here is simulated.
"""
import os
import time
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from layer0_execution.mt5_gateway import MT5ExecutionGateway
from layer0_execution.execution_gate import ExecutionGate, ExecutionRefusalPacketException
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth, GuardianDecision
from layer3_regime.classifier import Regime, RegimeClassifier, RegimeFeatures
from layer3_regime.binary_edl import BinaryExpansionHead, extract_features_for_head
from layer3_regime.real_data_pipeline import RealDataFeatureExtractor
from layer4_calibration.pcrc import ProvenanceConformalController, ConformalInterval

logger = logging.getLogger(__name__)


@dataclass
class RealtimeDecision:
    """A single closed-loop decision made against real market data."""
    step: int
    timestamp: str
    symbol: str
    price: float
    forecast_return: float
    prediction: float
    interval: Optional[ConformalInterval] = None
    regime: str = "ranging"
    epistemic_uncertainty_u: float = 0.0
    vol_expansion_prob: Optional[float] = None
    edl_mode: str = "none"
    spread: float = 0.0
    latency_ms: float = 0.0
    m_t: float = 0.0
    approved: bool = False
    refusal_reason: Optional[str] = None
    side: Optional[str] = None
    volume: float = 0.0
    ticket: Optional[int] = None
    dispatch_error: Optional[str] = None
    slippage: float = 0.0
    outcome: Optional[float] = None
    covered: Optional[bool] = None
    non_conformity_score: Optional[float] = None

    def to_dict(self) -> Dict:
        d = {
            "step": self.step,
            "timestamp": self.timestamp,
            "symbol": self.symbol,
            "price": self.price,
            "forecast_return": self.forecast_return,
            "prediction": self.prediction,
            "interval_lower": self.interval.lower_bound if self.interval else None,
            "interval_upper": self.interval.upper_bound if self.interval else None,
            "quantile_q": self.interval.quantile_q if self.interval else None,
            "effective_sample_size": self.interval.effective_sample_size if self.interval else None,
            "regime": self.regime,
            "epistemic_uncertainty_u": self.epistemic_uncertainty_u,
            "vol_expansion_prob": self.vol_expansion_prob,
            "edl_mode": self.edl_mode,
            "spread": self.spread,
            "latency_ms": self.latency_ms,
            "m_t": self.m_t,
            "approved": self.approved,
            "refusal_reason": self.refusal_reason,
            "side": self.side,
            "volume": self.volume,
            "ticket": self.ticket,
            "dispatch_error": self.dispatch_error,
            "slippage": self.slippage,
            "outcome": self.outcome,
            "covered": self.covered,
            "non_conformity_score": self.non_conformity_score,
        }
        return d


class RealtimeExecutionPipeline:
    """
    Drives one bar of real market data through the full patent stack each step.
    """

    def __init__(
        self,
        symbol: str = "EURUSD.m",
        timeframe: str = "1m",
        account_id: str = "MT5-DEMO",
        volume: float = 0.01,
        bridge_url: Optional[str] = None,
        gateway: Optional[MT5ExecutionGateway] = None,
        guardian: Optional[MetaCognitiveGuardian] = None,
        edl: Optional[BinaryExpansionHead] = None,
        extractor: Optional[RealDataFeatureExtractor] = None,
        pcrc: Optional[ProvenanceConformalController] = None,
        gate: Optional[ExecutionGate] = None,
        normal_spread_baseline: float = 0.0001,
        max_latency_ms: float = 2000.0,
    ) -> None:
        self.symbol = symbol
        self.timeframe = timeframe
        self.account_id = account_id
        self.volume = volume
        self.bridge_url = bridge_url or os.getenv("MT5_BRIDGE_URL", "http://localhost:8001")
        self.gateway = gateway or MT5ExecutionGateway(bridge_url=self.bridge_url)
        self.guardian = guardian or MetaCognitiveGuardian(max_epistemic_uncertainty=0.60)
        # Binary expansion head for this symbol/timeframe; None => sensor-only
        # (no u veto, no expansion refusal). The archived 3-class net is never used.
        self.edl = edl if edl is not None else BinaryExpansionHead.resolve(symbol, timeframe)
        self._rule_clf = RegimeClassifier()
        self.extractor = extractor or RealDataFeatureExtractor()
        self.pcrc = pcrc or ProvenanceConformalController(target_coverage=0.95)
        self.gate = gate or ExecutionGate(guardian=self.guardian)
        self.normal_spread_baseline = normal_spread_baseline
        self.max_latency_ms = max_latency_ms
        self.decisions: List[RealtimeDecision] = []

    # --- real data accessors (HTTP to the Wine MT5 bridge) ---

    def fetch_bars(self, count: int = 200) -> List[Dict[str, float]]:
        import requests
        url = f"{self.bridge_url}/history"
        resp = requests.get(url, params={"symbol": self.symbol, "timeframe": self.timeframe, "count": count}, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "success":
            raise RuntimeError(f"Bridge /history failed: {data}")
        return data["bars"]

    def fetch_tick(self) -> Dict:
        import requests
        url = f"{self.bridge_url}/tick"
        resp = requests.get(url, params={"symbol": self.symbol}, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "success":
            raise RuntimeError(f"Bridge /tick failed: {data}")
        return data

    # --- forecasting ---

    def _forecast_return(self, closes: np.ndarray, regime: Regime) -> float:
        """Momentum forecast gated by the EDL regime (machine-predicted)."""
        window = closes[-6:]
        if len(window) < 2:
            return 0.0
        rets = np.diff(np.log(window))
        momentum = float(np.mean(rets)) if np.any(rets) else 0.0
        if regime == Regime.TRENDING:
            momentum *= 1.5
        elif regime == Regime.RANGING:
            momentum *= 0.3
        else:  # HIGH_VOLATILITY: widen, keep sign but hedge magnitude
            momentum *= 1.2
        return float(np.clip(momentum, -0.01, 0.01))

    # --- single closed-loop step ---

    def step(self, step_index: int, bars: List[Dict[str, float]], tick: Dict) -> RealtimeDecision:
        extractor = self.extractor
        closes = np.array([b["close"] for b in bars], dtype=np.float64)
        price = float(closes[-1])

        # 1. Features -> rule regime + binary expansion head (u + P(expansion))
        X, Y, samples = extractor.extract_features_and_labels(bars, symbol=self.symbol)
        last = samples[-1]
        features = RegimeFeatures(
            atr=last.atr, adx=last.adx, realised_volatility=last.realised_volatility,
            log_return=last.log_return, volume_ratio=last.volume_ratio,
        )
        regime = self._rule_clf.classify(features)
        u = 0.0
        p_expand: Optional[float] = None
        vol_flag: Optional[bool] = None
        edl_mode = "none"
        if self.edl is not None:
            try:
                feat = extract_features_for_head(self.edl, bars)
                if feat is not None:
                    out = self.edl.predict(feat)
                    u = out.u
                    p_expand = out.p_expand
                    vol_flag = out.expansion
                    edl_mode = "binary"
            except Exception:
                u, p_expand, vol_flag, edl_mode = 0.0, None, None, "none"

        # 2. P-CRC: provenance-weighted conformal interval on the next-bar close
        forecast_return = self._forecast_return(closes, regime)
        prediction = float(price * (1.0 + forecast_return))
        now = float(time.time())
        interval = self.pcrc.calibrate_prediction(prediction, current_time=now)

        # 3. Real feed health: latency + REAL bid-ask spread from the live tick
        bid = float(tick.get("bid", price))
        ask = float(tick.get("ask", price))
        spread = max(0.0, ask - bid)
        latency_ms = float(tick.get("latency_ms", 0.0))
        feed = MarketFeedHealth(
            latency_ms=latency_ms,
            bid_ask_spread=spread,
            normal_spread_baseline=self.normal_spread_baseline,
            is_stale=latency_ms > self.max_latency_ms,
        )

        decision = RealtimeDecision(
            step=step_index,
            timestamp=bars[-1]["timestamp"],
            symbol=self.symbol,
            price=price,
            forecast_return=forecast_return,
            prediction=prediction,
            interval=interval,
            regime=regime.value,
            epistemic_uncertainty_u=u,
            vol_expansion_prob=p_expand,
            edl_mode=edl_mode,
            spread=spread,
            latency_ms=latency_ms,
            volume=self.volume,
            slippage=spread,
        )

        side = "BUY" if forecast_return >= 0 else "SELL"

        def send_fn(account_id, symbol, side, volume):
            ok = self.gateway.submit_order(
                account_id=account_id,
                instrument=symbol,
                side=side,
                size=volume,
                stop_loss=None,
                take_profit=None,
            )
            return ok

        try:
            sent = self.gate.inspect_and_dispatch(
                send_fn=send_fn,
                strategy_id="realtime_pipeline",
                feed_health=feed,
                conformal_radius=interval.quantile_q / max(price, 1e-12),
                regime=regime,
                epistemic_uncertainty=u,
                # False -> LOW_VOLATILITY_EXPANSION; None (no head) -> inactive.
                vol_expansion_detected=vol_flag,
                account_id=self.account_id,
                symbol=self.symbol,
                side=side,
                volume=self.volume,
            )
            decision.approved = True
            decision.side = side
            decision.ticket = int(sent) if sent else None
            decision.m_t = self.gate.guardian.inspect_decision(
                strategy_id="realtime_pipeline",
                feed_health=feed,
                conformal_radius=interval.quantile_q / max(price, 1e-12),
                regime=regime,
                epistemic_uncertainty=u,
            ).metrics.get("m_t", 0.0)
        except ExecutionRefusalPacketException as e:
            decision.approved = False
            decision.refusal_reason = e.reason
            decision.m_t = e.metrics.get("m_t", 0.0)
        except Exception as e:  # network/bridge failure — refusal, never partial state
            decision.approved = False
            decision.dispatch_error = f"{type(e).__name__}: {e}"
            decision.m_t = 0.0

        return decision

    def settle(self, decision: RealtimeDecision, outcome: float) -> None:
        """Record the REAL next-bar outcome into the P-CRC controller."""
        alpha = self.pcrc.record_execution(
            node_id=f"rt_{decision.step}",
            prediction=decision.prediction,
            actual_outcome=outcome,
            slippage=decision.slippage,
            timestamp=float(time.time()),
        )
        decision.outcome = outcome
        lo = decision.interval.lower_bound
        hi = decision.interval.upper_bound
        decision.covered = bool(lo <= outcome <= hi)
        decision.non_conformity_score = alpha

    # --- full run over a real bar series ---

    def run(self, n_steps: int = 20, settle_each: bool = True) -> List[RealtimeDecision]:
        bars = self.fetch_bars(count=n_steps + 60)
        results: List[RealtimeDecision] = []
        # Warm-up rows needed for feature extraction
        warmup = 45
        for i in range(warmup, warmup + n_steps):
            if i + 1 >= len(bars):
                break
            window = bars[: i + 1]
            tick = self.fetch_tick()
            decision = self.step(i, window, tick)
            if settle_each:
                outcome = float(bars[i + 1]["close"])
                self.settle(decision, outcome)
            results.append(decision)
            self.decisions.append(decision)
            logger.info(
                "step=%d pred=%.5f outcome=%s covered=%s regime=%s u=%.3f m_t=%s approved=%s",
                decision.step,
                decision.prediction,
                decision.outcome,
                decision.covered,
                decision.regime,
                decision.epistemic_uncertainty_u,
                decision.m_t,
                decision.approved,
            )
        return results

    def summary(self) -> Dict:
        decisions = self.decisions or []
        settled = [d for d in decisions if d.covered is not None]
        approved = [d for d in decisions if d.approved]
        refused = [d for d in decisions if not d.approved]
        coverage = float(np.mean([d.covered for d in settled])) if settled else 0.0
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "account_id": self.account_id,
            "volume": self.volume,
            "steps": len(decisions),
            "settled": len(settled),
            "approved": len(approved),
            "refused": len(refused),
            "coverage": round(coverage, 4),
            "target_coverage": self.pcrc.target_coverage,
            "mean_epistemic_u": round(float(np.mean([d.epistemic_uncertainty_u for d in decisions])), 4) if decisions else 0.0,
            "mean_m_t": round(float(np.mean([d.m_t for d in decisions])), 4) if decisions else 0.0,
            "mean_quantile_q": round(float(np.mean([d.interval.quantile_q for d in decisions if d.interval])), 6) if decisions else 0.0,
            "refusal_reasons": [d.refusal_reason for d in refused],
            "coverage_trace": [d.covered for d in settled],
        }
