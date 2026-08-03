import os
import requests
from datetime import datetime, timezone
from typing import List, Optional, Any
from .providers import BaseMarketProvider, ProviderCapabilities
from .market_models import Candle

class TwelveDataMarketProvider(BaseMarketProvider):
    """
    TwelveData provider implementing the BaseMarketProvider interface.
    Fetches historical OHLC bar series and wraps them into canonical Candle structures.
    """
    name = "twelvedata"

    def __init__(self, api_key: Optional[str] = None) -> None:
        caps = ProviderCapabilities(
            has_historical_ohlc=True
        )
        super().__init__(caps)
        self.api_key = api_key or os.getenv("TWELVEDATA_API_KEY", "")
        self.base_url = "https://api.twelvedata.com"

    def fetch_historical_ohlc(self, instrument: Any, start: datetime, end: datetime, timeframe: str) -> List[Candle]:
        # Formulate symbol formatting: e.g. EURUSD -> EUR/USD
        symbol = instrument.symbol.replace("_", "/")
        if len(symbol) == 6 and symbol.isalpha() and symbol.isupper():
            symbol = f"{symbol[:3]}/{symbol[3:]}"

        # Map standard timeframes to TwelveData interval mappings
        interval = "1min"
        tf = timeframe.lower()
        if tf in ["1m", "1min"]:
            interval = "1min"
        elif tf in ["5m", "5min"]:
            interval = "5min"
        elif tf in ["15m", "15min"]:
            interval = "15min"
        elif tf in ["1h", "60min"]:
            interval = "1h"
        elif tf in ["4h", "240min"]:
            interval = "4h"
        elif tf in ["d", "1d", "day", "1day"]:
            interval = "1day"

        start_str = start.strftime("%Y-%m-%d %H:%M:%S")
        end_str = end.strftime("%Y-%m-%d %H:%M:%S")

        params = {
            "symbol": symbol,
            "interval": interval,
            "start_date": start_str,
            "end_date": end_str,
            "apikey": self.api_key,
            "outputsize": 5000
        }

        url = f"{self.base_url}/time_series"
        candles: List[Candle] = []

        try:
            response = requests.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                if "values" in data:
                    for val in data["values"]:
                        date_str = val["datetime"]
                        if len(date_str) == 10:
                            dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                        elif len(date_str) == 16:
                            dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
                        else:
                            dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)

                        volume_val = 0.0
                        if "volume" in val and val["volume"]:
                            try:
                                volume_val = float(val["volume"])
                            except ValueError:
                                pass

                        candles.append(Candle(
                            timestamp=dt,
                            open=float(val["open"]),
                            high=float(val["high"]),
                            low=float(val["low"]),
                            close=float(val["close"]),
                            volume=volume_val,
                            tick_count=0
                        ))
                else:
                    msg = data.get("message", "No values returned")
                    raise RuntimeError(f"TwelveData API error: {msg}")
            else:
                raise RuntimeError(f"TwelveData API HTTP status: {response.status_code}")
        except Exception as e:
            raise RuntimeError(f"TwelveData fetch failed: {e}")

        # Sort chronologically (TwelveData returns reverse order)
        candles.sort(key=lambda c: c.timestamp)
        return candles
