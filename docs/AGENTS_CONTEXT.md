# Project Context for AI Agent — TrustLedger

You are continuing a patent-prosecution dual-track project. Read ALL context below, then proceed.

---

## IMPORTANT: START HERE

1. **MANDATORY CONTEXT UPDATE RULE (CRITICAL):** Every time you fix a bug, change architecture, or modify code in production, you MUST immediately log the problem description, root causes, files modified, and verification results into `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` and update `ai_context/PROJECT_MEMORY.md`. NEVER leave a fix undocumented!
2. **RAM CONSTRAINT (<8GB):** The host machine has only 8GB RAM. Avoid running heavy Monte Carlo runs or browser-based automated tests that consume 90%+ RAM and crash VS Code. Run lightweight tests only.
3. **The working code is in `trustledger_repo_skeleton/trustledger/`**

---

## PROJECT OVERVIEW

**What:** TrustLedger — a personal trading operations platform with a patent-pending core.

**Dual-track strategy:**
- **Track 1 (IP/Patent):** Protect the **Provenance Feedback Controller (PFC)** and **R-EECR** mechanisms under USPTO standards. Avoid §101 (*Alice*) rejection by grounding in technical execution feedback, not abstract math.
- **Track 2 (Production):** Full-stack personal trading platform replacing TradingView, QuantConnect, Sierra Chart. Broker API feeds (OANDA/Dukascopy), event-driven execution (NautilusTrader), immutable audit DB (TimescaleDB/PostgreSQL).

**The inventor:** Final-year CS (Data Science) student at VIT Vellore, India. 4+ years discretionary forex trading. Self-funding, building this as both capstone project and personal trading infrastructure.

---

## HOW THE IDEA WAS FOUND

1. **Initial phase:** User asked an AI assistant to research the financial/trading industry for a capstone project. The assistant searched for gaps in algorithmic trading, ML in forex, backtest overfitting, regime detection, LLM trading agents, etc.

2. **Research scope:** 18 literature papers, 26+ patents, 25 product competitive-intelligence reports, 16 GitHub project analyses, 2 survey tables. See `prior_artsearch/` for the full corpus.

3. **Key gap identified:** No system combines **heterogeneous evidence fusion + formal confidence calibration + meta-cognitive self-assessment + decision provenance** in an integrated pipeline for high-stakes decision support. 15 of 25 trading platforms have zero decision-support features.

4. **Previous patent failure:** The inventor's prior patent (Data Quality Certification) was rejected for "obvious aggregation of known techniques." This project was designed to avoid that exact trap.

5. **Core insight distilled into:** The **Provenance Feedback Controller (PFC)** — using execution provenance as an active state variable in uncertainty calibration, not a passive audit log.

---

## CURRENT ARCHITECTURE

```
trustledger/
├── layer0_execution/       # Idempotent order execution (UUID key, state machine)
├── layer1_data/            # Provider-agnostic data ingestion (adapter pattern)
├── layer2_validation/      # Meta-Cognitive Guardian (trade refusal)
├── layer3_regime/          # R-EECR: Evidential conflict resolver + regime classifier
├── layer4_calibration/     # P-CRC: Provenance-weighted conformal prediction ← CORE
├── layer5_accounts/        # Multi-account aggregation
├── layer6_reconciliation/  # Risk reconciliation across accounts
├── layer7_journal/         # W3C-PROV provenance DB persistence
├── benchmarks/             # Empirical benchmark suite for §103 defense
├── tests/                  # 26 passing tests
├── migrations/             # SQL schema migrations
├── docs/                   # Design documentation
├── api/                    # API layer
├── DECISIONS.md            # Architecture decision records
├── requirements.txt
└── docker-compose.yml
```

---

## WHAT THE PATENT EXAMINER HAS ACCEPTED

1. **Dynamic Shannon entropy** in `conflict_resolver.py:compute_regime_entropy` — actually computes `-Σ p_i·log₂(p_i)` over live mass distributions. Examiner withdrew §112 objection.
2. **Non-linear L2 convex hull** in `guardian.py:inspect_decision` — `M_t = 1 - sqrt(0.4*(1-S_feed)² + 0.4*(1-S_drift)² + 0.2*(1-S_regime)²)`. Examiner withdrew §112 objection.

## WHAT THE PATENT EXAMINER STILL REJECTS (YOUR TASK)

**Critical finding #1 — P-CRC does not use the provenance graph:**
`pcrc.py:87` calls `get_provenance_decay_weight` without passing `anchor_id`. In `provenance.py:108`, the `anchor_id` check fails, so the code always falls through to:
```python
d_prov = abs(current_time - node.timestamp) / 3600.0 + node.depth * 0.5
```
The BFS `compute_path_distance` at line 109 is **dead code**. Fix: modify `pcrc.py` to pass the current execution node as `anchor_id` so the graph edges are actually traversed.

**Critical finding #2 — Benchmark uses straw-man baseline:**
`benchmarks/empirical_benchmark_suite.py` compares P-CRC against an unweighted sliding window (size 50). The examiner says an EWMA-weighted conformal predictor would match P-CRC. Fix: add an EWMA-weighted baseline to the benchmark.

**Remaining §101 objection:** The examiner still considers the claims abstract math. The "physical coupling" argument (slippage in non-conformity score) was rejected as just arithmetic. May need narrower claim language tying to specific hardware execution control.

---

## TEST SUITE (26 passing, must stay green)

```bash
tests/test_empirical_benchmark.py
tests/test_layer0_idempotency.py
tests/test_layer1_dukascopy.py
tests/test_layer1_schema.py
tests/test_layer2_guardian.py
tests/test_layer3_conflict_resolver.py
tests/test_layer4_calibration.py
tests/test_layer4_pcrc_benchmark.py
tests/test_layer7_provenance_db.py
```

---

## KEY FILES TO READ

| File | Why |
|:---|:---|
| `PATENT_EXAMINER_SECOND_ACTION.md` | **Start here — current state of rejections** |
| `PATENT_EXAMINER_REJECTION_ACTION.md` | Original rejection for reference |
| `prior_artsearch/APPLICANT_RESPONSE_TO_OFFICE_ACTION.md` | Our response to first rejection |
| `prior_artsearch/PATENT_NOVELTY_AND_STRATEGY_REPORT.md` | Full patent strategy with claims |
| `prior_artsearch/MASTER_R_AND_D_SYNTHESIS.md` | Complete research synthesis |
| `trustledger_repo_skeleton/trustledger/DECISIONS.md` | Architecture decisions |
| `DEVELOPMENT_AND_EXECUTION_JOURNAL.md` | Full project audit log |

---

## LATEST MILESTONES (September 2026)

1. **15-Year Institutional Gold Dataset (2011–2026, 43,151 Bars):**
   - Exported from MT5 and cross-validated with London Strategic Edge (LSE). Stored in `data/XAUUSD_1h.csv`.
2. **Gold Evidential Neural Network Calibrated (`models/xauusd_1h/`):**
   - 4-feature Dirichlet EDL predicting forward regimes, volatility expansion, and epistemic uncertainty $u = K/S$.
3. **Honest, Unbiased Baseline Validated:**
   - Gold Snap Clean Room EA v1.0 (`EAs/Gold Snap  v1.0.mq5`) produces 60.53% Win Rate, 1.62 Profit Factor, 5.43% Max Drawdown ($1,664), and 3.43 Sharpe under realistic adverse-first execution and $0.35/oz spread.
4. **Layer 4 Conformal Risk Control (P-CRC) Validated:**
   - Dynamic sizing ($0.0\times$ veto, $0.5\times$ defensive, $1.0\times$ nominal, $1.5\times$ alpha) boosted Profit Factor from 1.62 to 1.80, slashed peak drawdown by 44.3% ($1,664 down to $927), and expanded Sharpe to 3.78.
5. **Next Objective: Built-In MT5-Style Strategy Tester GUI & Offline Engine:** — **COMPLETE (2026-09-03)**
    - Dockable MT5 panel (`frontend/strategy_tester.js`, `frontend/index.html`, `frontend/style.css` — `Ctrl+T` / `⚡ Strategy Tester` header toggle, 7 tabs: Overview / Settings / Inputs / Results / Graph / Trades / Journal).
    - Offline engine `backtest/strategy_registry.py` (GoldSnap / TopBottomEA / Moving Average Breakout, `data/XAUUSD_1h.csv` + Parquet, adverse-first intrabar, P-CRC 0.0x/0.5x/1.0x/1.5x, `_compute_metrics`, report persistence `reports/tester/*.json`).
    - REST: `GET /tester/strategies`, `GET /tester/data_catalog`, `POST /tester/run`, `POST /tester/optimize`, `GET /tester/reports`.
    - Verified: `node -c` OK, `run_strategy_backtest(...mode='pcrc')` → $14,586 / PF 1.7 / 871 trades; 22 tests green. See `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` §18.
    - Next: visual intrabar tick animation polish, multi-timeframe XAUUSD M1 expansion, Walk-Forward + PBO guard in tester.

6. **Dynamic Lifecycle & MT5 Headless vs GUI — COMPLETE (2026-09-07) — Simple**
    - **Problem:** Always-on `api/bridge/frontend` used ~1.5GB since login; clicking original MetaTrader 5 failed with `nodrv_CreateWindow` / `IPC send failed` because headless held `WINEPREFIX` on `Xvfb :99` and marker was fresh for 300s (5 min) so VS Code close still kept services for 5 min.
    - **Simple fix:** Headless now isolated on `Xvfb :99` (`scripts/run_bridge_xvfb.sh`); clickable MT5 now via `scripts/launch_mt5_gui.sh` (pauses watcher, stops headless, `DISPLAY=:1` GUI, restores on close) and patched original `~/.local/share/applications/mt5.desktop` (removed duplicate `mt5-gui.desktop`). Watcher `scripts/idle_watcher.sh` now keeps if `VS Code` (`pgrep -x code` exact) **OR** `opencode` with vault `cwd` **OR** browser heartbeat (`frontend/app.js` → `POST /api/v1/browser_ping` every 15s, `is_browser_open` `mtime<45s`); marker age `300s → 65s`, removed self-matching `lsof` fallback. Services `disabled` (not `default.target`), only `trustledger-idle-watcher.service` `enabled` (`poll 10s` `grace 45s` → stop ~80–110s after close).
    - **Use:** Open vault in VS Code/Antigravity/`opencode` or `http://localhost:8080` → start in ~10s. Close all three → stop in ~60–90s, `free -h` +700 MB. MT5 GUI = click original icon. See `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` §30 and `ai_context/PROJECT_MEMORY.md` Dynamic Lifecycle.
    - **Next:** Optional VPS split (API+frontend on 2GB VPS, bridge via tunnel) if you want laptop idle even while browsing; currently local-only dynamic (your choice 4a).

