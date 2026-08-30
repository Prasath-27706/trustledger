# TrustLedger

Personal, self-hosted trading operations platform. Companion engineering repo for:

> *Evidential Deep Learning for Self-Monitored Risk Calibration Across
> Autonomous Multi-Account Financial System*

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
