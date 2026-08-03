"""
Layer 4 — Provenance-Conditioned Conformal Recalibration Controller (P-CRC)
Implementation of Algorithm 1 (P-CRC) and the Provenance Feedback Controller operator P: (Pi_t, Theta_t) -> Theta_{t+1}.

Transforms non-stationary sequential predictions into distribution-free coverage bounds
where non-conformity scores are weighted by structural provenance graph distances d_prov.
"""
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
    def __init__(self, target_coverage: float = 0.95, slippage_penalty_gamma: float = 0.5, prov_scale: float = 1.0) -> None:
        self.target_coverage = target_coverage  # 1 - epsilon (e.g. 0.95 for 95% coverage)
        self.gamma = slippage_penalty_gamma      # Penalty weight for execution slippage
        self.prov_scale = prov_scale            # Provenance decay scale parameter
        self._history: List[CalibrationOutcomeRecord] = []
        self._graph = ProvenanceGraphState()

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
        if parent_id is None and self._history:
            parent_id = self._history[-1].node_id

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

        for rec in self._history:
            w_i = self._graph.get_provenance_decay_weight(
                rec.node_id, current_time=current_time, anchor_id=anchor_id, kernel_scale=self.prov_scale
            )
            if w_i > 1e-6:
                scores.append(rec.non_conformity_score)
                weights.append(w_i)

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
        return max(q_alpha, 0.01), float(ess)

    def calibrate_prediction(self, prediction: float, current_time: float, anchor_id: Optional[str] = None) -> ConformalInterval:
        """
        Generates dynamic prediction interval C_t(X) = [y_hat - q_alpha, y_hat + q_alpha].
        """
        q_alpha, ess = self.compute_provenance_quantile(current_time, anchor_id=anchor_id)
        return ConformalInterval(
            prediction=prediction,
            lower_bound=prediction - q_alpha,
            upper_bound=prediction + q_alpha,
            quantile_q=q_alpha,
            target_coverage=self.target_coverage,
            effective_sample_size=ess
        )

