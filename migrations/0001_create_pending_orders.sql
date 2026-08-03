-- Migration: Create pending_orders table for Layer 0 Idempotency Order Gateway
-- Reference: FR-13, NFR-1, NFR-2
-- Date: 2026-07-10

CREATE TABLE IF NOT EXISTS pending_orders (
    idempotency_key VARCHAR(255) PRIMARY KEY,
    account_id VARCHAR(255) NOT NULL,
    instrument VARCHAR(255) NOT NULL,
    side VARCHAR(50) NOT NULL,
    size DOUBLE PRECISION NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'utc'),
    status VARCHAR(50) NOT NULL DEFAULT 'pending'
);
