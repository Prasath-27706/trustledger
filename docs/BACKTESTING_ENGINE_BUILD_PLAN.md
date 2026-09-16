# Backtesting Engine — Build Plan for Coding Agent

**Read this entire document before writing any code.** Every step below exists
to fix a specific, observed bug or prevent a specific, predictable failure
mode. Do not reorder steps, do not skip the "why" sections, and do not
invent alternative architectures for convenience — the shared-core design in
Steps 2–4 is not optional; building manual replay and algo backtesting as
two separate engines is the single most common way this kind of system goes
wrong, and it must not happen here.

---

## 0. Diagnosed bugs in the current build (fix as part of Step 1, not separately)

From the current UI screenshot, three concrete defects exist. Do not treat
these as cosmetic — they are symptoms of missing single-source-of-truth
state, and Step 1 exists specifically to make them structurally impossible.

| # | Symptom | Root cause | Fixed by |
|---|---|---|---|
| 1 | Regime badge (top-right) shows "TRENDING"; a separate label (bottom) shows "RANGING" | Two components independently computing or caching regime instead of reading one shared value | Step 1 — single `ReplayState.regime` field, read-only outside the classifier |
| 2 | Replay date field shows `01/01/2019, 08:45`; chart label shows `Re: Aug 6, 03:26` | Cursor state and rendered chart state are two separate variables that drifted apart | Step 1 — single `ReplayState.current_bar_index` / `current_bar` |
| 3 | `u=0.000 M_t=0.000` static regardless of price movement | Unwired placeholder values, never connected to the calibration engine's actual output | Step 1 — single `ReplayState.uncertainty` field, written only by the calibration engine |

---

## 1. Non-negotiable architecture rules

1. **One state object, one owner.** `ReplayState` (Step 2) is the only place price, cursor, regime, and uncertainty live. No component may compute, cache, or store its own copy of any of these values.
2. **One fill function.** `simulate_fill()` (Step 3) is used by both manual replay and algo backtesting. It is written and tested once.
3. **One stepping function.** `ReplayEngine.step_forward()` (Step 4) is used by both manual replay (triggered by a user click) and algo backtesting (triggered by a loop with no human involved). The algo backtest runner does not get its own copy of this logic.
4. **No look-ahead.** An order placed while the cursor is on bar `N` fills using bar `N+1`'s data, never bar `N`'s own close. This rule is enforced in exactly one place (`simulate_fill`), not re-implemented anywhere else.
5. **No placeholder values shipped as if real.** If a field cannot yet be computed from real logic, the UI must show an explicit "—" or "not yet computed" state, never a static `0.000` that looks like real output.

---

## 2. Module: `ReplayState` (single source of truth)

**Location:** `state/replay_state.py` (backend) mirrored by a frontend store (`useReplayStore.ts` if React/Zustand, or equivalent for whatever framework the dashboard uses).

```python
@dataclass
class ReplayState:
    instrument: str
    current_bar_index: int
    current_bar: OHLCVBar
    regime: Regime                 # written ONLY by regime_classifier.update()
    uncertainty: float             # written ONLY by calibration_engine.update()
    is_playing: bool
    playback_speed_ms: int
    mode: Literal["manual_replay", "algo_backtest", "live"]
    version: int = 0               # bump on every mutation; UI subscribers key off this
```

**Rules for this module specifically:**
- Every mutation goes through a single `update(**fields)` method that bumps `version` and broadcasts to subscribers. No direct field assignment from outside this module.
- The frontend must subscribe to this one object for regime badge, uncertainty gauge, chart cursor, and date field. Delete any existing separate state variables these four UI elements currently read from — this directly fixes Bugs #1–#3 above.

**Test to write before moving to Step 3:**
- Instantiate `ReplayState`, call `update(regime=Regime.TRENDING)`, assert every subscriber callback fires exactly once with the new value, and that a second, independent read of "regime" from anywhere else in the codebase is structurally impossible (i.e., no other module has its own regime field at all — this should be a code-search check, not just a unit test).

---

## 3. Module: `simulate_fill()` (shared by both engines)

**Location:** `engine/fill_simulation.py`

```python
def simulate_fill(order: Order, next_bar: OHLCVBar, slippage_model=None) -> Fill:
    """
    Fills `order` using `next_bar`'s OPEN price — never the bar the order
    was placed on. This is the single enforcement point for no-look-ahead
    across the entire system (manual replay AND algo backtest both call
    this and only this).
    """
    fill_price = next_bar.open
    if slippage_model:
        fill_price = slippage_model.apply(fill_price, order.side, order.size)
    return Fill(
        order_id=order.id,
        price=fill_price,
        size=order.size,
        timestamp=next_bar.timestamp,
    )
```

**Rules:**
- This function must not import anything from `ReplayEngine` or `AlgoBacktestRunner` — it is a pure function of `(order, next_bar)` so it can be unit-tested in complete isolation and so neither engine can accidentally bypass it.
- Do not write a second version of this logic inside the algo backtest runner "for performance" or "for convenience." If performance is a real concern later, optimize this one function — do not fork it.

**Tests to write before moving to Step 4:**
- Order placed on bar `N` fills at bar `N+1`.open, not bar `N`.close (the core no-look-ahead assertion).
- Order placed on the last available bar (no `N+1` exists) is correctly rejected/queued, not silently filled on stale data.
- Slippage model, when provided, is applied; when omitted, fill price equals raw next-bar open exactly.

---

## 4. Module: `ReplayEngine` (manual replay — TradingView-style)

**Location:** `engine/replay_engine.py`

```python
class ReplayEngine:
    def __init__(self, data: list[OHLCVBar], state: ReplayState,
                 regime_classifier: RegimeClassifier,
                 calibration_engine: CalibrationEngine):
        self.data = data
        self.state = state
        self.regime_classifier = regime_classifier
        self.calibration_engine = calibration_engine

    def step_forward(self) -> None:
        idx = self.state.current_bar_index + 1
        if idx >= len(self.data):
            self.state.update(is_playing=False)
            return
        bar = self.data[idx]

        # Incremental update — do NOT recompute from bar 0 every step.
        regime = self.regime_classifier.update_incremental(bar)
        uncertainty = self.calibration_engine.update_incremental(bar, regime)

        self.state.update(
            current_bar_index=idx,
            current_bar=bar,
            regime=regime,
            uncertainty=uncertainty,
        )

    def jump_to(self, target_datetime: datetime) -> None:
        idx = binary_search_by_timestamp(self.data, target_datetime)
        # One-time catch-up rebuild, THEN resume incremental — do not
        # leave the classifier/calibration engine in an inconsistent
        # state after a jump.
        self.regime_classifier.rebuild_up_to(self.data[:idx + 1])
        self.calibration_engine.rebuild_up_to(self.data[:idx + 1])
        self.state.update(
            current_bar_index=idx,
            current_bar=self.data[idx],
            regime=self.regime_classifier.current_regime(),
            uncertainty=self.calibration_engine.current_uncertainty(),
        )

    def peek_next_bar(self) -> OHLCVBar | None:
        idx = self.state.current_bar_index + 1
        return self.data[idx] if idx < len(self.data) else None

    def place_order(self, order: Order) -> Fill | None:
        next_bar = self.peek_next_bar()
        if next_bar is None:
            return None   # no future bar to fill against yet
        return simulate_fill(order, next_bar)
```

**Rules:**
- `step_forward()` must use incremental classifier/calibration updates, not full recomputation from the start of the dataset — this is both a performance requirement and a correctness one (the "Re: Aug 6" vs "01/01/2019" drift bug happened partly because different code paths were recomputing state inconsistently).
- `jump_to()` is the only place a full rebuild happens, and it must fully complete before `state.update()` is called — never leave `ReplayState` broadcasting a half-updated view.
- Wire the existing "Replay" controls (step/play/pause), the date-jump field, and the Orders panel's BUY/SELL buttons directly to this class's methods. Remove any existing code in those UI handlers that computes fill price, regime, or bar index independently.

**Tests to write before moving to Step 5:**
- 100 consecutive `step_forward()` calls produce a monotonically increasing `current_bar_index` with no skips or repeats.
- `jump_to()` followed by 10 `step_forward()` calls produces the same regime/uncertainty values as if the engine had stepped there one bar at a time from the start (this test specifically catches the "jump leaves stale state" failure mode).
- `place_order()` called while paused on bar `N` produces a fill timestamped at bar `N+1`, never bar `N`.

---

## 5. Module: `AlgoBacktestRunner` (algorithmic backtesting — QuantConnect/LEAN-style)

**Location:** `engine/algo_backtest_runner.py`

```python
class Strategy(ABC):
    @abstractmethod
    def on_data(self, bar: OHLCVBar, portfolio: Portfolio) -> list[Order]:
        """User-defined strategy logic — same shape as QuantConnect's OnData."""
        raise NotImplementedError


class AlgoBacktestRunner:
    def __init__(self, data: list[OHLCVBar], strategy: Strategy):
        self.data = data
        self.strategy = strategy

    def run(self, start: datetime, end: datetime) -> BacktestReport:
        state = ReplayState(instrument=..., current_bar_index=-1,
                             current_bar=None, regime=None, uncertainty=0.0,
                             is_playing=False, playback_speed_ms=0,
                             mode="algo_backtest")
        engine = ReplayEngine(
            data=self.data, state=state,
            regime_classifier=RegimeClassifier(),
            calibration_engine=CalibrationEngine(),
        )
        engine.jump_to(start)
        portfolio = Portfolio()
        trade_log = []

        while engine.state.current_bar.timestamp < end:
            engine.step_forward()                       # SAME function as manual mode
            orders = self.strategy.on_data(engine.state.current_bar, portfolio)
            for order in orders:
                next_bar = engine.peek_next_bar()
                if next_bar is None:
                    break
                fill = simulate_fill(order, next_bar)     # SAME function as manual mode
                portfolio.apply(fill)
                trade_log.append(fill)

        return BacktestReport(
            trade_log=trade_log,
            pbo_score=compute_pbo(trade_log),              # Layer 2 requirement — see below
            sharpe=compute_sharpe(trade_log),
            max_drawdown=compute_max_drawdown(trade_log),
            win_rate=compute_win_rate(trade_log),
        )
```

**Rules — this is the step most likely to be built wrong, read carefully:**
- `AlgoBacktestRunner.run()` must instantiate and drive `ReplayEngine`, exactly as written above. **Do not write a second, independent bar-iteration loop.** If the agent's first instinct is to loop over `self.data` directly inside `run()` without going through `ReplayEngine.step_forward()`, that is wrong — stop and use the shared engine instead.
- `compute_pbo()` must be the same Probability-of-Backtest-Overfitting implementation used elsewhere in the system for strategy validation (Layer 2) — do not write a second PBO calculation here. If it doesn't exist yet elsewhere, build it as its own standalone, tested function first, then call it from both places.
- The `Strategy.on_data()` interface is deliberately shaped like QuantConnect's `OnData(slice)` pattern — one callback per bar, returns orders — so that anyone who's used QuantConnect can read a strategy written against this interface without translation.

**Tests to write before considering this module done:**
- Running the same strategy through `AlgoBacktestRunner` and through manual `ReplayEngine.step_forward()` + hand-placed equivalent orders produces identical fills, given identical input data and identical order timing. This is the test that actually proves the shared-core design worked.
- A strategy that places zero orders produces a `BacktestReport` with `pbo_score=None` (not a crash, not a fabricated 0.0) — insufficient trade history must be represented explicitly.
- A strategy deliberately designed to look ahead (reads `engine.data[idx+5]` directly, bypassing `peek_next_bar()`) should be *possible to write* but the resulting backtest should be flagged separately as a code-review concern — this is a reminder to review any strategy code for direct `self.data` indexing rather than using engine methods, not something to unit-test automatically.

---

## 6. UI wiring checklist (do this last, only after Steps 2–5 pass their tests)

- [ ] Regime badge (top-right) and regime label (bottom) both read `ReplayState.regime` via the same subscription — delete whichever one currently computes its own value.
- [ ] Uncertainty gauge reads `ReplayState.uncertainty` — delete the static `u=0.000` placeholder entirely; if the calibration engine has no data yet, show `u=—` explicitly rather than a fake zero.
- [ ] `M_t` (or whatever this label represents — confirm with the calibration engine's actual output fields before wiring) reads from the same engine output, not a separate placeholder.
- [ ] Replay date/time field and the chart's own "Re:" timestamp label both read `ReplayState.current_bar.timestamp` — there must be exactly one timestamp value in the whole UI, displayed in two places.
- [ ] "Jump to Live" button switches `ReplayState.mode` to `"live"` and swaps the data source — confirm this doesn't leave stale `is_playing`/`playback_speed_ms` values from replay mode active in live mode.
- [ ] Rename or remove the "Patent Mode" toggle before any external demo or guide review — this is a presentation issue, not a technical one, but it belongs on this checklist so it isn't forgotten.

---

## 7. Definition of Done

This work is not complete until all of the following are true simultaneously, not just individually:

1. All unit tests listed in Steps 2–5 pass.
2. The cross-engine consistency test in Step 5 (manual vs. algo producing identical fills on identical input) passes.
3. Running the UI and manually stepping through 50+ bars produces zero instances of the regime badge and regime label disagreeing.
4. Running the UI and jumping to a new date produces a chart timestamp and a date-field value that match exactly, immediately, with no lag or stale frame.
5. No field in the UI displays a static placeholder number that isn't backed by a real computed value — audit every visible number on the dashboard against this rule specifically.

Do not mark this feature complete based on "it looks right in a quick manual test" — the bugs in the original screenshot almost certainly looked fine in a quick manual test too. Use the Step 7 checklist, not visual impression, as the actual completion criterion.
