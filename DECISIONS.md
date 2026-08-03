# Design Decisions Log

One entry per significant design choice. Date it. Keep the "why," not just the
"what" — this is your dated evidence trail and your dissertation's
methodology section at the same time.

---

### 2026-07-10 — PostgreSQL persistence for Layer 0 Idempotent Order Gateway
Implemented SQL-based transaction boundaries and raw SQL migrations instead of an in-memory dictionary or SQLAlchemy's `create_all()` logic. By utilizing an async connection engine and explicitly committing the `pending` order state to disk *before* attempting the injected execution callback (`send_fn`), we guarantee that any hardware/power failures or broker API connection timeouts will preserve the exact order request state. Furthermore, choosing raw SQL migrations (`migrations/0001_create_pending_orders.sql`) avoids the unnecessary overhead of Alembic setup while ensuring schema tracking.
Reference: FR-13, NFR-1, NFR-2.

### 2026-07-10 — Decoupling Layer 1 Ingestion from Layer 5 Broker metadata
We established an explicit, self-contained instrument metadata lookup table within Layer 1's Dukascopy provider. Coupling the data decompression logic (specifically the point multipliers) to Layer 5 Account/Broker schemas would violate strict modular boundaries (e.g. NFR-6). Since the historical data provider's representation format is independent of what any future execution broker defines for its trading symbols, Layer 1 must manage its own normalization logic to transform raw historical feeds into standardized `Tick` values. This ensures data integrity validation (FR-1) can run in backtests without requiring an active Layer 5 Broker connection or schema.
Reference: FR-1.

### 2026-07-08 — Deployment model: modular monolith, not microservices
Chose a single Python process organised into per-layer packages over a
distributed microservices architecture. The CCDRR patent claim concerns the
*logical* non-cooperation between accounts (each AccountAgent only ever sees
its own account's state), not a requirement for physical network separation.
A monolith is dramatically easier for one person to build and debug, and the
module boundaries below are kept clean enough to split into real services
later if ever required.
Reference: SRS Section 2.1.

### 2026-07-08 — Data layer: depth-agnostic schema from day one
Layer 1's internal order-book representation (price / size / order-count) is
deliberately generic rather than modelled on any one provider's fixed fields.
Populated today from Dukascopy/HistData (L1), extensible later to IBKR (L2)
and Databento/LOBSTER-style feeds (true L3, market-by-order) without
structural rework.
Reference: SRS Section 5, capstone report Section 5 (Layer 1 description).

### 2026-07-08 — Broker/data provider chosen for Month 1 spike
[FILL IN: which broker you are actually trading with today — OANDA does not
accept Indian residents, so this must be the author's existing MT4/5 broker
or an equivalent, decided before Week 1 coding begins.]

### 2026-07-08 — Trade journal integrated into the calibration engine, not built as a separate app
Layer 7 treats discretionary (manually placed) trades as an implicit signal
source subject to the same per-regime Beta-distribution trust scoring as any
algorithmic strategy, rather than building a standalone journal app alongside
the system. Reuses the Layer 4 mechanism already required elsewhere.
Reference: capstone report Section 5.7.

### 2026-07-08 — Process model: hybrid Waterfall (Layers 0-3, 5) + Spiral/risk-driven (Layers 4, 6, 7)
Foundational, well-understood layers are planned and built once; the novel
research core (calibration, reconciliation, journal integration) is built
iteratively, spike-first, resolving the riskiest open question each
two-week sprint before hardening it.
Reference: SRS Section 7.

<!-- Add new entries above this line, most recent at the top or bottom —
     just be consistent. -->
