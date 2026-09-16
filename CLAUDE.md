# TrustLedger — Claude AI Agent Instructions & Permanent Rules

## 1. MANDATORY PRODUCTION CHANGE LOGGING DIRECTIVE (STRICT REQUIREMENT)
Whenever you fix a bug, change architecture, or modify code in production:
1. **Log in `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md`:**
   - Problem description & user observation.
   - Root causes diagnosed.
   - Files modified with explicit diff summary.
   - Verification commands run and test outputs.
2. **Update `ai_context/PROJECT_MEMORY.md`:**
   - Update any changed mechanism thresholds, architecture states, or active rules.
3. **NEVER make silent code changes.** The context must constantly grow alongside the codebase so future agents and the inventor have a complete, traceable learning history.

## 2. SYSTEM RAM CONSTRAINT (< 8GB RAM)
- The host system has strictly 8GB of total RAM.
- **NEVER** run heavy background processes, full Monte Carlo bootstrap simulations, or headless Chrome/Puppeteer/Selenium browser automation.
- **ALWAYS** use lightweight verification: syntax checks (`node -c`), targeted unit tests (`pytest tests/test_specific.py`), or single-file node checks.

## 3. CORE CODEBASE LOCATION
- Primary working code: `trustledger_repo_skeleton/trustledger/`
  - Backend: `api/main.py`, `layer0_execution/`, `layer2_validation/`, `layer3_regime/`, `layer4_calibration/`
  - Frontend: `frontend/index.html`, `frontend/app.js`, `frontend/orderflow_chart.js`, `frontend/trading_engine.js`, `frontend/broker_engine.js`
- Documentation & Context:
  - `ai_context/PROJECT_MEMORY.md` (stable anchor)
  - `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` (development history & audit log)
  - `docs/AGENTS_CONTEXT.md` (agent handoff)
