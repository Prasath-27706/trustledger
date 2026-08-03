"""
Layer 1 — TwelveData provider implementation
SRS refs: FR-1, NFR-6 (extensibility)
Provides historical and real-time streaming market data via TwelveData API.
"""
import os
import requests
import logging
from datetime import datetime, timezone
from typing import List, Optional
from .base import MarketDataProvider
from ..schema import Tick, detect_gaps

logger = logging.getLogger(__name__)


class TwelveDataProvider(MarketDataProvider):
    """
    Market data provider implementation for TwelveData.
    Supports Forex, Stocks, and Futures (including CME symbols).
    """
    name = "twelvedata"
    base_url = "https://api.twelvedata.com"

    def __init__(self, api_key: Optional[str] = None) -> None:
        self.api_key = api_key or os.getenv("TWELVEDATA_API_KEY", "")
        self.last_error = ""
        if not self.api_key:
            logger.warning("TwelveData API key is not set. Requests will fail or be heavily rate-limited.")

    def get_historical(self, instrument: str, start: datetime, end: datetime, interval: str = "1min") -> List[Tick]:
        """
        Retrieves historical time series data from TwelveData.
        Supports standard pairs (e.g. EUR/USD) or futures symbols (e.g. CME / CME Futures).
        """
        # TwelveData expects symbols like "EUR/USD" or "ES"
        symbol = instrument.replace("_", "/")
        if len(symbol) == 6 and symbol.isalpha() and symbol.isupper():
            symbol = f"{symbol[:3]}/{symbol[3:]}"
        
        # Convert start/end to TwelveData expected string format: YYYY-MM-DD HH:MM:SS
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
        ticks: List[Tick] = []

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
                        price = float(val["close"])
                        # Construct nominal bid/ask spread
                        ticks.append(
                            Tick(
                                instrument=instrument,
                                timestamp=dt,
                                bid=price,
                                ask=price + 0.0001,
                                source=self.name,
                                open_val=float(val["open"]) if "open" in val else None,
                                high_val=float(val["high"]) if "high" in val else None,
                                low_val=float(val["low"]) if "low" in val else None,
                                close_val=float(val["close"]) if "close" in val else None
                            )
                        )
                else:
                    self.last_error = data.get('message', 'No values returned')
                    logger.error(f"TwelveData API error: {self.last_error}")
            else:
                self.last_error = f"HTTP status {response.status_code}"
                logger.error(f"Failed TwelveData call: {self.last_error}")
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"Error fetching historical data from TwelveData: {self.last_error}")

        # Sort chronologically as TwelveData returns reverse order
        ticks.sort(key=lambda t: t.timestamp)

        # Run tick-integrity checks
        gaps = detect_gaps(ticks)
        if gaps:
            logger.warning(f"Detected {len(gaps)} gaps in TwelveData historical stream.")

        return ticks

    def stream_live(self, instrument: str):
        """
        Yields live ticks from TwelveData.
        For production, this would open a WebSocket connection.
        For polling/fallback, uses the TwelveData /price REST endpoint.
        """
        # Real-time websocket loop can be added here.
        # Fallback to polling /price endpoint:
        symbol = instrument.replace("_", "/")
        if len(symbol) == 6 and symbol.isalpha() and symbol.isupper():
            symbol = f"{symbol[:3]}/{symbol[3:]}"
        params = {
            "symbol": symbol,
            "apikey": self.api_key
        }
        url = f"{self.base_url}/price"

        try:
            response = requests.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                if "price" in data:
                    price = float(data["price"])
                    yield Tick(
                        instrument=instrument,
                        timestamp=datetime.now(timezone.utc),
                        bid=price,
                        ask=price + 0.0001,
                        source=self.name
                    )
        except Exception as e:
            logger.error(f"Error streaming live tick from TwelveData: {e}")
