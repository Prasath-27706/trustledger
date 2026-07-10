"""
Starter test — replace/expand as each layer is implemented.
SRS Section 8.1: minimum 70% coverage target for Layers 4 and 6 specifically.
"""
from datetime import datetime, timedelta
from layer1_data.schema import Tick, detect_gaps


def test_detect_gaps_flags_large_time_jump():
    t0 = datetime(2026, 7, 9, 10, 0, 0)
    ticks = [
        Tick(instrument="EURUSD", timestamp=t0, bid=1.1000, ask=1.1002),
        Tick(instrument="EURUSD", timestamp=t0 + timedelta(seconds=1), bid=1.1001, ask=1.1003),
        Tick(instrument="EURUSD", timestamp=t0 + timedelta(seconds=30), bid=1.1050, ask=1.1052),  # gap
    ]
    gaps = detect_gaps(ticks, max_gap_seconds=5.0)
    assert len(gaps) == 1
    assert gaps[0][2] == 29.0


def test_no_gaps_when_ticks_are_continuous():
    t0 = datetime(2026, 7, 9, 10, 0, 0)
    ticks = [
        Tick(instrument="EURUSD", timestamp=t0 + timedelta(seconds=i), bid=1.1, ask=1.1002)
        for i in range(5)
    ]
    assert detect_gaps(ticks, max_gap_seconds=5.0) == []
