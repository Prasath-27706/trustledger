"""
OHLCV control-tick generation for intrabar fill fidelity (Forex Tester parity).

Forex Tester exposes two tick-generation modes when only minute bars exist:
  1. "Generate ticks by OHLC points" — each bar yields 1-4 ticks built from its
     Open/High/Low/Close (fewer than 4 when Open==High or Low==Close). This is
     the recommended default: fastest, deterministic, good testing quality.
  2. "Generate ticks randomly by volume" — not implemented here yet (Phase later).

This module is a PURE function of a single bar: no engine/state imports, no
side effects. Fill evaluation derives from these control points but uses the
conservative per-bar resolution (stop-first) in fill_simulation.py, because with
only OHLC we cannot know the true intra-bar ordering of High vs Low.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from state.replay_state import OHLCVBar


@dataclass(frozen=True)
class ControlTick:
    """A single ordered price point within a bar's tick sequence."""
    index: int          # 0-based position within the bar (0 == Open)
    label: str          # "O" | "H" | "L" | "C"
    price: float


def control_ticks(bar: OHLCVBar) -> List[ControlTick]:
    """
    Build the 1..4 ordered OHLC control ticks for `bar`.

    Ordering (deterministic, FT/MT5 OHLC convention):
      - Open first, then High, Low, and Close last.
      - A tick whose price equals its immediate predecessor is dropped (this is
        what makes Open==High or Low==Close collapse to fewer ticks).
      - The relative order of High vs Low inside the bar is unknowable from
        OHLC alone; fill resolution therefore uses the conservative per-bar
        stop-first rule (fill_simulation.resolve_position_exit) rather than
        relying on this tick order.

    Returns 1, 2, 3, or 4 ticks depending on how values coincide.
    """
    o, h, l, c = bar.open, bar.high, bar.low, bar.close
    ordered = [
        (o, "O"),
        (h, "H"),
        (l, "L"),
        (c, "C"),
    ]

    ticks: List[ControlTick] = []
    for price, label in ordered:
        if ticks and ticks[-1].price == price:
            # Deduplicate consecutive equal values (O==H, L==C, etc.).
            continue
        ticks.append(ControlTick(index=len(ticks), label=label, price=price))
    return ticks