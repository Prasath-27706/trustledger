# Forex Tester Deep Research

Research date: 2026-08-06
Purpose: understand Forex Tester's features, architecture, pipeline, and flow end-to-end BEFORE deciding how to emulate it in our platform. This is a research/design doc, not an implementation plan.

---

## 1. What Forex Tester is

Forex Tester is a **manual, visual, tick-by-tick replay backtester** (plus an automated strategy runner on desktop). Its centerpiece is not statistics — it is *replaying historical price as if you were watching a live chart* and letting the trader click orders in real time.

Two product lines (they matter for feature mapping):

| | Forex Tester Desktop (FT5) | Forex Tester Online (FTO) |
|---|---|---|
| Engine | Windows native, C++/Delphi | Web-based |
| Data | Minute + tick (tick = paid "Super Data" / VIP) | Tick bundled in all paid plans |
| Automation | EA testing in C++/Delphi DLLs, AI Strategy Optimizer, Easy Forex Builder (no-code) | Trading robots + custom indicators (Pro), Exit Optimizer, prop-firm challenges, blind-testing mode |
| Not present | Walk-forward analysis, Monte Carlo (neither product documents them) | same |

Independent review (TheFXGeek, 2026): "manual visual replay with speed control, multi-timeframe and multi-currency charts, and an economic calendar overlay." Score 6.8/10, largely due to **undisclosed paid-tick-data provenance** and **undocumented fill/slippage model**.

---

## 2. Data model & pipeline

### 2.1 Two data tiers
- **Minute data (1-min bars)**: base layer for all timeframes. Free tier = Forexite M1, ~16–18 symbols, documented "bad bars" complaints. Paid = multi-broker, 5-digit precision (JPY pairs 3-digit).
- **Tick data**: real historical ticks. Required for scalping/short-term. Only in VIP/paid tiers ("tick history is only available for VIP service subscribers").
- Coverage: 800+ symbols (desktop Super Data), 272–283 (FTO). 20+ years claimed.

### 2.2 Tick generation when only minute data is available
Two explicit methods (from the Data Center download dialog):
1. **Generate ticks by OHLC points** — each bar emits 1–4 ticks (Open/High/Low/Close); fewer than 4 if Open=High or Low=Close. Fastest, recommended default, good quality.
2. **Generate ticks randomly by volume** — number of ticks inside a 1-min bar = the bar's volume; ticks distributed *randomly* inside the bar. More realistic intra-bar path, but random ⇒ non-deterministic unless seeded.

### 2.3 Data flow / download pipeline
- Data Center → select symbols, broker, date range → "Update from server".
- Downloaded **once, stored locally** on disk; subsequent runs reuse it; merges append-only for new history.
- Import supports text/CSV (Metastock format) and MT4 `.hst`; bars must be M1 or higher (lower timeframes degrade quality).
- Tick data is **not importable/exportable** (property of the vendor feed).
- Multi-symbol project: minute + tick history per symbol; tick sequences per symbol synchronized in real time (like live quotes) — bars on different symbols open independently.

### 2.4 Key insight vs. our engine
Our engine consumes OHLCV bars (any timeframe) from MT5. Forex Tester's unit of simulation is **M1 bars + intra-minute tick sequence**; higher timeframes are aggregated above that. Every tick exposes bid/ask; bars are built from ticks.

---

## 3. Playback loop & UI flow (the heart of the product)

### 3.1 Controls
- **Speed of Testing** slider: far-left = each candle unfolds in real time; right = faster candle formation.
- **Resume / Pause**.
- **Bar Forward / Bar Back** — backspace erases the last formed candle (and **erases a trade taken on that candle** if you go back past it).
- **Tick step** (F11) — when paused, advance by one "tick package" (configurable tick package size).
- **Jump to** a specific date/time (calendar; day-of-month picker).
- Space bar = step, Backspace = back (FTO / desktop).

### 3.2 What the user sees while playing
- Candles form in real time (open → build → close).
- Bid/Ask levels shown (sell fills at bid, buy fills at ask).
- Orders placed during playback, with SL/TP attached; can be modified (F4), closed (F5), partial close (Ctrl+F5), close-all (Ctrl+C).
- Order lines draggable on chart; SL/TP levels recalc on drag.
- **No look-ahead**: only price *revealed so far* is visible.

### 3.3 Market Info / side panels
- Data window: current bar date/time, OHLC, tick volume, bar index (0-based, right-to-left), indicator values.
- Tick chart: intra-bar price path within the current bar.
- Statistics panel (live-updating during test and after).
- Open Positions / Pending Orders / Account History tabs (terminal bottom).
- Journal tab: technical log (indicator loads, order placement/modification/closing, test start/end).

### 3.4 Jump-forward semantics
Trader can "fast forward" to the next stop/limit execution, or to any date. If you jump forward, the fill engine still evaluates *every intermediate tick/bar* — you skip the *display*, not the *simulation*. (Critical: our `jump_to` must keep evaluation correct, not skip order checks.)

---

## 4. Order types & execution / fill model

### 4.1 Order types
- **Market order** (F2): fill immediately at current bid/ask.
- **Pending orders** (F3): buy limit, sell limit, buy stop, sell stop — executes when market price hits the level.
- **SL / TP** set at order entry (pips or exact price); modifiable later.
- **Trailing stop** (Common tab): activation = "immediately" or "when profit ≥ X"; step-of-change (points) and trailing distance (points).
- **Risk-based lot sizing**: lot = f(risk%, SL distance, account). Requires SL.
- **Min distance to price** (broker stop-level): pending orders and SL/TP must be ≥ min-distance + spread from current price.
- **Lot/margin**: lot size, leverage, margin per lot, hedged margin, margin currency; user-configurable per symbol.

### 4.2 Fill semantics (the critical part)
- Market orders and stop-triggered orders: **triggered by price touching the level, executed at the then-current market price** (slippage possible on stop orders).
- Limit orders (pending limit + TP): **executed at the limit price or better**, no negative slippage.
- With **tick data**: SL/TP/pending fills happen **intrabar at the tick level** — the instant a tick crosses the level, the order fires. This is Forex Tester's core fidelity claim (vs. "bar close" or "next bar open" fill).
- With **minute-only data + OHLC tick generation**: SL/TP still trigger inside the bar from the generated OHLC tick sequence (1–4 control points).
- Structural realism caveats (per independent review): floating spread only with paid tick tier; slippage/latency/news-spread-widening are "simplified"; the auto-slippage fill model is undocumented.

### 4.3 Costs / account model
- **Spread** (points): fixed, per-symbol; **floating spread** only with tick data. Slippage optional.
- **Commission per lot (USD)**: configurable apply-on-open / on-close / both; partial close commissions the closed portion.
- **Swap long / swap short (points)**: applied for overnight positions.
- **Margin**: margin per 1 lot, hedged margin, leverage, margin currency — drives margin call / used-margin in the profit chart.
- **Deposit money** during replay allowed (account top-up).
- **Duplicate position** (copy with same SL/TP/lot); **group orders** (open several at once).

### 4.4 Mapping gap to our engine (current)
| Forex Tester | Our engine today |
|---|---|
| Tick-level intrabar fill | `simulate_fill()` at **bar N+1 open** (next-bar-open rule) |
| Bid/Ask + fixed/floating spread | No bid/ask; optional slippage model only |
| Commission per lot, swap long/short, margin/leverage | Not modeled |
| Pending buy/sell limit/stop | Order model has SL/TP; pending orders partial (ReplayEngine `place_order`) |
| Trailing stop | Not modeled |
| Min distance to price | Not modeled |
| Partial close | `close_part` exists in some code paths? (verify) |

---

## 5. Statistics, analytics & reporting

### 5.1 Statistics (live + post-test, exportable to Excel/.txt)
- Net profit, **profit per month**, **profit/month table**.
- Total trades, winning/losing count, win rate / loss rate, consecutive wins/losses.
- Average profitable trade, average losing trade (⇒ **average R:R / reward:risk**).
- Maximum profit trade, maximum loss trade.
- **Maximum drawdown**, **profit factor**, **return %**, **restoration factor**, **reliability factor**.
- Trades/day, trades/month, max lots used.
- P/L reported in **both points and money**.

### 5.2 Profit chart (the signature visual)
One chart, **equity as candlesticks** (OHLC of equity over time) + three overlaid lines:
1. **Drawdown** (red)
2. **Margin** (gray)
3. **Balance** (green)

- Balance only changes when a trade closes; Equity reflects open positions continuously.
- **Export to Excel/.txt** gives per-row: `DateTime, Equity (Open, High, Low, Close), Balance, Margin, Drawdown`.
- Account History filters: date, symbol, type (buy/sell), profit.
- P/L displayed in points and money.

### 5.3 Notes
- Stats computed **both live during replay and after** — matches our requirement that stats are streaming.
- No PBO / walk-forward / Monte Carlo in Forex Tester itself. Our PBO/regime/uncertainty is *ahead* of Forex Tester here.
- "Analytics" (FTO) = simulation over entries to suggest better exit params (a.k.a. **Exit Optimizer**).

---

## 6. Automation: EA / strategy runner

### 6.1 API shape (desktop)
Strategies are **DLLs** (C++ or Delphi) implementing an interface with callbacks:
- `InitStrategy()` — setup
- `DoneStrategy()` — teardown
- `ResetStrategy()` — reset to initial state
- `GetSingleTick()` — called per tick
- `GetSingleBarClose()` — called per bar close
- Strategy can read indicators via `CreateIndicator` + `GetIndicatorValue`; API has price functions (`Bid()`, `SetCurrencyAndTimeframe`, etc.).

### 6.2 Deployment & control
- Strategy = `.dll` dropped into `\Strategies\`; listed in Strategies List; **Properties** per strategy (symbol + timeframe must match the chart); enable/disable execution; journal logs DLL load errors.
- Quick Test button on Strategies tab for automated backtest runs.
- Multi-strategy execution on/off toggles.
- **Easy Forex Builder** (no-code visual builder) → free tier limited downloads.
- **AI Strategy Optimizer**: parameter optimization; accuracy figures are marketing ("99%"/"95%" = parameter-search coverage, not fidelity).

### 6.3 Mapping to our engine
Our `AlgoBacktestRunner` + `Strategy` ABC already mirrors this conceptually:
- `on_bar` / strategy hooks ≈ `GetSingleBarClose` / `GetSingleTick`.
- `execute_strategy_code` (Custom Python strategy) ≈ user-defined EA body.
- We should consider adding a **per-tick hook** when we add tick replay, so strategies and manual orders share one engine loop.

---

## 7. Determinism & reproducibility

- Data stored locally once downloaded ⇒ same data every run.
- OHLC tick generation is deterministic (fixed 1–4 point sequence).
- Random-volume tick generation is stochastic (needs a seed to be reproducible).
- "Bar Back" allows destructive undo of candles and trades — replay is **stateful and editable**, not a one-shot monte carlo.
- Our engine already has `version` + snapshot-based state and `jump_to`; those are the right hooks for reproducible seek.

---

## 8. Feature → Our Architecture Mapping (proposal for discussion)

| Forex Tester feature | Our equivalent / target location |
|---|---|
| M1+ tick sequence (bid/ask) | New `TickBar`/intra-bar model in `state/replay_state.py`; `engine/tick_generator.py` (OHLC-points + seeded random-volume modes) |
| Tick-level fill engine (SL/TP/pending intrabar) | Extend `engine/fill_simulation.py`: evaluate tick sequence per bar; keep bar-N+1-open as the *fast/approximate* mode; add *every-tick* mode |
| Spread / commission / swap / margin | New account-costs model in `state` + applied in fill/close and daily rollover; config per symbol |
| Bid/Ask prices | `ReplayState` holds bid+ask derived from OHLC + spread |
| Playback loop (speed slider, resume/pause, tick-step, bar-step, bar-back, jump-to) | Frontend `replay_engine.js` + `api/replay_session.py`: add playback cursor over ticks; jump_to already exists |
| Profit chart (equity O/H/L/C + drawdown + margin + balance) | New report chart data from `AlgoBacktestRunner`/`ReplayEngine` metrics; frontend `orderflow_chart.js` render |
| Statistics parity (profit/month, R:R, restoration, reliability, consecutive streaks) | Extend `BacktestReport` + streaming stats in `ReplayEngine` |
| EA/strategy API (tick/bar-close callbacks) | Add `on_tick` hook to `Strategy` ABC + `AlgoBacktestRunner`; Custom Python strategy already works |
| Sessions / rollover / news calendar | Data layer: session-aware rollover for swap; calendar overlay optional later |
| Trade journaling / visual replay of own trades | Optional later phase (frontend) |
| Min distance to price / stop-level | `SlippageModel` / order validation in `fill_simulation.py` |

---

## 9. The five biggest gaps (what "like Forex Tester" really requires)

1. **Tick-level simulation + intrabar fills.** This is Forex Tester's identity. Without it, TP/SL fills at next-bar open give systematically wrong entries/exits (optimistic or pessimistic depending on direction). We need an *every-tick* execution mode over a generated tick sequence, keeping next-bar-open as the fast path.
2. **Bid/Ask + spread/commission/swap/margin model.** Execution realism: sell fills at bid, buy at ask; floating spread on tick tier; commission/swap/leverage configurable per symbol.
3. **Playback UX loop**: speed slider, resume/pause, tick-step/bar-step/back, jump-to that *skips display but not simulation*, live candle formation.
4. **Profit chart parity**: equity candlesticks + drawdown/margin/balance lines, export with DateTime/Equity(OHLC)/Balance/Margin/Drawdown.
5. **Statistics parity**: profit/month, R:R, restoration factor, reliability factor, consecutive streaks, points+money — live during replay and final.

## 10. Decisions (confirmed 2026-08-06)

1. **Granularity**: **M1 OHLC intrabar fills first** — generate 1–4 OHLC control ticks per M1 bar, evaluate SL/TP/pending intrabar. Deterministic, reuses MT5 M1 data. Random-volume every-tick deferred.
2. **Costs scope (all four)**: Bid/Ask + fixed per-symbol spread; commission per lot (open/close/both, partial-close aware); swap long/short in points (rollover); margin/leverage + gray margin line on the profit chart.
3. **Default fill mode**: **Intrabar becomes the default**; next-bar-open kept as an explicit "fast/approximate" opt-in mode.
4. **First deliverable after fill/costs**: **Replay UX (speed slider, pause/resume, tick-step, bar-step/back, jump-to) + profit chart (equity OHLC + drawdown/margin/balance lines + export)**.

## 11. Proposed build phases (to confirm before implementing)

### Phase A — Tick/intrabar fill engine (core, no UI change yet)
- New `engine/tick_generator.py`: for an M1 bar produce ordered OHLC control ticks `[O, (H), (L), C]` (dedupe when O==H or L==C), deterministic.
- New `state/replay_state.py` extensions: optional `ticks` on the current bar; bid/ask derived from OHLC + symbol spread.
- Extend `engine/fill_simulation.py`: `simulate_fill()` gains an **every-tick mode** — walk control ticks within the current (already-revealed) bar, fire SL/TP/pending at the first tick crossing the level. Keep next-bar-open as `fill_mode="next_open"` fallback.
- ReplayEngine + AlgoBacktestRunner gain `fill_mode` config; default `"intrabar"`.
- Tests: intrabar SL-hit-before-TP ordering, limit fills at level-or-better, spread application on buy/sell, dedupe cases. Keep `pytest` suite green.

### Phase B — Account costs model
- New `state/account_config.py` (or extend symbol spec): per-symbol `spread_points`, `commission_per_lot_usd`, `apply_on` (open/close/both), `swap_long_points`, `swap_short_points`, `lot_size`, `leverage`, `margin_per_lot`, `margin_currency`.
- Apply in engine: buy@ask/sell@bid; commission charged per fill/partial close; swap charged at rollover boundary (daily bar step); margin used = f(open lots, leverage); margin-call / free-margin in stats.
- Streaming stats + `BacktestReport` gain: gross/net P/L (points + money), avg R:R, restoration factor, reliability factor, consecutive win/loss streaks, max lots used, margin/used-margin series.
- Tests: commission on partial close, swap overnight, spread on both legs, margin adequacy.

### Phase C — Profit chart + report parity
- Report data: equity OHLC (per bar), balance line, drawdown line, margin line, export payload `DateTime, Equity(O/H/L/C), Balance, Margin, Drawdown`.
- Frontend `orderflow_chart.js`: render equity-candles + 3 lines; add export button.
- Stats parity surfacing in replay UI (points + money).

### Phase D — Replay playback UX
- `api/replay_session.py` + `frontend/replay_engine.js`: speed slider, resume/pause, tick-step, bar-step, bar-back (destructive undo of last candle + its trades), jump-to (evaluates intermediate ticks, skips display only).
- Cache-bump frontend; browser-verify; keep suite green.

### Deferred / later
- Every-tick random-by-volume (seeded) tick generation.
- Floating spread, slippage/latency/news-spread widening.
- `on_tick` hook in `Strategy` ABC so algo == manual tick engine.
- News calendar overlay, trade journaling / visual replay of own trades.
