# TRUSTLEDGER — MASTER AGENT HANDOFF PROMPT

Copy and paste the prompt below into the new AI tool/agent.

---

```markdown
# MISSION: BUILD THE TRUSTLEDGER NATIVE STRATEGY TESTER (MT5-STYLE GUI & OFFLINE ENGINE)

You are continuing the development of **TrustLedger**, an institutional trading operations platform with patent-pending evidential uncertainty calibration and risk-control mechanisms.

Your working directory is:
`/media/prasath/Local disk(E:)/Softwares/Obsidian/My Vault/MT Software/trustledger_repo_skeleton/trustledger/`

---

## 1. MANDATORY CONTEXT & RULES (READ BEFORE TOUCHING ANY CODE)

You MUST read and strictly adhere to the following project anchors:
1. **`AGENTS.md` and `CLAUDE.md` (Root Directory):**
   - **MANDATORY CONTEXT UPDATE DIRECTIVE:** Whenever you fix a bug, change architecture, or modify production code, you MUST immediately log the problem description, root causes, files modified, and test outputs in `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` and update `ai_context/PROJECT_MEMORY.md`. NEVER make silent code changes!
   - **STRICT RAM CONSTRAINT (< 8GB RAM):** The host machine has strictly 8GB of total RAM. NEVER run heavy headless browser automation (Puppeteer/Selenium), massive Monte Carlo loops, or unindexed memory-hogging tasks that crash VS Code. ALWAYS use lightweight syntax verification (`node -c`), targeted unit tests, or fast vectorized Python (<150MB RAM).
2. **`ai_context/PROJECT_MEMORY.md`:** Stable anchor of project status, calibrated thresholds, and active mechanics.
3. **`docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` (Sections 16 & 17):** Read how we validated the 15-year Gold dataset (43,151 bars), diagnosed and fixed intra-bar lookahead bias, and confirmed Layer 4 Conformal P-CRC sizing.
4. **`docs/BACKTESTING_ENGINE_BUILD_PLAN.md` & `docs/FOREX_TESTER_DEEP_RESEARCH.md`:** Architecture docs on causal replay loops and intrabar fill conventions.

---

## 2. CURRENT PROJECT STATE & ASSETS

1. **Historical Dataset:**
   - Canonical 15-year dataset: `data/XAUUSD_1h.csv` (43,151 hourly bars, Nov 2, 2011 to Sep 3, 2026, 2.38 MB).
   - Also local minute/hourly stores in `data_store.py` (EURUSD, etc.).
2. **AI Evidential Model:**
   - Pre-trained Dirichlet Evidential Neural Network in `models/xauusd_1h/` (`edl_weights.npz` and `edl_norm_stats.npz`). Outputs Epistemic Uncertainty $u = K/S$ and Volatility Expansion probability.
3. **Core EA & Validated Baselines:**
   - Strategy: `Gold Snap Clean Room v1.0` (`EAs/Gold Snap  v1.0.mq5` logic) in `research_suite/gold_snap_benchmark.py`.
   - **Realistic Baseline (Adverse-first, $0.35 spread):** 1,895 trades, 60.53% Win Rate, 1.62 Profit Factor, $1,664 Max DD, 3.43 Sharpe.
   - **TrustLedger Binary Guard:** Vetoes $u > 0.50$ or Low Volatility Expansion (suppressed 238 toxic losses, saving $2,100+ in broker spread/commissions).
   - **Conformal P-CRC (Layer 4):** Dynamic sizing (0.0x veto, 0.5x defensive, 1.0x nominal, 1.5x alpha) boosted Profit Factor to **1.80**, slashed peak drawdown by **44.3% ($1,664 down to $927)**, and lifted Sharpe to **3.78**.

---

## 3. WHAT YOU NEED TO BUILD

The user wants a **Built-In Offline Strategy Tester** directly inside TrustLedger's web interface (`frontend/`), matching the layout and workflow of the **MetaTrader 5 (MT5) Strategy Tester** (like Bloomberg/QuantConnect grade). 
Traders must be able to backtest strategies completely offline from stored local data without typing Python commands or opening an AI chat.

### The MT5-Style Strategy Tester Interface to Implement:
Dock a collapsible bottom panel below the chart in `frontend/index.html` (toggleable via `⚡ Strategy Tester` in top header or `Ctrl+T`):

1. **Tabs Required:**
   - **`Overview` Tab:** Quick visual cards matching MT5:
     - `Single Test` (Standard backtest with full analytics report)
     - `Visual Mode` (Animated candlestick chart playback plotting orders live)
     - `Stress & Delays` (Friction & latency sensitivity tests)
     - `Optimization` (Parameter sweep grid)
     - `View Previous Results` (Stored backtest report library)
   - **`Settings` Tab (Matches MT5 Settings Screen):**
     - `Expert Dropdown`: Select strategy (`Gold Snap Clean Room v1.0`, `TopBottomEA`, `Moving Average Breakout`, or custom script).
     - `Symbol & Timeframe`: Dropdowns for offline data (`XAUUSD`, `EURUSD`; `1m`, `5m`, `15m`, `1H`, `4H`, `D1`).
     - `Date Range`: Start & End date pickers, or presets ("Last Year", "Entire History").
     - `Deposit & Leverage`: Input fields (default $10,000 USD, 1:100 leverage).
     - `Modeling Fidelity`: Dropdown:
       - `Every Tick / Intrabar (Adverse-First)` (Conservative, high precision)
       - `Open Prices Only` (Ultra-fast parameter scanning)
     - `Execution Delays / Friction`: Spread input (default 0.35 on Gold), slippage, and latency delay.
     - `TrustLedger Protection Gate (Dropdown)`:
       - `1. Pure Strategy Baseline (Raw)`
       - `2. TrustLedger Refusal Gate (Guardian)`
       - `3. Conformal Risk Control (P-CRC Dynamic Sizing)`
     - `Visual Mode Checkbox`: Toggle between high-speed batch mode and live visual chart playback.
     - `[Start] / [Stop] Button`: Bottom right launch button.
   - **`Inputs` Tab:** Strategy-specific input parameters (e.g. `InpPivotWing`, `InpRewardRisk`, `InpTrailArmPrice`, `InpTrailDistancePrice`) with value, start, step, and stop fields for optimization.
   - **`Results` Tab:** Core statistics card grid:
     - Net Profit, Gross Profit, Gross Loss
     - Profit Factor, Expected Payoff, Realized RR
     - Total Trades, Win Rate %, Loss Rate %
     - Max Drawdown ($ and %), Recovery Factor
     - Sharpe Ratio, Sortino Ratio, Calmar Ratio
     - PBO Score (Probability of Backtest Overfitting)
     - Toxic Fakeouts Suppressed & Commission Capital Saved
   - **`Graph` Tab:** Interactive high-resolution equity curve with watermark peak, drawdown underwater area chart, and buy/sell trade execution markers.
   - **`Trades` Tab:** Sortable, searchable execution ledger table (Open Time, Side, Volume/Lots, Entry Price, SL, TP, Close Time, Exit Price, Commission, Swap, Profit ($), Return (%), Exit Reason).
   - **`Journal` Tab:** Bar-by-bar execution log detailing tick events, guardian refusal reasons (`HIGH_EPISTEMIC_UNCERTAINTY`), and P-CRC sizing multipliers.

### Backend Architecture:
1. **`backtest/strategy_registry.py`:** Create a clean registry holding strategy definitions, metadata, configurable inputs, and execution adapters (wire in `GoldSnap`, `TopBottomEA`).
2. **`api/main.py`:** Add REST endpoints:
   - `GET /api/v1/tester/strategies`: Returns list of available EAs and their configurable parameters.
   - `GET /api/v1/tester/data_catalog`: Returns available local offline symbols, timeframes, date spans, and bar counts.
   - `POST /api/v1/tester/run`: Executes offline backtests asynchronously with progress streaming.
   - `GET /api/v1/tester/reports`: Retrieves saved backtest results.
3. **Frontend Integration:**
   - `frontend/strategy_tester.js`: Manages the Strategy Tester GUI, parameter bindings, API calls, equity curve rendering, and linking to visual chart playback.
   - `frontend/index.html` & `frontend/style.css`: Add the dockable MT5-style bottom panel with professional dark styling.

---

## 4. VERIFICATION & QUALITY STANDARDS

1. **Lightweight Syntax Checks:** Run `node -c frontend/strategy_tester.js` to ensure zero syntax errors.
2. **API Verification:** Verify offline execution using targeted Python test:
   ```bash
   python3 -c "from backtest.strategy_registry import run_strategy_backtest; res = run_strategy_backtest('GoldSnap', 'XAUUSD', '1H', '2023-01-01', '2026-09-03', mode='pcrc'); print('Profit:', res['report']['net_profit'])"
   ```
3. **Keep Existing 26 Unit Tests Passing:** Run `pytest tests/test_layer2_guardian.py tests/test_layer4_calibration.py`.

---

## 5. MANDATORY POST-IMPLEMENTATION CONTEXT UPDATE

Once your implementation is complete and verified:
1. Open `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` and append a new numbered section documenting:
   - What was built and why.
   - Explicit diff / files created or modified.
   - Exact verification commands run and their outputs.
2. Open `ai_context/PROJECT_MEMORY.md` and update the active feature state under Strategy Tester & Research.
3. Update `docs/AGENTS_CONTEXT.md` with your completion notes.
```
