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
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from layer2_validation.guardian import MarketFeedHealth, MetaCognitiveGuardian
from layer3_regime.classifier import Regime
from layer3_regime.conflict_resolver import (
    BeliefMassFunction,
    FusedEvidenceOutcome,
    RegimeConflictResolver,
)
from layer3_regime.binary_edl import BinaryExpansionHead, features_4d
from layer3_regime.stationary_features import N_FEATURES_19F, StationaryFeatureStream
from layer3_regime.online_bayes_meta import (
    BayesMetaOutcome,
    DEFAULT_META_MIN_SAMPLES,
    DEFAULT_META_REFIT_EVERY,
    DEFAULT_META_REG_LAMBDA,
    DEFAULT_META_UCB_LAMBDA,
    OnlineBayesMeta,
)
from layer4_calibration.isotonic_sizing import WalkForwardIsotonicSizer
from layer4_calibration.pcrc import ProvenanceConformalController

# Threshold above which the R-EECR refusal mass crosses the veto line.
REFUSAL_MASS_THRESHOLD = 0.6
#
# Whether crossing that line actually vetoes a trade. Measured on the 1,895 Gold
# Snap entry bars (docs/EXPERIMENTS_E1_E4.md, E6): the fused refusal mass is
# effectively binary (874 bars < 0.001, 138 at ~0.45, 883 at >= 0.999, nothing
# between 0.5 and 0.9) because conflict_k only takes the discrete values
# {0, 0.5, 0.9} that one-hot sources can produce. Every threshold in (0.5, 0.9)
# therefore behaves identically, and the vetoed bars are the BEST trades
# (mean +$63.50, 72% win) versus +$10.49 / 56.6% for the unvetoed ones: a
# conflict between the rule source and 6-bar momentum on a pullback inside a
# trend is the breakout EA's setup, not a corrupted feed. Vetoing it lifted PF
# only from 1.29 to 1.32 while discarding 84% of net profit.
#
# So the mass is advisory by default: it is computed, reported and recorded for
# provenance, but it does not gate orders.
#
# E14 (2026-12-08) re-measured the mass after fusion became order-free and
# aggregate. It is now a CONTINUUM (1,895 entry bars: p50 0.407, p90 0.592,
# p95 0.636, p99 0.708, max 0.910), so 0.6 is no longer a point in a gap -- it
# refuses ~8% of entries. The synthetic fault injection (rule/momentum forced
# apart, K = 0.85 in a stable regime) lands at 0.573, BELOW the benign p90, so
# no threshold separates corruption from a pullback on this quantity. The veto
# therefore stays advisory, and the fault-injection path is keyed on the raw
# conflict K (SCENARIO_CONFLICT_K) -- the quantity the injection actually
# creates -- so the safety path stays exercised without inventing a mass cut.
REFUSAL_MASS_VETO = False
#
# Whether a `False` expansion flag from the K=2 head actually refuses an entry.
# Measured on the same 1,895 Gold Snap entry bars (docs/EXPERIMENTS_E1_E4.md, E7):
# the head's p_expand at entry bars is a near-degenerate atom (p10 0.4095,
# median 0.4229, p90 0.4469, sd 0.0159), so the 0.43 cut bisects a dense mode:
# 817 bars (43%) sit within +-0.01 of it. The head is also badly miscalibrated
# for its own label here (mean p 0.426 vs an observed expansion rate of 0.210,
# AUC 0.534). The rule keeps 641 bars at PF 1.797 vs 1.619 ungated, but a
# permutation test over the same cut size puts that at p=0.063 for PF and
# p=0.415 for net (null mean net $13,679 vs observed $14,142): the gate buys no
# money, only a higher per-trade ratio on a third of the trades. Worst, it is
# era-dependent and inverted out of sample — refused bars beat kept bars at
# PF 1.949 vs 1.063 (2012-16) and 1.974 vs 1.842 (2017-21), and only the
# 2022-26 block favours the cut; a walk-forward cut chosen on the first half
# collapses to t*=0.404 (i.e. no filter) and matches ungated PF 1.488 vs 1.491.
#
# So the flag is advisory by default: reported and recorded, not enforced. The
# hard rule stays reachable through the flag (and is what the Layer-2 guardian
# documents), because a client-attested `False` from the gate snapshot still
# refuses. Note this also fixes refusal attribution: the guardian checks
# expansion before the composite score, so a low-m_t bar with a False flag was
# being relabelled META_COGNITIVE_SCORE_TOO_LOW (138 of 144 such refusals
# actually failed the expansion rule, not the score).
VOL_EXPANSION_VETO = False
# Nominal feed health used when a scenario knob is inactive.
NOMINAL_LATENCY_MS = 20.0
MAX_LATENCY_MS = 2000.0
# P-CRC history retention window. The provenance quantile is O(history^2), so
# unbounded history makes per-bar cost cubic over a long replay/rebuild. Keep
# the last SETTLE_WINDOW settled outcomes (decaying-memory conformal), pruning
# the oldest record from the provenance graph as each new outcome settles.
#
# 60 was too small to estimate a 95% conformal tail: measured marginal coverage
# was 0.7378 against a 0.95 target, flat across years and volatility regimes,
# while a 500-sample static quantile on the identical score stream reached
# 0.9461 (docs/EXPERIMENTS_E1_E4.md, E4). 500 recovers the tail without the
# O(window) rebuild that a re-seed-per-overflow would cost; incremental pruning
# is O(1) amortised per settled bar.
SETTLE_WINDOW = 500
# Minimum tail length for a bit-identical seek/rebuild of ALL rolling
# chain windows (P-CRC node store + bounded coverage audit + 200-bar
# conformal scaling history): SETTLE_WINDOW bars fill P-CRC first, then a
# second SETTLE_WINDOW bars produce settled coverages & q_rel values solely
# from the full-window P-CRC.
REBUILD_TAIL_BARS = 2 * SETTLE_WINDOW + 1
#
# Chain-level conformal-radius ceiling, as a fraction of price. This is the
# chain's only remaining hard refusal after the expansion rule (E7) and the
# refusal mass (E6) were made advisory, so its calibration decides whether the
# gate is a selector or a safety net.
#
# The guardian's generic default (0.02) is not usable here: on the 1,895 Gold Snap
# entry bars (docs/EXPERIMENTS_E1_E4.md, E9) the P-CRC half-width has median
# 0.0068, p90 0.0172 and max 0.0322, so 0.02 is ~p93 of the whole sample AND below
# the 2012-16 median (0.0237). It therefore refused 85% of 2012-16 entries, 0% of
# 2017-21 and 0.95% of 2022-26 — a tautology of the volatility level, not a risk
# signal. The refused cohort was the BETTER one (PF 1.846 vs 1.595, mean +$34 vs
# +$20), removing it cost $4,895, and the gain was not significant against random
# removal (permutation p=0.17). Note 2% of price is ~7x a 1H gold ATR, i.e. inside
# normal conditions.
#
# A distribution-relative bound was measured too (E10/E11). It looks strong at a
# 500-ENTRY window (29 bars, PF 0.624) but collapses to 8 bars and PF 1.076 when
# reproduced with the chain's actual 200-bar per-bar baseline, so wiring that
# machinery in would be a no-op dressed as a control. Instead the absolute bound
# is recalibrated to a genuine dislocation: 0.05 is ~1.6x the widest interval
# observed over 15 years (~20x ATR at $2,000), so it refuses only true regime
# breaks. On benign data the gate then refuses nothing and the chain is an
# identity map; that is the measured result, and the refusal rules are safety
# guards, not alpha filters.
CHAIN_MAX_CONFORMAL_RADIUS = 0.05
#
# Lookback used to measure the regime entropy H(R_t) that conditions the R-EECR
# discount. It is the Shannon entropy of the rule classifier's own labels over
# the last N bars, normalised by log2(3): a data-derived quantity that rises
# when the tape is flipping between regimes and falls when it is stable.
# Warm-up (fewer than N/2 bars) returns None so the resolver falls back to its
# static map rather than inventing certainty from two observations.
REGIME_ENTROPY_WINDOW = 20
#
# Conflict level that defines a FAULT-INJECTED evidence conflict (the
# `evidence_conflict` scenario plants adversarial rule/momentum sources). The
# scenario is keyed on the raw conflict mass K because that is exactly what the
# injection creates; it is NOT keyed on the discounted refusal mass, which also
# depends on the regime entropy and therefore varies with the tape.
SCENARIO_CONFLICT_K = 0.5
# Target coverage of the P-CRC interval, used by the guardian's calibration
# self-audit (see _coverage_brier).
PCRC_TARGET_COVERAGE = 0.95
# Predictive risk gate: OnlineBayesMeta (P(loss) + ucb_lambda * u_epi) calibrated
# walk-forward by WalkForwardIsotonicSizer (refuse_quantile=0.80, min_samples=150).
# Active by default; cold-starts safely to nominal approval/1.0x until 150
# settled trades accumulate.
PREDICTIVE_RISK_VETO = True
META_REFUSE_QUANTILE = 0.80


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
        edl: Optional[BinaryExpansionHead] = None,
        resolver: Optional[RegimeConflictResolver] = None,
        pcrc: Optional[ProvenanceConformalController] = None,
        guardian: Optional[MetaCognitiveGuardian] = None,
        refusal_mass_veto: Optional[bool] = None,
        vol_expansion_veto: Optional[bool] = None,
        max_conformal_radius_atr: Optional[float] = None,
        predictive_risk_veto: Optional[bool] = None,
    ) -> None:
        self.symbol = symbol
        self.timeframe = timeframe
        self.strategy_id = strategy_id
        # Binary volatility-expansion head (K=2) for this symbol/timeframe.
        # None => sensor-only mode: no u veto, no expansion refusal (edl_mode="none").
        # The archived 3-class regime net is deliberately never loaded here.
        self.edl = edl if edl is not None else BinaryExpansionHead.resolve(symbol, timeframe)
        self.resolver = resolver or RegimeConflictResolver()
        self.pcrc = pcrc or ProvenanceConformalController(target_coverage=0.95)
        # Default guardian accepts nominal in-distribution EDL uncertainty (0.52-0.56) while catching true shocks (>0.60).
        # The radius ceiling is the chain's shock threshold (see CHAIN_MAX_CONFORMAL_RADIUS).
        self.guardian = guardian or MetaCognitiveGuardian(
            max_epistemic_uncertainty=0.60,
            max_conformal_radius=CHAIN_MAX_CONFORMAL_RADIUS,
            max_conformal_radius_atr=max_conformal_radius_atr)
        # Radius unit is decided by the guardian's configuration, never inferred
        # from a number: an ATR ceiling switches the whole radius test to ATR
        # units, and a relative ceiling keeps the fraction-of-price test that
        # E9/E10/E11 calibrated. See MetaCognitiveGuardian.radius_unit.
        self.radius_unit = self.guardian.radius_unit
        self.refusal_mass_veto = REFUSAL_MASS_VETO if refusal_mass_veto is None \
            else bool(refusal_mass_veto)
        self.vol_expansion_veto = VOL_EXPANSION_VETO if vol_expansion_veto is None \
            else bool(vol_expansion_veto)
        self.predictive_risk_veto = PREDICTIVE_RISK_VETO if predictive_risk_veto is None \
            else bool(predictive_risk_veto)
        self.scenario = ScenarioState()

        # Rolling window (mirrors RegimeClassifier.WINDOW) for features.
        self._window: List = []
        self._closes: List[float] = []
        # Strictly causal O(1) 19-D stationary feature extractor shared identically
        # with offline BarEDL training (mutated only in evaluate(), reset in rebuild()).
        self._feature_stream = StationaryFeatureStream()
        # Last forecast still awaiting its outcome (settled on the next bar).
        self._pending: Optional[Dict] = None
        self._settle_counter: int = 0
        self._covered_history: List[bool] = []
        self._covered_count: int = 0
        # Settled-outcome records retained for deterministic P-CRC re-seeding.
        self._settle_records: List[Dict] = []
        # Dynamic sizing histories (appended by evaluate() only, never by preview_current()).
        self._q_rel_history: List[float] = []
        # Deployed sizing map: walk-forward isotonic u -> P(loss), fitted only on
        # trade outcomes the session has already realised. It replaces the fixed
        # u cuts (0.5x above 0.38, 1.5x below 0.25) that put 72% of a 1,895-trade
        # sample on the de-leveraging rung with no calibration behind them
        # (docs/EXPERIMENTS_E1_E4.md, E3/E3b). Cold start is nominal 1.0.
        self.sizer = WalkForwardIsotonicSizer()
        self.online_meta = OnlineBayesMeta(
            min_samples=DEFAULT_META_MIN_SAMPLES,
            refit_every=DEFAULT_META_REFIT_EVERY,
            reg_lambda=DEFAULT_META_REG_LAMBDA,
            ucb_lambda=DEFAULT_META_UCB_LAMBDA,
        )
        self.meta_sizer = WalkForwardIsotonicSizer(
            min_samples=DEFAULT_META_MIN_SAMPLES,
            refit_every=DEFAULT_META_REFIT_EVERY,
            refuse_quantile=META_REFUSE_QUANTILE,
        )
        # Measured regime-label entropy inputs (see _regime_entropy) and the
        # running calibration self-audit that feeds the guardian's Brier penalty
        # (see _coverage_brier).
        self._regime_history: List[Regime] = []
        self._coverage_brier_sum: float = 0.0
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
    @staticmethod
    def _median(vals: List[float]) -> float:
        s = sorted(vals)
        n = len(s)
        return float(s[n // 2]) if n % 2 else 0.5 * (float(s[n // 2 - 1]) + float(s[n // 2]))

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

    def _regime_entropy(self) -> Optional[float]:
        """Measured H(R_t) in [0, 1] from the recent regime-label mix.

        Causal: only bars already pushed by evaluate() are counted. Returns
        None during warm-up (< REGIME_ENTROPY_WINDOW/2 labels), which makes the
        resolver fall back to its documented static map.
        """
        hist = self._regime_history
        if len(hist) < REGIME_ENTROPY_WINDOW // 2:
            return None
        counts: Dict[str, int] = {}
        for r in hist:
            counts[r.value] = counts.get(r.value, 0) + 1
        n = float(len(hist))
        entropy = -sum((c / n) * math.log2(c / n) for c in counts.values())
        return min(1.0, entropy / math.log2(3.0))

    def _coverage_brier(self) -> Optional[float]:
        """Brier score of the P-CRC interval's own coverage claim.

        The chain emits exactly one probability it can be held to: the interval's
        nominal coverage (0.95). Every settled forecast supplies its realisation
        (`settled_covered`), so mean squared error against that probability is a
        genuine calibration audit of the object the guardian's S_drift judges.

        `m_t` is deliberately NOT audited this way: it is a distance from the
        (1,1,1) safety origin, not a win probability, so a Brier score over
        "won the trade" would score a category error (measured: it tightened the
        gate by 37 entry bars and cost $1,538 with p=0.89 against random).

        O(1) per bar: the sum is maintained as forecasts settle.
        """
        n = len(self._covered_history)
        if n < 10:
            return None
        return self._coverage_brier_sum / n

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
        features_19f = self._feature_stream.push_bar(bar)
        epoch = self._epoch(bar.timestamp)
        features = self._features_for(bar)
        price = float(bar.close)
        # Regime-label history for the measured entropy proxy. Mutating path
        # only: preview_current() must not change what the next bar computes.
        self._regime_history.append(self._rule_classify(features))
        if len(self._regime_history) > REGIME_ENTROPY_WINDOW:
            self._regime_history = self._regime_history[-REGIME_ENTROPY_WINDOW:]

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
            self._coverage_brier_sum += (PCRC_TARGET_COVERAGE
                                         - (1.0 if settled_covered else 0.0)) ** 2
            if settled_covered:
                self._covered_count += 1
            if len(self._covered_history) > SETTLE_WINDOW:
                dropped = self._covered_history.pop(0)
                self._coverage_brier_sum -= (PCRC_TARGET_COVERAGE
                                             - (1.0 if dropped else 0.0)) ** 2
                if dropped:
                    self._covered_count -= 1
                if self._coverage_brier_sum < 0.0:
                    self._coverage_brier_sum = 0.0
            self._settle_records.append({
                "node_id": f"rc_{self._settle_counter}",
                "prediction": self._pending["prediction"],
                "outcome": outcome,
                "slippage": slip,
                "timestamp": epoch,
            })
            if len(self._settle_records) > SETTLE_WINDOW:
                self._trim_pcrc()
            settled_outcome = outcome
            self._settle_counter += 1

        snapshot, pending = self._build_snapshot(
            bar, features, price, epoch, spread, settled_outcome, settled_covered,
            feed_health=feed_health, features_19f=features_19f)
        # Sizing histories grow only here (mutating path), never in preview_current().
        q_rel = float(snapshot.get("quantile_q", 0.0) or 0.0)
        if q_rel > 0.0:
            self._q_rel_history.append(q_rel / max(price, 1e-12))
            if len(self._q_rel_history) > 200:
                self._q_rel_history = self._q_rel_history[-200:]
        self._pending = pending
        self.last_snapshot = snapshot
        return snapshot

    def _build_snapshot(self, bar, features, price, epoch, spread,
                        settled_outcome, settled_covered,
                        feed_health: Optional[Dict] = None,
                        features_19f: Optional[np.ndarray] = None) -> "Tuple[Dict, Dict]":
        """Read-only: EDL -> R-EECR -> P-CRC -> Guardian for the current bar
        under the CURRENT scenario. Shared by evaluate() (mutating) and
        preview_current() (read-only)."""
        # --- 1. Binary expansion head (u + P(expansion)) + rule regime ------
        # Regime comes from the deterministic rule classifier; the archived
        # 3-class net is deliberately not used (collapsed HIGH_VOL labels,
        # nominally-flat u). The model contributes u and the expansion flag.
        regime = self._rule_classify(features)
        rule_beliefs = {r: (1.0 if r == regime else 0.0) for r in Regime}

        feat_head = None
        if self.edl is not None:
            if self.edl.input_dim == N_FEATURES_19F:
                feat_head = features_19f
            elif self._window:
                feat_head = features_4d(
                    [b.close for b in self._window],
                    [b.high for b in self._window],
                    [b.low for b in self._window],
                )
        if self.edl is not None and feat_head is not None and np.all(np.isfinite(feat_head)):
            out = self.edl.predict(feat_head)
            u: Optional[float] = round(float(out.u), 6)
            p_expand: Optional[float] = round(float(out.p_expand), 6)
            vol_flag: Optional[bool] = bool(out.expansion)
            edl_mode = "binary"
        else:
            u = None
            p_expand = None
            vol_flag = None
            edl_mode = "none"

        meta_features: Optional[List[float]] = None
        if features_19f is not None and np.all(np.isfinite(features_19f)):
            if edl_mode == "binary" and p_expand is not None and u is not None:
                meta_features = [float(v) for v in features_19f] + [float(p_expand), float(u)]
            else:
                meta_features = [float(v) for v in features_19f]

        # --- 2. R-EECR -----------------------------------------------------
        # Source 1 replaces the discarded model's directional mass with an
        # expansion-weighted prior: on trend bars the rule direction is diluted
        # by P(expansion) into THETA (expansion = movement without direction);
        # non-trend regimes carry a vacuous theta prior. Feeding a duplicate
        # one-hot of the rule here instead double-counted conviction and spiked
        # the conflict refusal rate to ~40%.
        if regime == Regime.TRENDING:
            p_prior = p_expand if p_expand is not None else 0.0
            prior_beliefs = {
                Regime.TRENDING: max(1e-6, 1.0 - p_prior),
                Regime.RANGING: min(1.0, p_prior),
            }
        else:
            prior_beliefs = {Regime.RANGING: 1.0}
        mass_functions = [
            self._edl_mass(prior_beliefs),
            self._rule_mass(features),
            self._momentum_mass(self._forecast_return(regime)),
        ]
        fusion: FusedEvidenceOutcome = self.resolver.resolve_fusion(
            mass_functions, regime, regime_entropy=self._regime_entropy())

        # --- 3. P-CRC ------------------------------------------------------
        forecast_return = self._forecast_return(regime)
        prediction = float(price * (1.0 + forecast_return))
        interval = self.pcrc.calibrate_prediction(prediction, current_time=epoch)

        # --- 4. Guardian ---------------------------------------------------
        feed = self._feed_health(spread, feed_health)
        # P-CRC quantiles are in price units, so the radius handed to the
        # guardian is always price-relative. If the guardian is configured with
        # an ATR ceiling it converts this against ATR/price itself, so the two
        # units can never be compared directly (E9/B4).
        q_rel = interval.quantile_q / max(price, 1e-12)
        atr = float(getattr(features, "atr", 0.0) or 0.0)
        vol_ratio = (atr / price) if (atr > 0.0 and price > 0.0) else None
        brier = self._coverage_brier()
        gd = self.guardian.inspect_decision(
            strategy_id=self.strategy_id,
            feed_health=feed,
            conformal_radius=q_rel,
            regime=regime,
            regime_entropy=fusion.regime_entropy,
            epistemic_uncertainty=u if u is not None else 0.0,
            # False -> LOW_VOLATILITY_EXPANSION hard refusal; None (no head) -> inactive.
            vol_expansion_detected=vol_flag,
            # Only meaningful in ATR mode; the guardian raises if its ATR
            # ceiling is set and this is missing.
            volatility_ratio=vol_ratio,
            # Realised-outcome calibration self-audit, None until 10 outcomes.
            brier_score=brier,
        )
        approved = gd.approved
        reason = gd.refusal_reason

        # The expansion hard rule is advisory unless the policy enables it. The
        # guardian checks the flag BEFORE the composite score, so a `False` flag
        # masks a genuine m_t refusal; defer to the score rule it preempted
        # instead of refusing (the overrides below still apply).
        if not self.vol_expansion_veto and reason == "LOW_VOLATILITY_EXPANSION":
            approved = gd.composite_score >= self.guardian.min_composite_score
            reason = None if approved else "META_COGNITIVE_SCORE_TOO_LOW"

        # Override attribution if explicit fault-injection scenario or higher-priority hard rule tripped:
        # 1. Stale market feed takes highest precedence.
        if feed.is_stale:
            approved = False
            reason = "STALE_MARKET_FEED"
        # 2. R-EECR evidential conflict (Zadeh's paradox) takes precedence over generic
        # uncertainty. Advisory unless the policy enables it or a fault is injected.
        elif (self.refusal_mass_veto and fusion.refusal_mass >= REFUSAL_MASS_THRESHOLD) \
                or (self.scenario.evidence_conflict
                    and fusion.conflict_k >= SCENARIO_CONFLICT_K):
            approved = False
            reason = "R_EECR_REFUSAL_MASS"
        # 3. Spread blowout / broker feed degradation collapsing composite score M_t.
        #    Only the score rule may be attributed here. Relabelling an earlier
        #    hard rule was silently rewriting the ledger: measured on the 1,895
        #    Gold Snap entry bars (E8), 144 refusals were reported as
        #    META_COGNITIVE_SCORE_TOO_LOW while every one of them had actually
        #    tripped CONFORMAL_RADIUS_EXCEEDED first (s_drift == 0.1, q_rel > 0.02)
        #    and only inherited a low m_t as a consequence. The first tripped rule
        #    is the true cause, so it is never overwritten.
        elif (self.scenario.spread_mult >= 3.0
              or gd.composite_score < self.guardian.min_composite_score) \
                and reason in (None, "META_COGNITIVE_SCORE_TOO_LOW"):
            if not approved and gd.composite_score < self.guardian.min_composite_score:
                reason = "META_COGNITIVE_SCORE_TOO_LOW"

        # --- Layer 3+4 Predictive Meta-Risk (OnlineBayesMeta + Isotonic) ------
        meta_out: Optional[BayesMetaOutcome] = (
            self.online_meta.predict(meta_features)
            if (meta_features is not None and self.online_meta.ready())
            else None
        )
        pred_risk_refused = False
        if meta_out is not None and self.meta_sizer.ready():
            pred_risk_refused = bool(self.meta_sizer.should_refuse(meta_out.risk_ucb))

        # 4. Predictive risk gate (only when higher-priority hard/score rules passed).
        if approved and self.predictive_risk_veto and pred_risk_refused:
            approved = False
            reason = "PREDICTIVE_RISK_EXCEEDED"

        # --- Dynamic sizing: calibrated walk-forward isotonic ladder ---------
        # Prefers the calibrated predictive risk score `risk_ucb` from
        # OnlineBayesMeta -> meta_sizer once warm (>= 150 settled trades), falling
        # back gracefully to the raw-u sizer / nominal 1.0 during cold start.
        u_scale = 0.5 if (u is not None and u > 0.38) else \
            (1.5 if (u is not None and u < 0.25 and vol_flag is True) else 1.0)
        conf_scale = 1.0
        if q_rel > 0.0 and len(self._q_rel_history) > 10:
            conf_scale = min(1.5, max(0.0, self._median(self._q_rel_history) / q_rel))
        if meta_out is not None and self.meta_sizer.ready():
            iso_scale = float(self.meta_sizer.size_scale(meta_out.risk_ucb))
            size_scale = round(iso_scale, 4)
            size_scale_source = (
                "bayes_meta_isotonic"
                if self.meta_sizer._trailing_cuts() is not None
                else "bayes_meta_cold_start"
            )
        elif meta_out is not None:
            iso_scale = 1.0
            size_scale = 1.0
            size_scale_source = "bayes_meta_cold_start"
        elif u is not None:
            iso_scale = float(self.sizer.size_scale(u))
            size_scale = round(iso_scale, 4)
            size_scale_source = "isotonic" if self.sizer.ready() else "isotonic_cold_start"
        else:
            iso_scale = 1.0
            size_scale = 1.0
            size_scale_source = "nominal_no_u"

        fused = fusion.fused_masses
        settled_total = len(self._covered_history)
        snapshot = {
            "bar_index": len(self._window) - 1,
            "timestamp": bar.timestamp,
            "price": price,
            "regime": regime.value,
            "epistemic_u": u,
            "beliefs": {r.value: float(v) for r, v in rule_beliefs.items()},
            "vol_expansion_prob": p_expand,
            "vol_expansion_refused": bool(vol_flag is False),
            "vol_expansion_veto": bool(self.vol_expansion_veto),
            "edl_mode": edl_mode,
            # R-EECR
            "conflict_k": round(float(fusion.conflict_k), 6),
            "entropy": round(float(fusion.regime_entropy), 6),
            "discount_lambda": round(float(fusion.discount_factor), 6),
            "refusal_mass": round(float(fusion.refusal_mass), 6),
            "refusal_mass_exceeded": bool(fusion.refusal_mass >= REFUSAL_MASS_THRESHOLD),
            "refusal_mass_veto": bool(self.refusal_mass_veto),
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
            # Radius normalisation + calibration self-audit telemetry. atr_radius
            # is the measured ATR-unit width, so a ceiling can be chosen from
            # data instead of picked per instrument.
            "atr": round(atr, 8),
            "atr_radius": round(q_rel / vol_ratio, 6) if vol_ratio else None,
            "radius_unit": self.guardian.radius_unit,
            "brier_score": None if brier is None else round(float(brier), 6),
            "size_scale": size_scale,
            "size_scale_source": size_scale_source,
            "isotonic_scale": round(iso_scale, 4),
            "u_scale": round(u_scale, 4),
            "conf_scale": round(conf_scale, 4),
            "sizer_samples": self.sizer.samples,
            "meta_p_loss": round(float(meta_out.p_loss), 6) if meta_out is not None else None,
            "meta_u_epi": round(float(meta_out.u_epi), 6) if meta_out is not None else None,
            "meta_risk_ucb": round(float(meta_out.risk_ucb), 6) if meta_out is not None else None,
            "predictive_risk_refused": bool(pred_risk_refused),
            "predictive_risk_veto": bool(self.predictive_risk_veto),
            "meta_samples": self.online_meta.samples,
            "meta_sizer_samples": self.meta_sizer.samples,
            "meta_features": meta_features,
            "vol_expansion_detected": vol_flag,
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
            bar, features, price, epoch, spread, None, None,
            feed_health=feed_health, features_19f=self._feature_stream.current())
        return snap

    # ------------------------------------------------------------------
    # P-CRC retention: keep the last SETTLE_WINDOW settled outcomes by dropping
    # the oldest record (and its provenance node) once the window rolls. The
    # retained set is identical to re-seeding from the tail with the ORIGINAL
    # bar-epoch timestamps (so weights match an unbounded run over that window),
    # but costs O(1) amortised per settled bar instead of O(window).
    # ------------------------------------------------------------------
    def _trim_pcrc(self) -> None:
        self._settle_records = self._settle_records[-SETTLE_WINDOW:]
        self.pcrc.trim_history(SETTLE_WINDOW)

    # ------------------------------------------------------------------
    # Deterministic warm-up (seek/jump). Sequential over the same bars so
    # `rebuild(prefix)` is bit-identical to a sequential `evaluate` run.
    # `cumulative_base` lets a tail-only rebuild continue the session's
    # settled-counter (provenance_nodes) so a jump into a large prefix
    # reports the same total as a full rebuild.
    # ------------------------------------------------------------------
    def record_trade_outcome(
        self,
        uncertainty: Optional[float],
        loss: bool,
        entry_features: Optional[Sequence[float]] = None,
        risk_score: Optional[float] = None,
    ) -> None:
        """Feed one realised trade outcome to the predictive meta & sizing models.

        Every argument MUST come from the decision/entry bar, never the exit bar.
        Calling this in time order (on close) keeps every fit strictly causal.
        """
        if uncertainty is not None:
            self.sizer.observe(float(uncertainty), bool(loss))
        if risk_score is not None:
            self.meta_sizer.observe(float(risk_score), bool(loss))
        if entry_features is not None:
            self.online_meta.observe(entry_features, bool(loss))

    def rebuild(self, bars, spread: float = 0.0, cumulative_base: int = 0,
                trade_outcomes: Optional[List[Tuple]] = None) -> Dict:
        self._window = []
        self._closes = []
        self._feature_stream.reset()
        self._pending = None
        self._settle_counter = int(cumulative_base)
        self._covered_history = []
        self._covered_count = 0
        self._settle_records = []
        self._q_rel_history = []
        self._regime_history = []
        self._coverage_brier_sum = 0.0
        self.last_snapshot = None
        # Re-seed a fresh P-CRC so provenance reflects ONLY this prefix.
        self.pcrc = ProvenanceConformalController(target_coverage=0.95)
        # Re-seed the meta & sizing models from the outcomes already realised before
        # this bar (in order), so a seek reproduces the sequential run's state.
        self.sizer = WalkForwardIsotonicSizer()
        self.online_meta.reset()
        self.meta_sizer = WalkForwardIsotonicSizer(
            min_samples=DEFAULT_META_MIN_SAMPLES,
            refit_every=DEFAULT_META_REFIT_EVERY,
            refuse_quantile=META_REFUSE_QUANTILE,
        )
        for rec in (trade_outcomes or []):
            u_val = rec[0]
            loss_val = rec[1]
            feat_val = rec[2] if len(rec) > 2 else None
            risk_val = rec[3] if len(rec) > 3 else None
            self.record_trade_outcome(
                u_val, loss_val, entry_features=feat_val, risk_score=risk_val
            )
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