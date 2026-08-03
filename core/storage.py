import os
import json
import bisect
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

class HistoricalBarStorage:
    """
    Manages saving and loading canonical Candle aggregates on local storage (JSON format).
    """
    def __init__(self, data_directory: str) -> None:
        self.data_directory = data_directory
        os.makedirs(data_directory, exist_ok=True)

    def _get_path(self, symbol: str, timeframe: str) -> str:
        return os.path.join(self.data_directory, f"{symbol}_{timeframe}_bars.json")

    def save_bars(self, symbol: str, timeframe: str, candles: List[Any]) -> None:
        filepath = self._get_path(symbol, timeframe)
        data = []
        for c in candles:
            data.append({
                "timestamp": c.timestamp.isoformat(),
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
                "tick_count": c.tick_count,
                "is_simulated": c.is_simulated
            })
        with open(filepath, "w") as f:
            json.dump(data, f)

    def load_bars(self, symbol: str, timeframe: str) -> List[Any]:
        from .market_models import Candle
        filepath = self._get_path(symbol, timeframe)
        if not os.path.exists(filepath):
            return []
        try:
            with open(filepath, "r") as f:
                data = json.load(f)
            candles = []
            for item in data:
                candles.append(Candle(
                    timestamp=datetime.fromisoformat(item["timestamp"]),
                    open=item["open"],
                    high=item["high"],
                    low=item["low"],
                    close=item["close"],
                    volume=item["volume"],
                    tick_count=item["tick_count"],
                    is_simulated=item["is_simulated"]
                ))
            candles.sort(key=lambda c: c.timestamp)
            return candles
        except Exception:
            return []


class HistoricalTickStorage:
    """
    Manages saving and loading high-frequency canonical Tick series on local storage.
    """
    def __init__(self, data_directory: str) -> None:
        self.data_directory = data_directory
        os.makedirs(data_directory, exist_ok=True)

    def _get_path(self, symbol: str) -> str:
        return os.path.join(self.data_directory, f"{symbol}_ticks.json")

    def save_ticks(self, symbol: str, ticks: List[Any]) -> None:
        filepath = self._get_path(symbol)
        data = []
        for t in ticks:
            data.append({
                "timestamp": t.timestamp.isoformat(),
                "instrument": t.instrument,
                "price": t.price,
                "volume": t.volume,
                "source": t.source
            })
        with open(filepath, "w") as f:
            json.dump(data, f)

    def load_ticks(self, symbol: str) -> List[Any]:
        from .market_models import Tick
        filepath = self._get_path(symbol)
        if not os.path.exists(filepath):
            return []
        try:
            with open(filepath, "r") as f:
                data = json.load(f)
            ticks = []
            for item in data:
                ticks.append(Tick(
                    timestamp=datetime.fromisoformat(item["timestamp"]),
                    instrument=item["instrument"],
                    price=item["price"],
                    volume=item["volume"],
                    source=item["source"]
                ))
            ticks.sort(key=lambda t: t.timestamp)
            return ticks
        except Exception:
            return []


class ReplayStorage:
    """
    Manages storage for historical replay payloads (ticks/quotes streams).
    """
    def __init__(self, data_directory: str) -> None:
        self.data_directory = data_directory

    def load_replay_stream(self, symbol: str) -> List[Any]:
        # Uses tick storage as the default raw stream source for playbacks
        tick_store = HistoricalTickStorage(self.data_directory)
        return tick_store.load_ticks(symbol)


class QueryEngine:
    """
    Engine executing optimized binary search range queries over datasets
    containing timestamps.
    """
    @staticmethod
    def query_range(dataset: List[Any], start: datetime, end: datetime) -> List[Any]:
        """
        Queries sub-elements within a datetime range using binary search.
        Requires dataset elements to contain a 'timestamp' datetime property.
        """
        if not dataset:
            return []
        
        # Ensure timezone alignment
        start_tz = start.astimezone(timezone.utc) if start.tzinfo else start.replace(tzinfo=timezone.utc)
        end_tz = end.astimezone(timezone.utc) if end.tzinfo else end.replace(tzinfo=timezone.utc)

        def get_normalized_ts(item: Any) -> datetime:
            ts = item.timestamp
            if ts.tzinfo is None:
                return ts.replace(tzinfo=timezone.utc)
            return ts.astimezone(timezone.utc)

        left_idx = bisect.bisect_left(dataset, start_tz, key=get_normalized_ts)
        right_idx = bisect.bisect_right(dataset, end_tz, key=get_normalized_ts)

        return dataset[left_idx:right_idx]
