"""
Phase 10A Tests: ReplayCore, ReplayView, causality, stepping, seeking.

Tests cover:
  - ReplayCore stepping (forward, backward, jump)
  - ReplayCore peek_next (internal) and peek_history
  - ReplayView read-only facade (NO peek_next)
  - Causality enforcement (no future data leakage)
  - BAR_CLOSE timing behavior
  - Binary search / timestamp jumping
  - Immutability of views
"""
from __future__ import annotations

from typing import List

import pytest

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries
from backtest.replay_core import ReplayCore, ReplayCursor
from backtest.replay_view import ReplayView


# ======================================================================
# Fixtures
# ======================================================================

def _make_bar(timestamp: str, o: float = 1.1000, h: float = 1.1050,
              l: float = 1.0950, c: float = 1.1020, v: float = 100.0) -> OHLCVBar:
    return OHLCVBar(timestamp=timestamp, open=o, high=h, low=l, close=c, volume=v)


def _make_series(n: int = 10) -> BarSeries:
    """Create BarSeries with n hourly bars."""
    bars = []
    for i in range(n):
        ts = f"2024-01-{1 + i // 24:02d} {(i % 24):02d}:00:00"
        bars.append(_make_bar(ts, o=1.1000 + i * 0.0001))
    return BarSeries.from_list(bars)


@pytest.fixture
def series():
    return _make_series(10)


@pytest.fixture
def core(series):
    return ReplayCore(series)


@pytest.fixture
def view(core):
    """ReplayView after first step_forward."""
    core.step_forward()
    return ReplayView(core)


# ======================================================================
# ReplayCursor Tests
# ======================================================================

class TestReplayCursor:
    def test_cursor_properties(self, series):
        core = ReplayCore(series)
        cursor = core.cursor
        assert cursor.position == -1
        assert cursor.bar is None
        assert cursor.timestamp is None

    def test_cursor_after_step(self, series):
        core = ReplayCore(series)
        core.step_forward()
        cursor = core.cursor
        assert cursor.position == 0
        assert cursor.bar == series[0]
        assert cursor.timestamp == series[0].timestamp


# ======================================================================
# ReplayCore Stepping Tests
# ======================================================================

class TestReplayCoreStepping:
    def test_initial_state(self, core):
        assert core.is_at_start
        assert not core.is_at_end
        assert core.cursor.position == -1

    def test_step_forward(self, core):
        bar = core.step_forward()
        assert bar is not None
        assert bar.timestamp == "2024-01-01 00:00:00"
        assert core.cursor.position == 0

    def test_step_forward_to_end(self, core):
        for _ in range(10):
            core.step_forward()
        assert core.is_at_end
        bar = core.step_forward()
        assert bar is None  # no more bars

    def test_step_backward(self, core):
        core.step_forward()
        core.step_forward()
        bar = core.step_backward()
        assert bar is not None
        assert core.cursor.position == 0

    def test_step_backward_to_start(self, core):
        core.step_forward()
        bar = core.step_backward()
        assert bar is None  # back to position -1
        assert core.is_at_start

    def test_step_backward_past_start(self, core):
        bar = core.step_backward()
        assert bar is None
        assert core.cursor.position == -1

    def test_sequential_steps(self, core):
        timestamps = []
        for _ in range(5):
            bar = core.step_forward()
            if bar:
                timestamps.append(bar.timestamp)
        assert len(timestamps) == 5
        # Timestamps should be in order
        assert timestamps == sorted(timestamps)


# ======================================================================
# ReplayCore Jump Tests
# ======================================================================

class TestReplayCoreJump:
    def test_jump_to_middle(self, core):
        bar = core.jump_to(5)
        assert bar is not None
        assert core.cursor.position == 5
        assert bar.timestamp == core.bars[5].timestamp

    def test_jump_to_start(self, core):
        core.step_forward()
        core.step_forward()
        bar = core.jump_to(0)
        assert bar is not None
        assert core.cursor.position == 0

    def test_jump_to_end(self, core):
        bar = core.jump_to(9)
        assert bar is not None
        assert core.is_at_end

    def test_jump_out_of_range(self, core):
        with pytest.raises(IndexError):
            core.jump_to(100)

    def test_jump_negative(self, core):
        with pytest.raises(IndexError):
            core.jump_to(-5)

    def test_jump_to_timestamp(self, core):
        bar = core.jump_to_timestamp("2024-01-01 05:00:00")
        assert bar is not None
        assert core.cursor.position == 5

    def test_jump_to_timestamp_between_bars(self, core):
        # Jump to timestamp between bar 3 and bar 4
        bar = core.jump_to_timestamp("2024-01-01 03:30:00")
        assert bar is not None
        # Should land on bar 3 (at or before target)
        assert core.cursor.position == 3


# ======================================================================
# ReplayCore peek_next (Internal) Tests
# ======================================================================

class TestReplayCorePeekNext:
    """peek_next() is INTERNAL ONLY — tests verify it exists on ReplayCore
    but NOT on ReplayView."""

    def test_peek_next_exists_on_core(self, core):
        core.step_forward()
        next_bar = core.peek_next()
        assert next_bar is not None
        assert next_bar.timestamp == "2024-01-01 01:00:00"

    def test_peek_next_does_not_advance(self, core):
        core.step_forward()
        pos_before = core.cursor.position
        core.peek_next()
        assert core.cursor.position == pos_before

    def test_peek_next_at_end(self, core):
        for _ in range(10):
            core.step_forward()
        next_bar = core.peek_next()
        assert next_bar is None

    def test_peek_next_before_start(self, core):
        next_bar = core.peek_next()
        assert next_bar is not None  # bar 0 is next from position -1


# ======================================================================
# ReplayCore peek_history Tests
# ======================================================================

class TestReplayCorePeekHistory:
    def test_history_empty_before_start(self, core):
        history = core.peek_history(5)
        assert history == []

    def test_history_returns_bars(self, core):
        core.step_forward()
        core.step_forward()
        core.step_forward()
        history = core.peek_history(3)
        assert len(history) == 3

    def test_history_capped_at_available(self, core):
        core.step_forward()  # position 0
        history = core.peek_history(100)
        assert len(history) == 1  # only 1 bar available

    def test_history_includes_current(self, core):
        core.step_forward()
        core.step_forward()
        history = core.peek_history(2)
        assert history[-1].timestamp == "2024-01-01 01:00:00"


# ======================================================================
# ReplayView Tests
# ======================================================================

class TestReplayView:
    def test_view_has_no_peek_next(self, view):
        """ReplayView must NOT expose peek_next()."""
        assert not hasattr(view, 'peek_next')

    def test_view_current_bar(self, view):
        assert view.current_bar.timestamp == "2024-01-01 00:00:00"

    def test_view_current_time(self, view):
        assert view.current_time == "2024-01-01 00:00:00"

    def test_view_position(self, view):
        assert view.position == 0

    def test_view_bar_count(self, view):
        assert view.bar_count == 10

    def test_view_history(self, view):
        history = view.history(3)
        assert len(history) == 1  # only 1 bar at position 0

    def test_view_immutable(self, view):
        with pytest.raises(TypeError, match="immutable"):
            view.current_bar = _make_bar("2099-01-01 00:00:00")

    def test_view_cannot_delete_attr(self, view):
        with pytest.raises(TypeError, match="immutable"):
            del view._core

    def test_view_no_future_access(self, view):
        """ReplayView must not expose any future-data access methods."""
        public_methods = [m for m in dir(view) if not m.startswith('_')]
        forbidden = {'peek_next', 'peek_future', 'next_bar', 'future'}
        for method in forbidden:
            assert method not in public_methods, (
                f"ReplayView exposes forbidden method: {method}"
            )

    def test_view_with_no_current_bar(self, series):
        core = ReplayCore(series)
        view = ReplayView(core)
        with pytest.raises(IndexError, match="no current bar"):
            _ = view.current_bar


# ======================================================================
# Causality Enforcement Tests
# ======================================================================

class TestCausalityEnforcement:
    """Verify that future data never leaks into strategy/prediction inputs."""

    def test_strategy_replay_view_has_no_peek_next(self, series):
        """ReplayView must NOT expose peek_next() method."""
        core = ReplayCore(series)
        core.step_forward()
        view = ReplayView(core)
        assert not hasattr(view, 'peek_next')

    def test_replay_core_peek_next_is_internal(self, core):
        """peek_next() exists on ReplayCore but NOT on ReplayView."""
        # Verify it exists on core
        assert hasattr(core, 'peek_next')
        # Verify it does NOT exist on view
        core.step_forward()
        view = ReplayView(core)
        assert not hasattr(view, 'peek_next')

    def test_history_never_includes_future(self, core):
        """peek_history() must never return bars beyond current position."""
        for _ in range(5):
            core.step_forward()
        history = core.peek_history(100)
        max_idx = max(
            (i for i, bar in enumerate(core.bars) if bar in history),
            default=-1
        )
        assert max_idx <= core.cursor.position

    def test_bar_close_causal_sequence(self, core):
        """BAR_CLOSE: Bar T closes → indicators use data ≤ T → order fills at T+1."""
        # Step to bar 2
        core.step_forward()  # bar 0
        core.step_forward()  # bar 1
        core.step_forward()  # bar 2

        # Current bar is bar 2 (fully formed)
        assert core.cursor.position == 2

        # History (for indicators) includes bars 0, 1, 2 only
        history = core.peek_history(100)
        assert len(history) == 3
        assert all(
            core.bars.index(bar) <= 2 for bar in history
        )

        # peek_next() would return bar 3 (for fills only, not strategies)
        next_bar = core.peek_next()
        assert next_bar.timestamp == "2024-01-01 03:00:00"

    def test_bar_close_fill_at_next_bar(self, core):
        """BAR_CLOSE mode: market order fills at bar T+1 open."""
        core.step_forward()  # bar 0
        core.step_forward()  # bar 1

        # At bar 1: current bar = bar 1, next bar = bar 2
        current = core.cursor.bar
        next_bar = core.peek_next()

        # In BAR_CLOSE mode, fill would be at next_bar.open
        assert current.timestamp == "2024-01-01 01:00:00"
        assert next_bar.timestamp == "2024-01-01 02:00:00"
        assert next_bar.open == core.bars[2].open

    def test_indicator_only_sees_history(self, core):
        """Indicator computation must only use data ≤ T."""
        core.step_forward()  # bar 0
        core.step_forward()  # bar 1
        core.step_forward()  # bar 2

        history = core.peek_history(3)
        timestamps = [b.timestamp for b in history]

        # All timestamps must be ≤ current bar's timestamp
        current_ts = core.cursor.bar.timestamp
        for ts in timestamps:
            assert ts <= current_ts


# ======================================================================
# Binary Search Tests
# ======================================================================

class TestBinarySearch:
    def test_exact_timestamp(self, core):
        idx = core._binary_search(
            core._parse_timestamp("2024-01-01 05:00:00")
        )
        assert idx == 5

    def test_between_timestamps(self, core):
        idx = core._binary_search(
            core._parse_timestamp("2024-01-01 05:30:00")
        )
        assert idx == 5  # should land on bar 5 (at or before)

    def test_before_first_bar(self, core):
        idx = core._binary_search(
            core._parse_timestamp("2023-12-31 00:00:00")
        )
        assert idx == 0

    def test_after_last_bar(self, core):
        idx = core._binary_search(
            core._parse_timestamp("2025-01-01 00:00:00")
        )
        assert idx == 9  # last bar


# ======================================================================
# Determinism Tests
# ======================================================================

class TestDeterminism:
    """Verify deterministic replay behavior."""

    def test_same_steps_same_result(self):
        """Two cores with same data produce identical bar sequences."""
        s1 = _make_series(10)
        s2 = _make_series(10)

        c1 = ReplayCore(s1)
        c2 = ReplayCore(s2)

        seq1 = []
        seq2 = []
        for _ in range(10):
            b1 = c1.step_forward()
            b2 = c2.step_forward()
            if b1:
                seq1.append(b1.timestamp)
            if b2:
                seq2.append(b2.timestamp)

        assert seq1 == seq2

    def test_jump_equivalent_to_stepping(self):
        """Jumping to index N should give same bar as stepping N+1 times (from -1)."""
        series = _make_series(10)

        c1 = ReplayCore(series)
        c2 = ReplayCore(series)

        # Step 6 times (from -1 to 5)
        for _ in range(6):
            c1.step_forward()

        # Jump to 5
        c2.jump_to(5)

        assert c1.cursor.position == c2.cursor.position
        assert c1.cursor.bar.timestamp == c2.cursor.bar.timestamp
