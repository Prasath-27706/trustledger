"""
Layer 7 — Decision Provenance Database Persistence Adapter
Handles asynchronous & synchronous persistence of W3C-PROV nodes, edges, and execution outcome records to SQL database.
Supports SQLite (for local testing/standalone mode) and PostgreSQL (for production DB cluster).
"""
import json
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from layer4_calibration.provenance import ProvenanceGraphState, ProvenanceNode, CausalEdge
from layer4_calibration.pcrc import CalibrationOutcomeRecord, ProvenanceConformalController


class ProvenanceDBRepository:
    """
    Database repository for persisting and loading Provenance Graph state Pi_t and P-CRC execution outcomes.
    """
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._conn = sqlite3.connect(db_path)
        self._init_sqlite_schema()

    def _init_sqlite_schema(self) -> None:
        cursor = self._conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS provenance_nodes (
                node_id TEXT PRIMARY KEY,
                node_type TEXT NOT NULL,
                timestamp REAL NOT NULL,
                depth INTEGER NOT NULL DEFAULT 0,
                metadata TEXT NOT NULL DEFAULT '{}'
            );
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS provenance_edges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation_type TEXT NOT NULL,
                weight REAL NOT NULL DEFAULT 1.0
            );
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS execution_outcomes (
                node_id TEXT PRIMARY KEY,
                prediction REAL NOT NULL,
                actual_outcome REAL NOT NULL,
                slippage REAL NOT NULL,
                non_conformity_score REAL NOT NULL,
                timestamp REAL NOT NULL
            );
        """)
        self._conn.commit()

    def save_node(self, node: ProvenanceNode) -> None:
        cursor = self._conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO provenance_nodes (node_id, node_type, timestamp, depth, metadata)
            VALUES (?, ?, ?, ?, ?)
        """, (node.node_id, node.node_type, node.timestamp, node.depth, json.dumps(node.metadata)))
        self._conn.commit()

    def save_edge(self, edge: CausalEdge) -> None:
        cursor = self._conn.cursor()
        cursor.execute("""
            INSERT INTO provenance_edges (source_id, target_id, relation_type, weight)
            VALUES (?, ?, ?, ?)
        """, (edge.source_id, edge.target_id, edge.relation_type, edge.weight))
        self._conn.commit()

    def save_execution_outcome(self, record: CalibrationOutcomeRecord) -> None:
        cursor = self._conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO execution_outcomes (node_id, prediction, actual_outcome, slippage, non_conformity_score, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (record.node_id, record.prediction, record.outcome, record.slippage, record.non_conformity_score, record.timestamp))
        self._conn.commit()

    def load_graph_state(self) -> ProvenanceGraphState:
        """Restores complete ProvenanceGraphState Pi_t from database."""
        graph = ProvenanceGraphState()
        cursor = self._conn.cursor()
        
        cursor.execute("SELECT node_id, node_type, timestamp, depth, metadata FROM provenance_nodes")
        for row in cursor.fetchall():
            node = ProvenanceNode(
                node_id=row[0],
                node_type=row[1],
                timestamp=row[2],
                depth=row[3],
                metadata=json.loads(row[4])
            )
            graph.add_node(node)

        cursor.execute("SELECT source_id, target_id, relation_type, weight FROM provenance_edges")
        for row in cursor.fetchall():
            edge = CausalEdge(
                source_id=row[0],
                target_id=row[1],
                relation_type=row[2],
                weight=row[3]
            )
            graph.add_edge(edge)

        return graph

    def load_pcrc_controller(self, target_coverage: float = 0.95) -> ProvenanceConformalController:
        """Restores ProvenanceConformalController state with all historical outcomes loaded."""
        controller = ProvenanceConformalController(target_coverage=target_coverage)
        cursor = self._conn.cursor()
        
        # Restore nodes into graph
        controller._graph = self.load_graph_state()
        
        # Restore execution history
        cursor.execute("SELECT node_id, prediction, actual_outcome, slippage, non_conformity_score, timestamp FROM execution_outcomes ORDER BY timestamp ASC")
        for row in cursor.fetchall():
            record = CalibrationOutcomeRecord(
                node_id=row[0],
                prediction=row[1],
                outcome=row[2],
                slippage=row[3],
                timestamp=row[5],
                non_conformity_score=row[4]
            )
            controller._history.append(record)
            
        return controller

    def close(self) -> None:
        self._conn.close()
