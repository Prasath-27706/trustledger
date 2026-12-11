"""
Layer 4 — Provenance-Conditioned Conformal Recalibration Controller (P-CRC)
Implementation of Algorithm 1 (P-CRC) and the Provenance Feedback Controller operator P: (Pi_t, Theta_t) -> Theta_{t+1}.

Transforms non-stationary sequential predictions into distribution-free coverage bounds
where non-conformity scores are weighted by structural provenance graph distances d_prov.
"""
import math
import numpy as np
from dataclasses import dataclass, field
from typing import List, Tuple, Optional
from layer4_calibration.provenance import ProvenanceGraphState, ProvenanceNode, CausalEdge


@dataclass
class ConformalInterval:
    """Represents the distribution-free prediction coverage bound C_t(X)."""
    prediction: float
    lower_bound: float
    upper_bound: float
    quantile_q: float
    target_coverage: float
    effective_sample_size: float


@dataclass
class CalibrationOutcomeRecord:
    """Historical execution record storing prediction, outcome, slippage, and provenance node id."""
    node_id: str
    prediction: float
    outcome: float
    slippage: float
    timestamp: float
    non_conformity_score: float = 0.0


class ProvenanceConformalController:
    """
    Provenance Feedback Controller (PFC) implementation using non-parametric Conformal Prediction.
    Maps graph state Pi_t and current calibration state Theta_t to updated state Theta_{t+1}.
    """
    def __init__(self, target_coverage: float = 0.95, slippage_penalty_gamma: float = 0.5, prov_scale: float = 150.0) -> None:
        self.target_coverage = target_coverage  # 1 - epsilon (e.g. 0.95 for 95% coverage)
        self.gamma = slippage_penalty_gamma      # Penalty weight for execution slippage
        # Provenance decay scale, in HOPS along the provenance chain (1 hop = one
        # settled prediction), because d_prov is a graph distance. With the old
        # default of 1.0 the kernel exp(-d/1.0) collapsed the weighted quantile onto
        # roughly the single newest outcome: measured Kish ESS 1.5 and 0.724 marginal
        # coverage against a 0.95 target. At 150 the ESS is ~270 and coverage is
        # 0.9588 on 6,000 XAUUSD bars (docs/EXPERIMENTS_E1_E4.md). Callers that want
        # an effectively uniform window over the retained history should pass a
        # scale >= the retention window.
        self.prov_scale = prov_scale
        self._history: List[CalibrationOutcomeRecord] = []
        self._graph = ProvenanceGraphState()
        # True while every record is parented to the record before it, i.e. the
        # provenance graph is a single linear chain. Then d_prov(record, latest)
        # is just the index difference and the BFS in compute_path_distance can be
        # skipped entirely (identical distance, O(1) instead of O(max_depth)).
        self._linear_chain = True

    def record_execution(self, node_id: str, prediction: float, actual_outcome: float, slippage: float, timestamp: float, depth: int = 0, parent_id: Optional[str] = None) -> float:
        """
        Calculates non-conformity score alpha_t and appends outcome node to provenance graph.
        alpha_t = |y_t - y_hat_t| + gamma * slippage
        """
        alpha = abs(actual_outcome - prediction) + self.gamma * abs(slippage)
        record = CalibrationOutcomeRecord(
            node_id=node_id,
            prediction=prediction,
            outcome=actual_outcome,
            slippage=slippage,
            timestamp=timestamp,
            non_conformity_score=alpha
        )
        
        # Connect to previous node in history if parent_id not explicitly given
        expected_parent = self._history[-1].node_id if self._history else None
        if parent_id is None:
            parent_id = expected_parent
        if parent_id != expected_parent:
            # A caller introduced a branch/depth-1 edge: fall back to the graph BFS.
            self._linear_chain = False

        self._history.append(record)

        # Register node in provenance graph state Pi_t
        p_node = ProvenanceNode(
            node_id=node_id,
            node_type="execution_outcome",
            timestamp=timestamp,
            metadata={"non_conformity_score": alpha, "slippage": slippage},
            depth=depth
        )
        self._graph.add_node(p_node)

        # Connect causal edge in graph DAG
        if parent_id and self._graph.get_node(parent_id):
            edge = CausalEdge(
                source_id=parent_id,
                target_id=node_id,
                relation_type="wasInformedBy"
            )
            self._graph.add_edge(edge)

        return alpha

    def trim_history(self, max_records: int) -> int:
        """Retain at most `max_records` settled outcomes, oldest first.

        Bounded-memory retention for long replays. Dropping the oldest records
        incrementally (instead of rebuilding the controller from the tail) keeps
        the retained set identical to a fresh re-seed while costing O(dropped)
        rather than O(window) per call. Returns the number of records dropped.
        """
        excess = len(self._history) - max(0, int(max_records))
        if excess <= 0:
            return 0
        dropped = self._history[:excess]
        self._history = self._history[excess:]
        for rec in dropped:
            self._graph.remove_node(rec.node_id)
        return excess

    def compute_provenance_quantile(self, current_time: float, anchor_id: Optional[str] = None) -> Tuple[float, float]:
        """
        Computes empirical quantile q_alpha weighted by structural provenance decay kernel w_i = exp(-d_prov / prov_scale).
        Returns (q_alpha, effective_sample_size).
        """
        if not self._history:
            return 1.0, 0.0

        # Default anchor node to the most recent historical execution if not specified
        if anchor_id is None and self._history:
            anchor_id = self._history[-1].node_id

        scores = []
        weights = []

        # Linear-chain fast path: with every record parented to its predecessor and
        # the newest record as anchor, d_prov = hops + 0.1*log1p(|dt|) where hops is
        # the index distance. This is exactly compute_path_distance's result, without
        # a BFS per record (which made a large retention window O(window^2) in BFS).
        if self._linear_chain and anchor_id == self._history[-1].node_id:
            last = len(self._history) - 1
            anchor_ts = self._history[last].timestamp
            for idx, rec in enumerate(self._history):
                d_prov = float(last - idx) + 0.1 * math.log1p(abs(rec.timestamp - anchor_ts))
                w_i = math.exp(-d_prov / max(0.1, self.prov_scale))
                if w_i > 1e-6:
                    scores.append(rec.non_conformity_score)
                    weights.append(w_i)
            return self._quantile_from(scores, weights)

        # Records further than this from the anchor carry a decay weight below the
        # 1e-6 skip threshold below, so a depth-limited BFS returns identical
        # quantiles while avoiding an O(|V|) traversal per history record.
        weight_cutoff = 1e-6
        max_depth = int(math.ceil(self.prov_scale * math.log(1.0 / weight_cutoff))) + 1

        for rec in self._history:
            w_i = self._graph.get_provenance_decay_weight(
                rec.node_id, current_time=current_time, anchor_id=anchor_id, kernel_scale=self.prov_scale,
                max_depth=max_depth
            )
            if w_i > weight_cutoff:
                scores.append(rec.non_conformity_score)
                weights.append(w_i)

        return self._quantile_from(scores, weights)

    def _quantile_from(self, scores: List[float], weights: List[float]) -> Tuple[float, float]:
        """Weighted empirical quantile + Kish effective sample size.
        Shared by the linear-chain fast path and the general graph BFS path."""
        if not scores:
            return 1.0, 0.0

        scores_arr = np.array(scores)
        weights_arr = np.array(weights)

        # Sort scores and compute cumulative sum of weights
        sort_idx = np.argsort(scores_arr)
        sorted_scores = scores_arr[sort_idx]
        sorted_weights = weights_arr[sort_idx]

        cum_weights = np.cumsum(sorted_weights)
        total_weight = cum_weights[-1]

        # Effective Sample Size (Kish's ESS)
        ess = (np.sum(weights_arr) ** 2) / np.sum(weights_arr ** 2)

        # Find empirical quantile for target coverage (1 - epsilon)
        target_weight = self.target_coverage * total_weight
        quantile_idx = np.searchsorted(cum_weights, target_weight)
        quantile_idx = min(quantile_idx, len(sorted_scores) - 1)

        q_alpha = float(sorted_scores[quantile_idx])
        # Zero-width protection only: the meaningful floor is applied in
        # calibrate_prediction(), relative to the prediction (price).
        return max(q_alpha, 1e-6), float(ess)

    def calibrate_prediction(self, prediction: float, current_time: float, anchor_id: Optional[str] = None) -> ConformalInterval:
        """
        Generates dynamic prediction interval C_t(X) = [y_hat - q_alpha, y_hat + q_alpha].
        """
        q_alpha, ess = self.compute_provenance_quantile(current_time, anchor_id=anchor_id)
        # Floor is RELATIVE to the prediction (price at every gating caller).
        # The old absolute 0.01 floor ate ~46% of the guardian's 0.02 radius
        # budget on low-priced FX but nothing on gold — a cross-asset bias.
        floor = 1e-4 * abs(float(prediction)) if prediction else 1e-4
        q_alpha = max(q_alpha, floor)
        return ConformalInterval(
            prediction=prediction,
            lower_bound=prediction - q_alpha,
            upper_bound=prediction + q_alpha,
            quantile_q=q_alpha,
            target_coverage=self.target_coverage,
            effective_sample_size=ess
        )

