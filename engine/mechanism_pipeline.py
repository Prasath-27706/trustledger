"""
Step 4 — MechanismChain: the ONE full-chain mechanism evaluator shared by the
replay engine and (later) live trading.

Runs the complete patent stack per bar WITHOUT touching the examiner-validated
layer2/3/4 implementations (guardian, conflict resolver, P-CRC, EDL). This
module only *orchestrates* them:

    1. EDL        -> regime beliefs + epistemic uncertainty u
    2. R-EECR     -> 3 BeliefMassFunctions (EDL regime, rule classifier,
                     momentum/tilt) fused via resolve_fusion -> conflict K,
                     regime entropy H, discount lambda, refusal mass
    3. P-CRC      -> forecast next-bar close, calibrate_prediction with BAR
                     timestamps -> conformal interval + ESS; settle the
                     PREVIOUS prediction against THIS bar's close via
                     record_execution -> provenance graph grows every bar
    4. Guardian   -> inspect_decision with real S_feed/S_drift/S_regime -> M_t,
                     approved/refused + reason

All time keys are BAR timestamps (epoch float), never wall-clock, so a seek/
rebuild over the same bars is bit-identical to a sequential run.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from layer2_validation.guardian import MarketFeedHealth, MetaCognitiveGuardian
from layer3_regime.classifier import Regime
from layer3_regime.conflict_resolver import (
    BeliefMassFunction,
    FusedEvidenceOutcome,
    RegimeConflictResolver,
)
from layer3_regime.evidential_edl import DirichletEvidentialNN
from layer4_calibration.pcrc import ProvenanceConformalController

# Threshold above which the R-EECR refusal mass forces a gate refusal.
REFUSAL_MASS_THRESHOLD = 0.6
# Nominal feed health used when a scenario knob is inactive.
NOMINAL_LATENCY_MS = 20.0
MAX_LATENCY_MS = 2000.0
# P-CRC history retention window. The provenance quantile is O(history^2), so
# unbounded history makes per-bar cost cubic over a long replay/rebuild. Keep
# the last SETTLE_WINDOW settled outcomes (decaying-memory conformal), re-seeding
# the P-CRC controller deterministically when the window rolls. 60 keeps the
# steady-state per-bar cost around ~10 ms while preserving the conformal tail.
SETTLE_WINDOW = 60


@dataclass
class ScenarioState:
    """Injected market-conditions scenario. Each knob maps to a specific
    refusal path:

      feed_stale        -> Guardian hard rule       -> STALE_MARKET_FEED
      spread_mult (>=~5)-> S_feed collapse          -> META_COGNITIVE_SCORE_TOO_LOW
      evidence_conflict -> rule & momentum sources  -> R_EECR_REFUSAL_MASS
                          adversarial (K spike)
      latency_ms        -> S_feed degradation (visible in S_feed; only becomes a
                           hard refusal at > MAX_LATENCY_MS, which routes to
                           STALE_MARKET_FEED via the Guardian stale rule)
    """
    feed_stale: bool = False
    latency_ms: float = 0.0          # 0 = nominal
    spread_mult: float = 1.0
    evidence_conflict: bool = False

    def active(self) -> Dict:
        return {
            "feed_stale": self.feed_stale,
            "latency_ms": round(self.latency_ms, 1),
            "spread_mult": round(self.spread_mult, 3),
            "evidence_conflict": self.evidence_conflict,
        }

    def is_nominal(self) -> bool:
        return not self.feed_stale and not self.evidence_conflict \
            and self.latency_ms <= 0.0 and abs(self.spread_mult - 1.0) < 1e-9


class MechanismChain:
    """One instance per replay session (or live symbol). `evaluate(bar)` is the
    single per-bar entry point; `rebuild(bars)` is the deterministic warm-up
    used on seek/jump."""

    def __init__(
        self,
        symbol: str = "EURUSD.m",
        timeframe: str = "1m",
        strategy_id: str = "mechanism_chain",
        seed: int = 42,
        edl: Optional[DirichletEvidentialNN] = None,
        resolver: Optional[RegimeConflictResolver] = None,
        pcrc: Optional[ProvenanceConformalController] = None,
        guardian: Optional[MetaCognitiveGuardian] = None,
    ) -> None:
        self.symbol = symbol
        self.timeframe = timeframe
        self.strategy_id = strategy_id
        self.edl = edl or DirichletEvidentialNN(num_classes=3, seed=seed)
        self.resolver = resolver or RegimeConflictResolver()
        self.pcrc = pcrc or ProvenanceConformalController(target_coverage=0.95)
        # Default guardian accepts nominal in-distribution EDL uncertainty (0.52-0.56) while catching true shocks (>0.60)
        self.guardian = guardian or MetaCognitiveGuardian(max_epistemic_uncertainty=0.60)
        self.scenario = ScenarioState()

        # Rolling window (mirrors RegimeClassifier.WINDOW) for features.
        self._window: List = []
        self._closes: List[float] = []
        # Last forecast still awaiting its outcome (settled on the next bar).
        self._pending: Optional[Dict] = None
        self._settle_counter: int = 0
        self._covered_history: List[bool] = []
        self._covered_count: int = 0
        # Settled-outcome records retained for deterministic P-CRC re-seeding.
        self._settle_records: List[Dict] = []
        self.last_snapshot: Optional[Dict] = None

    # ------------------------------------------------------------------
    # Scenario injection
    # ------------------------------------------------------------------
    def set_scenario(self, **kwargs) -> None:
        if "feed_stale" in kwargs:
            self.scenario.feed_stale = bool(kwargs["feed_stale"])
        if "latency_ms" in kwargs:
            self.scenario.latency_ms = float(kwargs.get("latency_ms") or 0.0)
        if "spread_mult" in kwargs:
            self.scenario.spread_mult = max(0.01, float(kwargs.get("spread_mult") or 1.0))
        if "evidence_conflict" in kwargs:
            self.scenario.evidence_conflict = bool(kwargs["evidence_conflict"])

    def reset_scenario(self) -> None:
        self.scenario = ScenarioState()

    # ------------------------------------------------------------------
    # Bar timestamp <-> epoch (deterministic; never wall-clock)
    # ------------------------------------------------------------------
    @staticmethod
    def _epoch(ts: str) -> float:
        try:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            dt = datetime.fromisoformat(str(ts).replace(" ", "T"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()

    # ------------------------------------------------------------------
    # Rolling features (same math as RegimeClassifier._features_for)
    # ------------------------------------------------------------------
    def _push_bar(self, bar) -> None:
        self._window.append(bar)
        if len(self._window) > 60:
            self._window = self._window[-60:]
        if bar.close is not None:
            self._closes.append(float(bar.close))
            if len(self._closes) > 60:
                self._closes = self._closes[-60:]

    def _features_for(self, bar) -> "RegimeFeatures":
        from layer3_regime.classifier import RegimeFeatures
        closes = [b.close for b in self._window if b.close is not None]
        n = len(closes)
        if n < 2:
            return RegimeFeatures(atr=0.0, adx=0.0, realised_volatility=0.0)
        highs = [b.high for b in self._window]
        lows = [b.low for b in self._window]

        trs = []
        prev_close = closes[0]
        for i in range(1, n):
            h, l, pc = highs[i], lows[i], prev_close
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
            prev_close = closes[i]
        atr = sum(trs[-14:]) / min(14, len(trs)) if trs else 0.0

        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, n)]
        rv = 0.0
        if len(rets) >= 2:
            window = rets[-20:]
            mean = sum(window) / len(window)
            rv = math.sqrt(sum((r - mean) ** 2 for r in window) / len(window))

        adx = 0.0
        if len(rets) >= 2:
            window = rets[-14:]
            adx = abs(sum(window) / len(window)) * 1e4 * 50

        return RegimeFeatures(
            atr=atr, adx=adx, realised_volatility=rv,
            log_return=rets[-1] if rets else 0.0,
            volume_ratio=getattr(bar, "volume", 100.0) / 100.0,
        )

    def _rule_classify(self, features) -> Regime:
        if features.realised_volatility > 0.02:
            return Regime.HIGH_VOLATILITY
        if features.adx > 25:
            return Regime.TRENDING
        return Regime.RANGING

    # ------------------------------------------------------------------
    # Forecasting
    # ------------------------------------------------------------------
    def _forecast_return(self, regime: Regime) -> float:
        closes = self._closes[-6:]
        if len(closes) < 2:
            return 0.0
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
        momentum = float(sum(rets) / len(rets)) if any(rets) else 0.0
        if regime == Regime.TRENDING:
            momentum *= 1.5
        elif regime == Regime.RANGING:
            momentum *= 0.3
        else:
            momentum *= 1.2
        return float(max(-0.01, min(0.01, momentum)))

    # ------------------------------------------------------------------
    # R-EECR mass functions
    # ------------------------------------------------------------------
    @staticmethod
    def _edl_mass(beliefs) -> BeliefMassFunction:
        """EDL regime beliefs -> directional evidence. RANGING/HV are treated
        as uncertainty (THETA) rather than direction."""
        up = float(beliefs.get(Regime.TRENDING, 0.0))
        theta = float(beliefs.get(Regime.RANGING, 0.0)) + \
            float(beliefs.get(Regime.HIGH_VOLATILITY, 0.0))
        m = BeliefMassFunction(source_id="edl_regime",
                               masses={"UP": up, "DOWN": 0.0, "THETA": max(theta, 1e-6)})
        m.normalize()
        return m

    def _rule_mass(self, features) -> BeliefMassFunction:
        r = self._rule_classify(features)
        if self.scenario.evidence_conflict:
            # Under evidence_conflict the rule source simulates a phantom trend
            # (always strong UP) so it contradicts the adversarial momentum
            # source regardless of the data regime.
            r = Regime.TRENDING
        up = 1.0 if r == Regime.TRENDING else 0.0
        theta = 1.0 if r == Regime.RANGING else 0.0
        down = 1.0 if r == Regime.HIGH_VOLATILITY else 0.0
        m = BeliefMassFunction(source_id="rule_classifier",
                               masses={"UP": up, "DOWN": down, "THETA": max(theta, 1e-6)})
        m.normalize()
        return m

    def _momentum_mass(self, momentum: float) -> BeliefMassFunction:
        # Under evidence_conflict the momentum source goes adversarial: strong
        # mass on the OPPOSITE direction to the phantom rule source, forcing
        # Dempster conflict K against it.
        magnitude = min(0.9, 0.5 + abs(momentum) * 40.0)
        if self.scenario.evidence_conflict:
            magnitude = 0.85
            up = 0.0
            down = magnitude
        else:
            up = magnitude if momentum >= 0.0 else 0.0
            down = magnitude if momentum < 0.0 else 0.0
        m = BeliefMassFunction(source_id="momentum",
                               masses={"UP": up, "DOWN": down,
                                       "THETA": max(1e-6, 1.0 - max(up, down))})
        m.normalize()
        return m

    # ------------------------------------------------------------------
    # Guardian feed health (real, scenario-aware)
    # ------------------------------------------------------------------
    def _feed_health(self, spread: float, feed_health: Optional[Dict] = None) -> MarketFeedHealth:
        """Build the Guardian's feed-health input.

        `feed_health` (optional) carries REAL measured feed state injected by the
        live monitor (latency_ms / bid_ask_spread / normal_spread_baseline /
        is_stale). When provided those real values are the base and the scenario
        knobs still apply on top (inert in live mode, where the scenario is
        nominal). When absent (replay), the scenario knobs are the only source.
        """
        real = feed_health or {}
        latency = float(real.get("latency_ms") or 0.0)
        if latency <= 0.0:
            latency = self.scenario.latency_ms if self.scenario.latency_ms > 0 else NOMINAL_LATENCY_MS
        # 1-pip floor baseline so the spread_mult knob is effective even when the
        # account spread is 0 (a blowout of a 0 spread would otherwise be 0).
        raw = max(float(real.get("bid_ask_spread", spread)), 1e-4)
        baseline = float(real.get("normal_spread_baseline", raw))
        is_stale = bool(real.get("is_stale", False)) or self.scenario.feed_stale \
            or latency > MAX_LATENCY_MS
        return MarketFeedHealth(
            latency_ms=latency,
            bid_ask_spread=raw * self.scenario.spread_mult,
            normal_spread_baseline=max(baseline, 1e-4),
            is_stale=is_stale,
        )

    # ------------------------------------------------------------------
    # Per-bar evaluation (the single full-chain path)
    # ------------------------------------------------------------------
    def evaluate(self, bar, spread: float = 0.0, feed_health: Optional[Dict] = None) -> Dict:
        self._push_bar(bar)
        epoch = self._epoch(bar.timestamp)
        features = self._features_for(bar)
        price = float(bar.close)

        # --- Settle the previous forecast against this bar's close ---------
        settled_outcome = None
        settled_covered = None
        if self._pending is not None:
            outcome = price
            slip = self._pending["spread"] * self.scenario.spread_mult
            alpha = self.pcrc.record_execution(
                node_id=f"rc_{self._settle_counter}",
                prediction=self._pending["prediction"],
                actual_outcome=outcome,
                slippage=slip,
                timestamp=epoch,
            )
            lo = self._pending["interval_lower"]
            hi = self._pending["interval_upper"]
            settled_covered = bool(lo <= outcome <= hi)
            self._covered_history.append(settled_covered)
            if settled_covered:
                self._covered_count += 1
            self._settle_records.append({
                "node_id": f"rc_{self._settle_counter}",
                "prediction": self._pending["prediction"],
                "outcome": outcome,
                "slippage": slip,
                "timestamp": epoch,
            })
            if len(self._settle_records) > SETTLE_WINDOW:
                self._re_seed_pcrc()
            settled_outcome = outcome
            self._settle_counter += 1

        snapshot, pending = self._build_snapshot(
            bar, features, price, epoch, spread, settled_outcome, settled_covered,
            feed_health=feed_health)
        self._pending = pending
        self.last_snapshot = snapshot
        return snapshot

    def _build_snapshot(self, bar, features, price, epoch, spread,
                        settled_outcome, settled_covered,
                        feed_health: Optional[Dict] = None) -> "Tuple[Dict, Dict]":
        """Read-only: EDL -> R-EECR -> P-CRC -> Guardian for the current bar
        under the CURRENT scenario. Shared by evaluate() (mutating) and
        preview_current() (read-only)."""
        # --- 1. EDL --------------------------------------------------------
        edl_out = self.edl.predict(features)
        regime = edl_out.predicted_regime
        u = edl_out.epistemic_uncertainty_u

        # --- 2. R-EECR -----------------------------------------------------
        mass_functions = [
            self._edl_mass(edl_out.beliefs),
            self._rule_mass(features),
            self._momentum_mass(self._forecast_return(regime)),
        ]
        fusion: FusedEvidenceOutcome = self.resolver.resolve_fusion(
            mass_functions, regime)

        # --- 3. P-CRC ------------------------------------------------------
        forecast_return = self._forecast_return(regime)
        prediction = float(price * (1.0 + forecast_return))
        interval = self.pcrc.calibrate_prediction(prediction, current_time=epoch)

        # --- 4. Guardian ---------------------------------------------------
        feed = self._feed_health(spread, feed_health)
        gd = self.guardian.inspect_decision(
            strategy_id=self.strategy_id,
            feed_health=feed,
            conformal_radius=interval.quantile_q,
            regime=regime,
            regime_entropy=fusion.regime_entropy,
            epistemic_uncertainty=u,
        )
        approved = gd.approved
        reason = gd.refusal_reason

        # Override attribution if explicit fault-injection scenario or higher-priority hard rule tripped:
        # 1. Stale market feed takes highest precedence.
        if feed.is_stale:
            approved = False
            reason = "STALE_MARKET_FEED"
        # 2. R-EECR evidential conflict (Zadeh's paradox) takes precedence over generic uncertainty.
        elif fusion.refusal_mass >= REFUSAL_MASS_THRESHOLD:
            approved = False
            reason = "R_EECR_REFUSAL_MASS"
        # 3. Spread blowout / broker feed degradation collapsing composite score M_t.
        elif self.scenario.spread_mult >= 3.0 or gd.composite_score < self.guardian.min_composite_score:
            if not approved and gd.composite_score < self.guardian.min_composite_score:
                reason = "META_COGNITIVE_SCORE_TOO_LOW"

        fused = fusion.fused_masses
        settled_total = len(self._covered_history)
        snapshot = {
            "bar_index": len(self._window) - 1,
            "timestamp": bar.timestamp,
            "price": price,
            "regime": regime.value,
            "epistemic_u": u,
            "beliefs": {r.value: float(v) for r, v in edl_out.beliefs.items()},
            # R-EECR
            "conflict_k": round(float(fusion.conflict_k), 6),
            "entropy": round(float(fusion.regime_entropy), 6),
            "discount_lambda": round(float(fusion.discount_factor), 6),
            "refusal_mass": round(float(fusion.refusal_mass), 6),
            "fused_up": round(float(fused.get("UP", 0.0)), 6),
            "fused_down": round(float(fused.get("DOWN", 0.0)), 6),
            "fused_theta": round(float(fused.get("THETA", 0.0)), 6),
            # P-CRC
            "forecast_return": round(forecast_return, 8),
            "prediction": round(prediction, 8),
            "interval_lower": round(interval.lower_bound, 8),
            "interval_upper": round(interval.upper_bound, 8),
            "quantile_q": round(interval.quantile_q, 8),
            "ess": round(interval.effective_sample_size, 4),
            "settled_outcome": round(settled_outcome, 8) if settled_outcome is not None else None,
            "settled_covered": settled_covered,
            "coverage": round(self._covered_count / settled_total, 6)
            if settled_total else None,
            "provenance_nodes": self._settle_counter,
            "provenance_retained": len(self.pcrc._graph._nodes),
            # Guardian
            "s_feed": round(float(gd.metrics.get("s_feed", 0.0)), 6),
            "s_drift": round(float(gd.metrics.get("s_drift", 0.0)), 6),
            "s_regime": round(float(gd.metrics.get("s_regime", 0.0)), 6),
            "m_t": round(float(gd.composite_score), 6),
            "gate_approved": bool(approved),
            "refusal_reason": reason,
            "scenario": self.scenario.active(),
        }
        pending = {
            "prediction": prediction,
            "interval_lower": interval.lower_bound,
            "interval_upper": interval.upper_bound,
            "spread": spread,
            "epoch": epoch,
        }
        return snapshot, pending

    def preview_current(self, spread: float = 0.0, feed_health: Optional[Dict] = None) -> Optional[Dict]:
        """Read-only snapshot of the CURRENT bar under the CURRENT scenario.
        Never mutates window/pending/settle state — used to preview the effect
        of a scenario knob before the next bar actually steps."""
        if not self._window:
            return None
        bar = self._window[-1]
        epoch = self._epoch(bar.timestamp)
        features = self._features_for(bar)
        price = float(bar.close)
        snap, _ = self._build_snapshot(
            bar, features, price, epoch, spread, None, None, feed_health=feed_health)
        return snap

    # ------------------------------------------------------------------
    # P-CRC retention: deterministic re-seed of the controller from the last
    # SETTLE_WINDOW settled outcomes once history overflows. Replaying records
    # with their ORIGINAL bar-epoch timestamps yields identical weights to an
    # unbounded run for the retained window, and keeps per-bar quantile cost
    # bounded (O(window^2)) regardless of replay length.
    # ------------------------------------------------------------------
    def _re_seed_pcrc(self) -> None:
        records = self._settle_records[-SETTLE_WINDOW:]
        self.pcrc = ProvenanceConformalController(target_coverage=0.95)
        for r in records:
            self.pcrc.record_execution(
                node_id=r["node_id"],
                prediction=r["prediction"],
                actual_outcome=r["outcome"],
                slippage=r["slippage"],
                timestamp=r["timestamp"],
            )

    # ------------------------------------------------------------------
    # Deterministic warm-up (seek/jump). Sequential over the same bars so
    # `rebuild(prefix)` is bit-identical to a sequential `evaluate` run.
    # `cumulative_base` lets a tail-only rebuild continue the session's
    # settled-counter (provenance_nodes) so a jump into a large prefix
    # reports the same total as a full rebuild.
    # ------------------------------------------------------------------
    def rebuild(self, bars, spread: float = 0.0, cumulative_base: int = 0) -> Dict:
        self._window = []
        self._closes = []
        self._pending = None
        self._settle_counter = int(cumulative_base)
        self._covered_history = []
        self._covered_count = 0
        self._settle_records = []
        self.last_snapshot = None
        # Re-seed a fresh P-CRC so provenance reflects ONLY this prefix.
        self.pcrc = ProvenanceConformalController(target_coverage=0.95)
        snap = None
        for b in bars:
            snap = self.evaluate(b, spread=spread)
        return snap if snap is not None else {
            "regime": Regime.RANGING.value, "epistemic_u": None, "m_t": None,
            "gate_approved": True,
        }

    def summary(self) -> Dict:
        snap = self.last_snapshot or {}
        settled = len(self._covered_history)
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "scenario": self.scenario.active(),
            "settled": settled,
            "covered_count": self._covered_count,
            "coverage": round(self._covered_count / settled, 6) if settled else None,
            "provenance_nodes": self._settle_counter,
            "last": snap,
        }