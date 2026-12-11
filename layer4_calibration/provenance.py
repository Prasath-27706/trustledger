"""
Layer 4 — Decision Provenance Graph State (Pi_t)
W3C PROV-compliant Directed Acyclic Graph (DAG) for tracking decision lineage,
causal dependencies, execution paths, and structural path distances d_prov(i, j).

The Provenance Graph converts execution metadata into an active computational state (Pi_t)
consumed by the Provenance Feedback Controller (PFC).
"""
import math
from dataclasses import dataclass, field
from typing import Dict, List, Set, Optional, Tuple
from datetime import datetime, timezone


@dataclass(frozen=True)
class ProvenanceNode:
    """Represents a decision vertex v in V."""
    node_id: str
    node_type: str  # e.g., 'evidence', 'signal', 'regime', 'execution_outcome'
    timestamp: float
    metadata: Dict[str, float] = field(default_factory=dict)
    depth: int = 0  # Transformation lineage depth


@dataclass(frozen=True)
class CausalEdge:
    """Represents a directed causal dependency edge e in E (source_id -> target_id)."""
    source_id: str
    target_id: str
    relation_type: str  # e.g., 'wasDerivedFrom', 'wasGeneratedBy', 'wasInformedBy'
    weight: float = 1.0


class ProvenanceGraphState:
    """
    Represents the directed graph state Pi_t = (V, E, W) at time t.
    Supports structural path distance d_prov(i, j) calculation and temporal decay kernels.
    """
    def __init__(self) -> None:
        self._nodes: Dict[str, ProvenanceNode] = {}
        self._adjacency: Dict[str, List[CausalEdge]] = {}  # source -> list of edges
        self._reverse_adj: Dict[str, List[CausalEdge]] = {} # target -> list of incoming edges

    def add_node(self, node: ProvenanceNode) -> None:
        if node.node_id not in self._nodes:
            self._nodes[node.node_id] = node
            self._adjacency[node.node_id] = []
            self._reverse_adj[node.node_id] = []

    def add_edge(self, edge: CausalEdge) -> None:
        if edge.source_id in self._nodes and edge.target_id in self._nodes:
            self._adjacency[edge.source_id].append(edge)
            self._reverse_adj[edge.target_id].append(edge)

    def get_node(self, node_id: str) -> Optional[ProvenanceNode]:
        return self._nodes.get(node_id)

    def remove_node(self, node_id: str) -> bool:
        """Drop a node and every edge incident to it (O(deg) per endpoint).

        Used by retention: the P-CRC keeps a bounded window of settled outcomes,
        so the oldest node must leave the graph without a full rebuild. Retained
        nodes keep their remaining edges; the oldest survivor simply loses its
        parent, which the decay kernel already treats as a shorter path.
        """
        if node_id not in self._nodes:
            return False
        del self._nodes[node_id]
        outgoing = self._adjacency.pop(node_id, [])
        incoming = self._reverse_adj.pop(node_id, [])
        for edge in outgoing:
            peers = self._reverse_adj.get(edge.target_id)
            if peers is not None:
                self._reverse_adj[edge.target_id] = [
                    e for e in peers if e.source_id != node_id]
        for edge in incoming:
            peers = self._adjacency.get(edge.source_id)
            if peers is not None:
                self._adjacency[edge.source_id] = [
                    e for e in peers if e.target_id != node_id]
        return True

    def compute_path_distance(self, start_id: str, target_id: str, max_depth: Optional[int] = None) -> float:
        """
        Computes the structural provenance path distance d_prov(start_id, target_id)
        using graph shortest path weighted by edge costs and temporal distance.

        max_depth bounds the BFS radius. Callers that only care about distances whose
        decay weight is above their skip threshold can pass a bound, turning an
        O(|V|) traversal per record into an O(max_depth) one. Distances beyond the
        bound return the disjoint-component penalty, which decays to the same
        negligible weight the caller would have skipped anyway.
        """
        if start_id == target_id:
            return 0.0
        
        start_node = self._nodes.get(start_id)
        target_node = self._nodes.get(target_id)
        if not start_node or not target_node:
            return float('inf')

        # Temporal delta component
        time_delta = abs(start_node.timestamp - target_node.timestamp)
        temporal_cost = math.log1p(time_delta)

        # Graph distance using Breadth-First Search (BFS) for DAG depth
        visited: Set[str] = set()
        queue: List[Tuple[str, int]] = [(start_id, 0)]
        min_hops = float('inf')

        while queue:
            curr_id, hops = queue.pop(0)
            if curr_id == target_id:
                # FIFO order guarantees the first pop of the target is the shortest path.
                min_hops = hops
                break

            if max_depth is not None and hops >= max_depth:
                continue

            if curr_id not in visited:
                visited.add(curr_id)
                for edge in self._adjacency.get(curr_id, []):
                    queue.append((edge.target_id, hops + 1))
                for edge in self._reverse_adj.get(curr_id, []):
                    queue.append((edge.source_id, hops + 1))

        if min_hops == float('inf'):
            # Nodes reside in disjoint DAG components: apply topology-derived separation penalty.
            # Max component diameter is bounded by |V|; penalty scales with graph order.
            graph_order_penalty = max(10.0, float(len(self._nodes)))
            return temporal_cost + graph_order_penalty

        return float(min_hops) + 0.1 * temporal_cost

    def get_provenance_decay_weight(self, source_id: str, current_time: float, anchor_id: Optional[str] = None, kernel_scale: float = 1.0, max_depth: Optional[int] = None) -> float:
        """
        Computes structural provenance decay kernel w_i = exp(-d_prov / kernel_scale).
        Traverses DAG edges to compute structural distance d_prov(source_id, anchor_id).
        """
        node = self._nodes.get(source_id)
        if not node:
            return 0.0

        if anchor_id and anchor_id in self._nodes:
            d_prov = self.compute_path_distance(source_id, anchor_id, max_depth=max_depth)
        else:
            d_prov = abs(current_time - node.timestamp) / 3600.0 + node.depth * 0.5

        return math.exp(-d_prov / max(0.1, kernel_scale))
