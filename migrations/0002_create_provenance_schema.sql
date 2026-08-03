-- Migration: Create W3C PROV-compliant database tables for Decision Provenance Persistence (Pi_t)
-- Reference: Patent Strategy Report Section 1 & Section 4 (P-CRC Graph State)
-- Date: 2026-07-21

CREATE TABLE IF NOT EXISTS provenance_nodes (
    node_id VARCHAR(255) PRIMARY KEY,
    node_type VARCHAR(100) NOT NULL, -- 'evidence', 'signal', 'regime', 'execution_outcome'
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'utc'),
    depth INT NOT NULL DEFAULT 0,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS provenance_edges (
    id SERIAL PRIMARY KEY,
    source_id VARCHAR(255) NOT NULL REFERENCES provenance_nodes(node_id) ON DELETE CASCADE,
    target_id VARCHAR(255) NOT NULL REFERENCES provenance_nodes(node_id) ON DELETE CASCADE,
    relation_type VARCHAR(100) NOT NULL, -- 'wasDerivedFrom', 'wasGeneratedBy', 'wasInformedBy'
    weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'utc')
);

CREATE TABLE IF NOT EXISTS execution_outcomes (
    node_id VARCHAR(255) PRIMARY KEY REFERENCES provenance_nodes(node_id) ON DELETE CASCADE,
    prediction DOUBLE PRECISION NOT NULL,
    actual_outcome DOUBLE PRECISION NOT NULL,
    slippage DOUBLE PRECISION NOT NULL,
    non_conformity_score DOUBLE PRECISION NOT NULL,
    recorded_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'utc')
);

CREATE INDEX IF NOT EXISTS idx_prov_nodes_type ON provenance_nodes(node_type);
CREATE INDEX IF NOT EXISTS idx_prov_nodes_created ON provenance_nodes(created_at);
CREATE INDEX IF NOT EXISTS idx_prov_edges_source ON provenance_edges(source_id);
CREATE INDEX IF NOT EXISTS idx_prov_edges_target ON provenance_edges(target_id);
