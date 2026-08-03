import pytest
import math

# Mock Python implementations of Indicator Engine plugins to verify calculation math and schedules

class MockCandle:
    def __init__(self, open_p: float, high: float, low: float, close: float, volume: float = 100):
        self.open = open_p
        self.high = high
        self.low = low
        self.close = close
        self.volume = volume

def get_series_value(candle: MockCandle, source: str) -> float:
    if source == "open": return candle.open
    if source == "high": return candle.high
    if source == "low": return candle.low
    if source == "close": return candle.close
    if source == "hl2": return (candle.high + candle.low) / 2.0
    if source == "hlc3": return (candle.high + candle.low + candle.close) / 3.0
    if source == "ohlc4": return (candle.open + candle.high + candle.low + candle.close) / 4.0
    return candle.close


class SMAModel:
    def __init__(self, period: int = 9, source: str = "close"):
        self.period = period
        self.source = source
        self.outputs = []

    def calculate(self, candles: list[MockCandle]):
        self.outputs = [None] * len(candles)
        sum_p = 0.0
        for i in range(len(candles)):
            sum_p += get_series_value(candles[i], self.source)
            if i >= self.period - 1:
                if i >= self.period:
                    sum_p -= get_series_value(candles[i - self.period], self.source)
                self.outputs[i] = sum_p / self.period


class EMAModel:
    def __init__(self, period: int = 9, source: str = "close"):
        self.period = period
        self.source = source
        self.outputs = []

    def calculate(self, candles: list[MockCandle]):
        self.outputs = [None] * len(candles)
        if len(candles) < self.period:
            return
        
        alpha = 2.0 / (self.period + 1)
        
        # Seed with SMA
        seed_sum = sum(get_series_value(candles[i], self.source) for i in range(self.period))
        self.outputs[self.period - 1] = seed_sum / self.period

        for i in range(self.period, len(candles)):
            val = get_series_value(candles[i], self.source)
            self.outputs[i] = val * alpha + self.outputs[i - 1] * (1.0 - alpha)


class RSIModel:
    def __init__(self, period: int = 14, source: str = "close"):
        self.period = period
        self.source = source
        self.outputs = []

    def calculate(self, candles: list[MockCandle]):
        self.outputs = [None] * len(candles)
        if len(candles) <= self.period:
            return

        avg_gain = 0.0
        avg_loss = 0.0

        for i in range(1, self.period + 1):
            diff = get_series_value(candles[i], self.source) - get_series_value(candles[i - 1], self.source)
            if diff > 0:
                avg_gain += diff
            else:
                avg_loss -= diff
        avg_gain /= self.period
        avg_loss /= self.period

        self.outputs[self.period] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)

        for i in range(self.period + 1, len(candles)):
            diff = get_series_value(candles[i], self.source) - get_series_value(candles[i - 1], self.source)
            gain = diff if diff > 0 else 0.0
            loss = -diff if diff < 0 else 0.0

            avg_gain = (avg_gain * (self.period - 1) + gain) / self.period
            avg_loss = (avg_loss * (self.period - 1) + loss) / self.period

            self.outputs[i] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def aggregate_timeframe_bars(candles1m: list[MockCandle], factor: int) -> list[MockCandle]:
    aggregated = []
    for i in range(0, len(candles1m), factor):
        chunk = candles1m[i : i + factor]
        if not chunk:
            continue
        op = chunk[0].open
        cl = chunk[-1].close
        hi = max(c.high for c in chunk)
        lo = min(c.low for c in chunk)
        vol = sum(c.volume for c in chunk)
        aggregated.append(MockCandle(op, hi, lo, cl, vol))
    return aggregated


# --- UNIT TESTS ---

def test_sma_mathematical_correctness():
    candles = [MockCandle(10, 10, 10, float(i)) for i in range(1, 11)] # Close: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
    sma = SMAModel(period=3, source="close")
    sma.calculate(candles)
    
    # First 2 values should be None
    assert sma.outputs[0] is None
    assert sma.outputs[1] is None
    # 3rd value (1+2+3)/3 = 2.0
    assert math.isclose(sma.outputs[2], 2.0)
    # Last value (8+9+10)/3 = 9.0
    assert math.isclose(sma.outputs[9], 9.0)


def test_ema_mathematical_correctness():
    candles = [MockCandle(10, 10, 10, 10.0 + i) for i in range(5)] # Close: 10, 11, 12, 13, 14
    ema = EMAModel(period=3, source="close")
    ema.calculate(candles)

    # Seed = (10+11+12)/3 = 11.0
    assert math.isclose(ema.outputs[2], 11.0)
    
    # 4th value: alpha = 2 / 4 = 0.5. Next Close = 13
    # ema = 13 * 0.5 + 11 * 0.5 = 12.0
    assert math.isclose(ema.outputs[3], 12.0)


def test_rsi_mathematical_correctness():
    # Constant closes = RSI stable or None
    candles = [MockCandle(1.0850, 1.0850, 1.0850, 1.0850) for _ in range(20)]
    rsi = RSIModel(period=14, source="close")
    rsi.calculate(candles)
    
    assert rsi.outputs[13] is None
    # No price change -> gains/losses zero -> RSI = 100
    assert rsi.outputs[14] == 100.0


def test_multi_timeframe_aggregation():
    candles1m = [MockCandle(10, 12, 8, 11, 100) for _ in range(15)]
    # Aggregate to 5m timeframe
    candles5m = aggregate_timeframe_bars(candles1m, 5)
    
    assert len(candles5m) == 3
    # Volume aggregated: 5 * 100 = 500
    assert candles5m[0].volume == 500


def test_topological_sort_dependencies():
    # Simulating registry dependency resolution
    # B depends on A
    dependencies = {
        "A": [],
        "B": ["A"],
        "C": ["B", "A"]
    }

    # Find execution order
    visited = set()
    order = []

    def dfs(node):
        if node in visited:
            return
        for dep in dependencies[node]:
            dfs(dep)
        visited.add(node)
        order.append(node)

    for k in dependencies:
        dfs(k)

    # Topological sort assertion
    assert order.index("A") < order.index("B")
    assert order.index("B") < order.index("C")
