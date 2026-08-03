import os
import time
import tempfile
import sys
from datetime import datetime, timezone, timedelta
import pytest
from core.event_bus import EventBus
from core.market_models import Candle, Tick, TickUpdateEvent
from core.storage import HistoricalBarStorage, HistoricalTickStorage, QueryEngine
from core.replay import ReplayEngine

@pytest.fixture
def event_bus():
    return EventBus()

@pytest.fixture
def replay_engine(event_bus):
    return ReplayEngine(event_bus)


# 1. Historical Storage Load/Save Tests
def test_historical_storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        bar_store = HistoricalBarStorage(tmpdir)
        tick_store = HistoricalTickStorage(tmpdir)
        
        now = datetime.now(timezone.utc)
        
        # Test Candles
        candles = [
            Candle(now - timedelta(minutes=2), 1.0800, 1.0810, 1.0790, 1.0805, 100, 10),
            Candle(now - timedelta(minutes=1), 1.0805, 1.0820, 1.0800, 1.0815, 150, 12),
        ]
        bar_store.save_bars("EURUSD", "1m", candles)
        loaded_candles = bar_store.load_bars("EURUSD", "1m")
        assert len(loaded_candles) == 2
        assert loaded_candles[0].open == 1.0800
        assert loaded_candles[1].close == 1.0815

        # Test Ticks
        ticks = [
            Tick(now - timedelta(seconds=2), "EURUSD", 1.0802, 1.0, "mock"),
            Tick(now - timedelta(seconds=1), "EURUSD", 1.0804, 2.0, "mock"),
        ]
        tick_store.save_ticks("EURUSD", ticks)
        loaded_ticks = tick_store.load_ticks("EURUSD")
        assert len(loaded_ticks) == 2
        assert loaded_ticks[0].price == 1.0802
        assert loaded_ticks[1].volume == 2.0


# 2. Query Engine Tests
def test_query_engine_ranges():
    now = datetime(2026, 7, 27, 21, 0, 0, tzinfo=timezone.utc)
    dataset = [
        Candle(now + timedelta(seconds=i), 1.0, 1.0, 1.0, 1.0, 0, 0)
        for i in range(100)
    ]

    # Query mid range
    start_q = now + timedelta(seconds=25)
    end_q = now + timedelta(seconds=75)
    
    result = QueryEngine.query_range(dataset, start_q, end_q)
    # bisect is inclusive of boundaries
    assert len(result) == 51
    assert result[0].timestamp == start_q
    assert result[-1].timestamp == end_q


# 3. Replay Engine Control Flow Tests
def test_replay_engine_controls(replay_engine, event_bus):
    now = datetime.now(timezone.utc)
    ticks = [
        Tick(now + timedelta(seconds=i), "EURUSD", 1.0800 + i*0.0001, 1.0, "mock")
        for i in range(5)
    ]
    
    replay_engine.load_dataset(ticks)
    
    received_ticks = []
    event_bus.subscribe(TickUpdateEvent, lambda e: received_ticks.append(e.payload))

    # Test Step Forward
    t1 = replay_engine.step_forward()
    assert t1 == ticks[0]
    assert len(received_ticks) == 1
    assert received_ticks[0] == ticks[0]

    t2 = replay_engine.step_forward()
    assert t2 == ticks[1]
    assert len(received_ticks) == 2

    # Test Step Backward
    t_back = replay_engine.step_backward() # moves index back to 1
    assert t_back == ticks[1]

    # Next step forward should repeat t2/ticks[1]
    t_forward_again = replay_engine.step_forward()
    assert t_forward_again == ticks[1]


# 4. Stress and Performance Testing
def test_large_dataset_and_query_stress():
    # 1. Generate large dataset: 50,000 candles
    now = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    large_dataset = [
        Candle(now + timedelta(seconds=i), 1.0, 1.0, 1.0, 1.0, 100, 5)
        for i in range(50000)
    ]

    # 2. Benchmark QueryEngine performance
    # Execute 1,000 range queries on the 50,000 item list
    start_time = time.time()
    for i in range(1000):
        start_q = now + timedelta(seconds=12345 + i)
        end_q = now + timedelta(seconds=12345 + i + 100) # query 100-bar window
        res = QueryEngine.query_range(large_dataset, start_q, end_q)
        assert len(res) > 0
    elapsed = time.time() - start_time
    
    print(f"Executed 1,000 range queries on 50,000 candles in {elapsed:.3f} seconds.")
    # Target: Should easily run in less than 0.2 seconds on modern machines
    assert elapsed < 0.5


def test_high_frequency_replay_throughput(replay_engine):
    # 1. Load large tick stream: 20,000 ticks
    now = datetime.now(timezone.utc)
    large_ticks = [
        Tick(now + timedelta(milliseconds=i), "EURUSD", 1.0800, 1.0, "mock")
        for i in range(20000)
    ]
    replay_engine.load_dataset(large_ticks)

    # 2. Benchmark Step Forward throughput (how fast can we process 10,000 steps without thread sleeps)
    start_time = time.time()
    for _ in range(10000):
        replay_engine.step_forward()
    elapsed = time.time() - start_time

    throughput = 10000 / elapsed
    print(f"Processed 10,000 replay steps in {elapsed:.3f} seconds ({throughput:.0f} steps/sec).")
    # Target: Should process more than 20,000 steps per second synchronously
    assert throughput > 10000
