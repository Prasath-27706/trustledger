# TrustLedger Project Memory

This file is the stable context anchor for AI tools. Read it before generated Code2Prompt packages. Update it when the project objective, architecture, validated results, or active constraints change.

## What TrustLedger Is

TrustLedger is a personal, self-hosted trading operations platform and capstone/patent companion project. It has two related but separate tracks:

1. Patent/research track: protect and validate the Provenance Feedback Controller, P-CRC, R-EECR, Meta-Cognitive Guardian, and related uncertainty/provenance mechanisms.
2. Production platform track: build a professional trading workspace with market data, charting, broker connectivity, replay, backtesting, execution, journal/audit, and AI assistance.

Do not collapse those tracks into one claim. Predictive validation, trading profitability, platform engineering, and patentability are separate questions.

## MANDATORY AGENT DIRECTIVE: Context-Driven Learning & Production Logging

> **CRITICAL RULE FOR ALL AI AGENTS ACROSS ALL TOOLS AND CHATS:**
> 1. **MANDATORY LOGGING:** Whenever ANY bug is fixed, feature is added, or architecture/code is modified in production, you MUST immediately record the issue, root causes, modified files, and verification details in `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md` and update `ai_context/PROJECT_MEMORY.md`.
> 2. **NO SILENT FIXES:** Never make code changes without updating context management. This ensures future AI agents in new sessions instantly know past problems and solutions, prevents regression cycles, and builds a comprehensive learning history for the inventor.
> 3. **LOW RAM PROTOCOL (<8GB):** The host machine has only 8GB RAM. Never launch heavy tests, Monte Carlo stress runs, or headless Chrome/browser automation that exceed memory limits and crash the IDE. Use lightweight checks (`node -c`, targeted single-file tests).

## Current Working Source

Primary implementation lives in:

`trustledger_repo_skeleton/trustledger/`

Important outer-vault context lives in:

- `docs/`
- `docs/architecture/`
- `prior_artsearch/`

The outer `docs/` folder is the first stop before coding because it contains the objective, architecture, phase history, reports, and prior AI handoff material.

## Architecture Snapshot

The platform architecture is layered and event-driven:

- Provider/feed layer normalizes broker, feed, CSV, replay, and simulator data.
- Market data engine owns canonical bars, ticks, quotes, order-book snapshots, and storage/replay inputs.
- Event bus is the required communication boundary between engines.
- Chart engine owns viewport, coordinate transforms, render scheduling, and layered canvas rendering.
- Broker Connectivity Layer decouples UI/platform code from MT5, FIX, Binance, OANDA, IBKR, and other connectors.
- Execution and validation layers gate orders, preserve idempotency, and record provenance.
- Journal/provenance layer persists audit trails and execution outcomes.

Direct cross-layer shortcuts are risky. Prefer the existing event bus, facade, engine, and model abstractions.

## Research Status

Recent Phase 8 and Phase 10 results confirmed:

- The primary predictive target is VOL_EXPANSION alongside Epistemic Uncertainty ($u \le 0.50$).
- 1H volatility expansion and uncertainty filtering have strong predictive and backtested validation.
- **Empirical Strategy Validation (15-Year Gold Snap EA Benchmark, 2011–2026, 43,151 Bars):**
  - Honest unbiased baseline: 60.53% Win Rate, 1.62 Profit Factor, $1,664 Max Drawdown (5.43%), 3.43 Sharpe Ratio.
  - Confirmed that TrustLedger's Refusal Gate (EDL Uncertainty $u \le 0.50$ + Volatility Expansion Gate + Guardian) filtered 600 noise trades (31.6% exposure reduction), eliminating 238 direct stop-outs.
  - Layer 4 Conformal Risk Control (P-CRC) dynamic sizing (0.0x refused, 0.5x defensive, 1.0x nominal, 1.5x alpha):
    - Boosted Profit Factor from **1.62 up to 1.80** (+0.18 surge).
    - Slashed peak dollar drawdown by **44.3% ($1,664 down to $927)**.
    - Expanded Sharpe Ratio from **3.43 up to 3.78** and Calmar Ratio from **24.07 to 26.16**.
  - Detailed Capstone Review Monograph: `docs/FACULTY_MODEL_EVALUATION_AND_DEFENSE_REPORT.md` (exact empirical walk-forward metrics, 4H dominance, and live verification commands).

## Active Feature — Strategy Tester & Research (September 2026)
- **Built-In Offline Strategy Tester**: MT5-style dockable bottom panel (`frontend/strategy_tester.js` + `frontend/index.html` `Ctrl+T`) — 7 tabs: Overview / Settings / Inputs / Results / Graph / Trades / Journal. Offline engine `backtest/strategy_registry.py` features automatic dynamic scanning of `trustledger/EAs/` directory (`Gold Snap Clean Room v1.0`, `The Gold Reaper MT5`, `TopBottomEA`, `Apex Gold Algo 2.0`, `Lizard EA 1.85`, `Nexorion Initium Novum EA 1.2`, `Piner EA Fix`, `3XComboAI 3.20`, etc.), running from `data/XAUUSD_1h.csv` (43,151 bars) + Parquet store, zero Python CLI or bridge required. Toggle: `⚡ Strategy Tester` header button or `Ctrl+T`.
- **Tester REST Surface**: `GET /api/v1/tester/strategies` (auto-scanned from EAs/), `GET /api/v1/tester/data_catalog`, `POST /api/v1/tester/run`, `POST /api/v1/tester/optimize`, `GET /api/v1/tester/reports`.
- **Metrics Parity**: Results grid: Net/Gross Profit/Loss, PF, Expected Payoff, Realized RR, Trades, Win/Loss%, Max DD ($/%), Recovery, Sharpe/Sortino/Calmar, PBO, Toxic Suppressed & Commission Saved. Graph: equity + drawdown underwater + trade markers on `st-equity-canvas`. Ledger: sortable execution table. Journal: bar-by-bar `HIGH_EPISTEMIC_UNCERTAINTY` veto log.
- **Fidelity Controls**: Modeling `Every Tick / Intrabar (Adverse-First)` (default) vs `Open Prices Only`; Gate dropdown `Pure Baseline` / `Guardian` / `P-CRC`; spread/slippage/latency inputs; deposit/leverage; presets Last Year / Entire History.
- **Verification (2026-09-04)**: Fixed IndentationError and numpy type serialization in `_sanitize`; `systemctl --user restart trustledger-api` live on :8000; verified `Gold_Snap_v1_0` (897 trades, $16,200 net profit, PF 2.0) and `The_Gold_Reaper_MT5` over HTTP API.

## Patent/Mechanism Status

Core patent-facing mechanisms include:

- P-CRC: provenance-conditioned conformal recalibration.
- R-EECR: regime-aware evidential entropy conflict resolver.
- Meta-Cognitive Guardian: refuses decisions under degraded data, drift, regime conflict, or uncertainty.
- Execution gate/socket interceptor: ties refusal to concrete execution inhibition.
- W3C-PROV graph and persistence: tracks causal lineage of decisions and outcomes.

When working on patent-facing code, preserve test evidence and avoid weakening the technical coupling between provenance, calibration, and execution control.

## Context Packaging Philosophy

Never blindly dump the full vault. The project contains:

- large CSV/tick datasets,
- generated model artifacts,
- binary EA/doc/presentation files,
- prior research corpora,
- credentials/local broker state,
- long conversation transcripts.

Use narrow profiles based on the task. Generated context should include this memory file, the active docs, and the relevant source/test files only.

## Recommended Profiles

- `overview`: project memory, root docs, architecture docs, README/DECISIONS, and high-level reports.
- `patent`: patent actions/responses, mechanism layers 0/2/3/4/6/7, benchmarks, migrations, and mechanism tests.
- `platform`: platform architecture, core engines, BCL, API, frontend, replay/storage/chart/drawing tests.
- `bcl`: broker connectivity docs and BCL implementation/tests.
- `research`: Phase 5-10 reports, real-data pipelines, EDL scripts, backtest/research suite, and related tests.
- `frontend`: UI, frontend engines, API surface, chart/drawing/workspace docs and tests.
- `changed`: a compact package for current Git changes inside the implementation repo.

## Safety Rules For AI Tools

- Never include `.env`, `.broker_config.json`, broker credentials, logs, PID files, local state, or generated audit JSONL unless explicitly redacted.
- Treat generated context as a snapshot, not the source of truth.
- Prefer asking for the exact task profile instead of pasting everything.
- When handing context to another model, include a clear task question at the top.
- Keep `ai_context/PROJECT_MEMORY.md` updated manually when project direction changes.

## Strategy Tester & Visual Testing Engine State

- **Strategy Registry (`backtest/strategy_registry.py`):** Automatically scans and registers all `.mq5` and `.ex5` Expert Advisors from `trustledger/EAs/`. Extracts real MQL5 input parameters, parses descriptions, and provides offline intrabar/open-prices backtesting with P-CRC conformal risk gates. Supports live user-configured spread, latency (ms), and slippage (pts) inputs. In P-CRC/Guardian mode, latency > 100 ms physically activates Layer 0 / Guardian refusal gates, suppressing 100% of trades (`LATENCY_SPIKE`), while baseline execution blindly executes.
- **Buy Sell Stop v4 EA (`buy sell stop v4.ex5`):** Specialized news & session-open straddle/breakout strategy for XAUUSD M1. Specifically designed for high-volatility events (armed ~5 min before news like NFP / US session open, active for 15–20 min). Features configurable `EventFilter` (`1 = NFP Only`, `2 = US Open`, `3 = Both`), pending Buy Stop / Sell Stop order placement, OCO cancellation, trailing stops, and protective SL/TP. Decoupled from TrustLedger P-CRC scaling and Guardian loss suppression to run 100% pure raw baseline tests.
- **Visual Mode Engine (`frontend/orderflow_chart.js` & `frontend/replay_engine.js`):** Authentic MetaTrader 5-style animated candlestick playback. Streams simulated backtest candles, synchronizes symbol/timeframe metadata across chart and UI, plots entry buy/sell arrows (`▲`/`▼`), stop-loss/take-profit levels, connecting dashed trade lines, exit cross markers (`✕`), and exit profit badges (`+$XX.XX` / `-$XX.XX`).
- **Playback Controls & Viewport Anchoring (`#replay-control-bar`):** Directly controls play/pause, step forward/backward, speed multiplier (1x–100x), seekable progress timeline, live equity counter, and bar-by-bar counter.
- **Automatic Price & Candle Anchoring (`anchorToCurrentPrice`):** In replay and visual strategy testing modes, the viewport dynamically anchors horizontal candles (~78% plot width with ~22% forward projection) and vertical prices to visible lookback candles + open trade SL/TP bounds with 16% breathing margin. Seamlessly toggles to free-scroll on manual pan with an on-canvas `[ 🎯 Recenter Price ]` glassmorphic button and double-click recentering. Real-time HUD and right price axis track active replay candle prices. Fully memory-safe for <8GB RAM host constraints.
- **P-CRC Dynamic Position Auto-Sizing (`frontend/app.js`):** Connected P-CRC Conformal Risk Control directly to on-chart Quick Trade execution and ReplayController. Features an active `#pcrc-auto-size-badge` chip inside the overlay displaying live multipliers ($1.5\times$ Alpha, $1.0\times$ Nominal, $0.5\times$ Defensive, $0.0\times$ Refusal). When active, requested trade volumes are dynamically calibrated against live Dirichlet epistemic uncertainty ($u$) and volatility expansion before dispatching orders. Supports manual toggle ON/OFF.

## Macroeconomic & NFP Datasets State (`data/macro/nfp/`)

- **NFP Master Dataset (`nfp_master_dataset_1939_2026.csv`):** 1,052 consecutive monthly observations from 1939 to 2026. Contains total payroll employment (`PAYEMS`), MoM headline changes, unemployment rate (`UNRATE`), wage growth (`CES0500000003`), exact calendar release dates, and UTC release timestamps (08:30 EST = 13:30/12:30 UTC).
- **Algorithmic Calendar (`nfp_algo_calendar_2007_2025.csv`):** 220 high-fidelity releases (2007–2025) with 100% complete consensus forecasts, actuals, surprises, and previous revisions across Non-Farm Employment, Unemployment Rate, and Average Hourly Earnings m/m.
- **Algo Helper Module (`nfp_loader.py`):** Provides fast caching, release lookup (`get_nearest_nfp`), volatility window detection (`is_nfp_window` for EA news blackouts/breakouts), and 3-factor composite USD macroeconomic scoring (`get_nfp_multi_factor_signal`).

## Dynamic Lifecycle & MT5 Headless vs GUI (September 2026) — Simple

- **Problem in plain words:** Heavy parts (API :8000, Frontend :8080, MT5 Bridge :8001 + MT5 on Xvfb) were always running since login (`enabled`), using ~1.5GB even when you were not working. Clicking the original MetaTrader 5 icon failed because headless already held the same `WINEPREFIX` on `Xvfb :99`.
- **Simple rule now:** Keep everything if you are working in the vault (VS Code/Antigravity/`opencode` with vault as folder, or browser tab on `localhost:8080` sending heartbeat every 15s). If none of those for 45 seconds, stop everything and free ~700MB. Reopen any one and it wakes in ~10 seconds.
- **How it works (simple):**
  - `trustledger-idle-watcher.service` (`enabled`, `poll 10s`, `grace 45s`) checks `is_editor_open()` (VS Code exact `pgrep -x code` + marker age 65s, or `opencode` with vault cwd) **OR** `is_browser_open()` (heartbeat file `/tmp/.trustledger-browser-open` from `frontend/app.js` → `POST /api/v1/browser_ping`).
  - `.vscode/tasks.json` on `folderOpen` touches `/tmp/.trustledger-editor-open` and starts watcher/services.
  - `api`, `bridge`, `frontend` are now `disabled` (not auto at login) — only watcher is `enabled`.
  - Headless MT5 runs isolated on `Xvfb :99` (`scripts/run_bridge_xvfb.sh`). Clicking **MetaTrader 5** now runs `scripts/launch_mt5_gui.sh` which pauses watcher, stops headless, frees `wineserver`, then `DISPLAY=:1` `terminal64.exe /portable` visible (`1100382297 - JustMarkets-Demo2`). Closing the window resumes watcher/headless.
- **Use:** Work = open vault in VS Code/`opencode` or `http://localhost:8080` → auto start. Stop = close all three → wait 60–90s → auto stop. MT5 GUI = click original icon (now via wrapper).
- **Files:** `scripts/run_bridge_xvfb.sh`, `scripts/launch_mt5_gui.sh`, `scripts/idle_watcher.sh` (+ `/home/prasath/.trustledger/` copies), `~/.config/systemd/user/trustledger-*.service`, `~/.local/share/applications/mt5.desktop`, `api/main.py` `browser_ping`, `frontend/app.js` heartbeat, `.vscode/tasks.json`.

## Online Streaming Bayesian Updating (Continual Learning) State (`layer3_regime/bayesian_streaming.py`)

- **Mathematical Core (`DirichletBayesianTracker`):** Leverages the conjugate property of the Dirichlet-Multinomial distribution to perform recursive online continual learning without PyTorch GPU compute, without backpropagation, and with ZERO catastrophic forgetting.
- **Recursive Filter:** $\boldsymbol{\alpha}_{\text{stream}}^{(t)} = \lambda \cdot \boldsymbol{\alpha}_{\text{stream}}^{(t-1)} + (1 - \lambda)\mathbf{1} + \gamma \Delta \mathbf{e}_t$ with exponential memory decay $\lambda = 0.98$ (34.3-bar memory half-life: $t_{1/2} = \frac{\ln(0.5)}{\ln(0.98)} \approx 34.3$ bars) and empirical evidence gain $\gamma = 0.5$.
- **Closed-Form Bayesian Fusion:** Merges deep neural network spatial representations ($\mathbf{e}_{\text{net}}(\mathbf{x}_t)$) with the streaming temporal prior ($\boldsymbol{\alpha}_{\text{stream}}$) via $\boldsymbol{\alpha}_{\text{effective}} = \mathbf{e}_{\text{net}} + \boldsymbol{\alpha}_{\text{stream}}$, outputting dynamically adapted epistemic uncertainty $u = K / S_{\text{effective}}$.
- **Analytical Drift Telemetry:** Monitors prior drift using analytical Dirichlet Kullback-Leibler divergence: $D_{\text{KL}}(\text{Dir}(\boldsymbol{\alpha}_{\text{stream}}) \parallel \text{Dir}(\mathbf{1}))$.
- **Multi-Timeframe & Strategy Tester Integration:** Integrated into `MultiTimeframeEDL`, `api/main.py` (`/api/v1/bayesian/state`, `/reset`, `/update`, and `/regime`), and `backtest/strategy_registry.py`. In a 2,418-bar Gold backtest (2024), 2,418 streaming updates executed in <2 seconds with $D_{\text{KL}} = 1.858$ nats drift without extra RAM overhead.
- **UI Telemetry:** Real-time `#bayesian-continual-badge` and `#bayesian-kl-label` embedded into `#chart-regime-overlay` on the main chart, displaying live $D_{\text{KL}}$ drift and continual learning status.

## Evidential Deep Learning (EDL) & Mechanism Pipeline State (`layer3_regime/`, `engine/`)

- **Academic Integrity & Defense (Rule Distillation vs. Predictive Leakage):** The Dirichlet network head trained in `edl_pytorch_trainer.py` achieves 99.988% validation accuracy because it is formulated as **Knowledge Distillation / Continuous Representation Compression** of deterministic discrete multi-indicator rules (ATR, Realized Volatility 75th percentile thresholding, and ADX trend bounds) into a smooth, differentiable Dirichlet prior distribution. It does NOT predict future price returns using leaked labels; rather, it distills complex combinatorial indicator regimes into continuous belief mass ($b_k$) and epistemic uncertainty ($u = K/S$). In any thesis or patent examination, this must strictly be defended as evidential rule distillation.
- **Weight Dimensions & Metadata:** Hidden layer dimensionality is standardized at 64 across `edl_weights.npz` matrices `(5, 64)`, `(64, 64)`, `(64, 3)` and synchronized in `models/edl_weights_meta.json`.
- **Mechanism Pipeline Parameter Contracts (`engine/mechanism_pipeline.py`):**
  - In live `MechanismChain`, `vol_expansion_detected=None` is passed by default (volatility expansion is evaluated downstream via conformal radius expansion rather than manual boolean flagging).
  - Default Guardian epistemic uncertainty tolerance is set to `max_epistemic_uncertainty=0.60` to prevent nominal Dirichlet uncertainty ($u \approx 0.52\text{--}0.56$) from masking higher-priority scenario attributions.
- **Topological Component Penalty (§ 103 Defense in `layer4_calibration/provenance.py`):** Replaced static magic numbers in `compute_path_distance` with a dynamic, graph-order-bounded component separation penalty (`graph_order_penalty = max(10.0, float(len(self._nodes)))`).


## eBPF In-Kernel Line-Rate Execution Refusal Gate State (`layer0_execution/ebpf/`)

- **In-Kernel Filter (`order_filter.bpf.c`):** XDP / TC packet dropper inspecting outbound order packets destined for broker/gateway ports (8001 / 9800).
- **Line-Rate Refusal Conditions:** Evaluates `risk_gate_map` policy in kernel space:
  - If latency > 100ms: drops packet with `XDP_DROP` / `TC_ACT_SHOT`.
  - If epistemic uncertainty  > 0.50$: drops packet at line rate.
  - If emergency killswitch is active: immediate hardware-level packet drop.
- **Python Controller (`layer0_execution/ebpf_gate.py`):** `EBPFExecutionGate` synchronizes Guardian and EDL risk state to the BPF map, providing sub-microsecond packet filtering with dual-mode runtime (native Linux `CAP_BPF` probe + fastpath emulator).
- **Integrated Socket Interceptor (`layer0_execution/socket_interceptor.py`):** `TCPSocketInterceptor` runs eBPF as first-line defense before user-space Guardian evaluation.
- **REST Telemetry (`api/main.py`):** `GET /api/v1/gate/ebpf` provides real-time dropped/approved packet counters, and `POST /api/v1/gate/ebpf/killswitch` provides instant emergency packet drops.

## TradingView-Style 15 Multi-Chart Type Canvas Engine (September 2026)

- **Canvas Rendering Engine (`frontend/orderflow_chart.js`):** Extended `OrderFlowChart` with 15 professional chart type rendering modes:
  1. **Bars**: OHLC American bars with left Open tick and right Close tick.
  2. **Candles**: Standard Japanese Candlesticks with 3D wicks.
  3. **Hollow Candles**: Transparent outlined body for bullish, solid filled body for bearish.
  4. **Volume Candles**: Dynamic candle width scaling proportional to relative volume.
  5. **Line**: Smooth close price curve (`#2962ff`).
  6. **Line with Markers**: Line chart with highlighted data node markers.
  7. **Step Line**: Horizontal/vertical step-ladder line chart.
  8. **Area**: Gradient fill under close price line down to bottom axis.
  9. **HLC Area**: Shaded High-Low volatility band with Close price line overlay.
  10. **Baseline**: Dual-color green/red split fill relative to dynamic center baseline price.
  11. **Columns**: Vertical close price histogram columns.
  12. **High-Low**: Vertical range bars connecting High and Low prices.
  13. **Heikin Ashi**: Trend-smoothed OHLC candlesticks (`haClose`, `haOpen`, `haHigh`, `haLow`).
  14. **Renko**: Noise-filtered fixed brick size chart (`0.00050` FX / `5.0` Gold).
  15. **Volume Footprint**: Order flow bid-ask volume distribution grid.
- **TradingView Header Dropdown Menu (`frontend/index.html` & `frontend/style.css`):** Replaced basic button group with a TradingView-styled interactive dropdown selector menu (`#hdr-type-btn`, `#charttype-panel`).
- **State & UI Wiring (`frontend/app.js`):** Implemented `toggleChartTypePanel()`, `selectChartType(type)`, and `switchChartType(type)` to update active chart mode, update header icon/label, and trigger sub-16ms 60 FPS canvas redraws.
- **TradingView Browser-Style Workspace Tabs & Flush Layout (`frontend/workspace_engine.js`, `index.html`, `style.css`):** Formatted workspace tabs to match TradingView Desktop browser tabs displaying asset symbol, live price, and net change % (`EURUSD 1.15978 -0.12%`) with active `#2962ff` top accent bar. Removed artificial cyan box borders on chart panes to render canvas edge-to-edge flush with toolbar borders.
- **Bi-Directional Dynamic Asset Tab Synchronization (`frontend/workspace_engine.js`, `orderflow_chart.js`, `app.js`):** Resolved tab desynchronization where selecting instruments (e.g. `XAUUSD`, `GBPUSD`) via search dropdown or watchlist failed to update the active tab. Linked `setInstrument()` to `WorkspaceManager.updateActiveWorkspaceSymbol()` and `WorkspaceUIBridge.renderTabs()`, synchronized tab click handlers to update top header inputs/chart instrument, and added `updateActiveTabMetrics()` for live price and net change updates without tearing down canvas chart contexts.
- **Canvas Edge Alignment, Continuous Time Grid & Research Scoping (`frontend/orderflow_chart.js`, `index.html`, `app.js`):** Eliminated the right-side gap on the price scale by right-aligning labels and embedding active price pills flush inside the 65px axis; enabled forward-extrapolating time scale and grid lines via `slotToX`/`slotToTime`; decoupled indicator and chart type click listeners; and scoped model telemetry overlays (`EXPANSION`, `UNCERTAINTY`, `BAYESIAN CONTINUAL`) to appear exclusively when Research Mode is toggled ON.
- **Live Candle Countdown Timer & Full Timeframe Architecture (`frontend/orderflow_chart.js`, `index.html`, `style.css`, `app.js`, `bridge/mt5_bridge.py`):** Added TradingView-style real-time countdown timer directly tied to active price candle on Y-axis. Features 28px two-tier active badge: Line 1 (current price with pip digit) and Line 2 (countdown timer formatted as `MM:SS` for $<1\text{h}$, `HH:MM:SS` for $<24\text{h}$, and `Xd HH:MM` for $\ge 24\text{h}$, resetting seamlessly upon candle close). Replaced static timeframe buttons with TradingView-style hierarchical dropdown menu (`#timeframe-panel`) supporting Ticks (`1t`–`1000t`), Seconds (`1s`–`45s`), Minutes (`1m`–`45m`), Hours (`1h`–`4h`), Days (`1d`–`12mo`), and Ranges (`1r`–`1000r`) with custom interval input and client/server-side resampling pipelines.

## Stress Testing & Robustness Verification State (`research_suite/stress_test_monte_carlo_sensor.py`)

- **Monte Carlo Bootstrap Simulation (1,000 Iterations across 15-Year Trade Logs):**
  - **Empirical Purpose:** Validates that the strategy's low drawdown and superior profit factor are not artifacts of a lucky trade arrival sequence (eliminates path-dependency).
  - **Verified Metrics:**
    - Median Drawdown: Baseline \$1,120.31 (6.00%) vs. P-CRC **\$729.60 (4.39%)** → **34.9% Reduction**.
    - 95th Percentile Worst-Case Drawdown: Baseline \$1,661.75 (10.42%) vs. P-CRC **\$1,106.69 (7.36%)** → **33.4% Reduction**.
    - 99th Percentile Extreme Tail Drawdown: Baseline \$1,994.30 (13.24%) vs. P-CRC **\$1,322.32 (9.62%)** → **33.7% Reduction**.
    - Risk of 10% Account Drawdown Breach: Baseline **6.8%** vs. P-CRC **0.7%** (10× safer).
    - Risk of Ruin (> 20% Drawdown): **0.0%** across all 1,000 bootstrap simulations.
- **Multi-Layer Sensor Failure & Data Corruption Fault Injection (5,000 Bars):**
  - **Empirical Purpose:** Tests whether the multi-layer safety stack (physical bounds, statistical Z-score distance, Dirichlet uncertainty $u$, and Guardian veto) safely aborts order dispatch under broker feed glitches, corrupted ticks, and complete stream dropouts.
  - **Results Across 7 Evaluated Fault Modes (100.0% Interception Rate):**
    1. ATR Flatline (ATR = 0.0): 100% intercepted via `PHYSICAL_FAULT_ATR_ZERO`.
    2. ATR 10× Blowout Spike: 100% intercepted via `OOD_Z_SCORE_ANOMALY` ($16.03\sigma$).
    3. Realized Volatility Blackout: 100% intercepted via `PHYSICAL_FAULT_VOL_ZERO`.
    4. Real Vol 100× Burst: 100% intercepted via `OOD_Z_SCORE_ANOMALY` ($151.0\sigma$).
    5. ADX Trend Sensor Flatline: 100% intercepted via `PHYSICAL_FAULT_ADX_BOUNDS`.
    6. Log Return 20-Sigma Flash Outlier: 100% intercepted via `PHYSICAL_FAULT_PRICE_SPIKE`.
    7. Complete API Sensor Blackout (all zeros): 100% intercepted via `TOTAL_STREAM_DROPOUT`.

## Faculty Presentation Slide Deck State (`docs/FACULTY_VISUAL_REPORT.html`)
- **Interactive 10-Slide Academic Defense Report:** Built using pure semantic HTML, responsive SVG, Tailwind CSS classes, and CSS custom theme variables (`--background`, `--foreground`, `--card`, `--border`, `--muted`, `--accent`, `--primary`).
- **Full-Screen Responsive Visualization:**
  - Standardized all 5 interactive SVG charts to `viewBox="0 0 760 ..."` with minimum display heights between 210px and 250px to eliminate letterboxing and ensure clear legibility on wide screens and projectors.
  - **Slide 1:** Enhanced contrast with explicit pill status indicators for overconfident Softmax blowup vs. autonomous evidential veto.
  - **Slide 2:** 200px CSS bar chart comparing Logistic Regression, Random Forest, and EDL-K2, with takeaway on the Class Imbalance Problem.
  - **Slide 3:** Walk-forward expanding window line chart (Fold 1–4 + Holdout) with annotated March 2020 COVID shock dip (58.49%) and pure unseen holdout recovery (63.95%).
  - **Slide 4:** 15-Year Cumulative Equity Curve ($10k start) and Underwater Drawdown Depth chart with commentary on nominal overtrading ($50k) vs. institutional downside risk mitigation ($34k with 44.3% lower max DD).
  - **Slide 7:** 1,000-iteration Monte Carlo probability fan chart with corrected currency Y-axis labels (`$10,000` to `$35,000`) and sequence-independence takeaways.
  - **Slide 8:** Sensor anomaly Z-score chart with 8 evenly distributed bars across a 760px canvas and explanations of dual physical/statistical bounds checks.

## Active Design System — Institutional Obsidian & WCAG AAA Palette (September 2026)
- **Philosophy:** Strict elimination of "vibe-coded" aesthetics (no neon glows, no radioactive cyan `#00f2fe`/`#4ecdc4`, no sci-fi HUD radar halos, no glassmorphism blur, no pulsing animations). Grounded in [RandomA11y](https://randoma11y.com/) mathematical contrast algorithms and institutional financial terminal design standards (modeled after TradingView / Bloomberg / Linear).
- **Core Palette Tokens (`frontend/style.css`):**
  - Base Surfaces: `--tv-bg-base: #0e1117`, `--tv-bg-surface: #161922`, `--tv-bg-elevated: #1f232d`, `--tv-bg-hover: #262a36`
  - Crisp Borders: `--tv-border: #282c37`, `--tv-border-subtle: #323846`
  - High-Contrast Typography: `--tv-text-primary: #f0f2f5` (16.85:1 contrast, WCAG AAA), `--tv-text-secondary: #9ca3af` (6.91:1 contrast, WCAG AA), `--tv-text-muted: #64748b`
  - Functional Semantic Accents: `--tv-teal: #10b981` (Pine/Emerald bullish/pass, 7.45:1 contrast), `--tv-red: #f43f5e` (Crimson Rose bearish/veto, 5.15:1 contrast), `--tv-blue: #3b82f6` (Cobalt primary accent, 5.14:1 contrast), `--tv-amber: #f59e0b` (Amber caution/warning).
- **Component Implementations:**
  - **Canvas Chart Engine (`orderflow_chart.js`):** Matte obsidian `#0e1117` background fill, `#161922` axes surfaces with `#282c37` 1px border lines, `#10b981`/`#f43f5e` price pill, cobalt `#3b82f6` EDL expansion histogram, and 3-tier uncertainty curve (`<0.35` pine, `0.35-0.50` amber, `>0.50` crimson rose). SMA: `#3b82f6`, EMA: `#f59e0b`, VWAP: `#10b981`, Volume: `#64748b`.
  - **Client State Sanitizer (`app.js`):** `restoreIndicatorsState()` auto-sanitizes legacy vibe-coded indicator colors (`#a855f7`, `#00f2fe`, `#2962ff`, etc.) retrieved from client `localStorage` to institutional tokens, immediately re-saving clean state.
  - **Toolbars & Navigation Controls (`style.css`):** Active buttons (`.toolbar-btn.active`, `.nav-strip-btn.active`, `.tv-tf-btn.active`, `.drawer-tab-btn.active`) styled with subtle elevated slate fill (`--tv-bg-elevated: #1f232d`), crisp border (`--tv-border-subtle: #323846`), and cobalt text (`--tv-blue: #3b82f6`), eliminating fluorescent violet tint boxes.
  - **Vector SVG Icon Architecture (`index.html` & `app.js`):** Completely eradicated all unicode emojis (`🔍`, `🕯️`, `📊`, `📈`, `🪜`, `🌊`, `⛰️`, `⚖️`, `🧬`, `🧱`, `⚡`, `▶`, `🎨`, `🗑️`, `📋`, `🛡️`, `➕`, `➖`, `🧪`, `🎬`, `🌡️`, `⚙️`, `📚`). Replaced with crisp, zero-dependency inline SVG vector icons (Lucide / TradingView standard) with `stroke: currentColor`, `stroke-width: 1.6`, and responsive scaling classes (`.tv-icon`, `.tv-icon-sm`, `.tv-icon-lg`, `.tv-icon-xl`).
  - **Faculty Report De-Vibe (`docs/VISUAL_REPORT.html`):** Eradicated all 30 unicode emojis (`🚗`, `🛡️`, `❌`, `✅`, `💡`, `📌`, `📊`, `🏛️`, `💥`, `⚡`, `📈`, `🌪️`, `🔄`, `🧠`, `📐`, `🧪`) from the 10-slide presentation report; replaced with technical Lucide SVGs; aligned dark theme tokens to Institutional Obsidian (`#0e1117`, `#161922`, `#282c37`, `#3b82f6`).
  - **Cache Invalidation (`index.html`):** Asset query strings bumped to `?v=20260914_svg_v1` with server-side `Cache-Control: no-store, no-cache` enforced by `serve_nocache.py`.

