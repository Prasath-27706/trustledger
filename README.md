# TrustLedger

Personal, self-hosted trading operations platform. Companion engineering repo for:

> *System and Method for Calibration-Driven Risk Budget Allocation Across
> Independently-Governed Trading Accounts Under Externally Imposed Compliance
> Constraints*

See `docs/` for the full Capstone Report (novelty, literature review, patent
material) and the SRS & Development Plan (architecture, requirements, tech
stack, timeline, verification/validation plan). **Read the SRS before writing
any code in a new layer** — each module below is a stub that should be filled
in against its corresponding requirement IDs (FR-x / NFR-x) from Section 3 of
the SRS.

## Layer Map

| Folder | Layer | Status |
|---|---|---|
| `layer0_execution/` | Execution Reliability (idempotency, retry) | Stub |
| `layer1_data/` | Data Ingestion (depth-agnostic schema) | Stub |
| `layer2_validation/` | Strategy Validation Pipeline | Stub |
| `layer3_regime/` | Regime Classifier | Stub |
| `layer4_calibration/` | Calibration Engine (core novel — see report) | Stub |
| `layer5_accounts/` | Account Aggregation | Stub |
| `layer6_reconciliation/` | CCDRR Reconciliation Engine (**patent claim**) | Stub |
| `layer7_journal/` | Trade Journal & Behavioral Analytics | Stub |
| `api/` | FastAPI backend serving the dashboard | Stub |

## Getting Started

```bash
cp .env.example .env      # fill in broker/data credentials — never commit .env
docker compose up -d      # starts postgres, timescaledb, api
docker compose logs -f api
```

Requires Docker + Docker Compose. Python 3.11+ if running anything outside
containers (e.g. notebooks for early data exploration).

## Development Discipline

- **Every design decision goes in `DECISIONS.md`, dated, before or as you make it.**
  This is both your dissertation methodology section and, if the patent
  process ever asks, evidence of independent conception dates.
- **Every module you get an AI coding tool to generate gets manually traced
  against its SRS requirement ID before merging** (SRS Section 8.1). Don't
  merge code you haven't read.
- Two-week sprints. See SRS Section 7.1 for cadence and how it aligns with
  VIT review checkpoints.
