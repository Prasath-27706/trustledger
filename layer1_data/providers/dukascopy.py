"""
Layer 1 — Dukascopy/HistData provider (academic-phase implementation)
SRS refs: FR-1

First real implementation of MarketDataProvider. Fill in the actual download/
parsing logic against Dukascopy's historical tick data format. Kept as a
stub here so the interface contract is committed before the implementation
details are, per SRS Section 2.1 (build the boundary first).
"""
import struct
import lzma
import logging
import requests
from datetime import datetime, timedelta
from typing import List

from .base import MarketDataProvider
from ..schema import Tick, detect_gaps

logger = logging.getLogger(__name__)

class DukascopyProvider(MarketDataProvider):
    name = "dukascopy"
    base_url = "https://datafeed.dukascopy.com/datafeed"

    INSTRUMENT_MULTIPLIERS = {
        "EURUSD": 100000.0,
        "GBPUSD": 100000.0,
        "AUDUSD": 100000.0,
        "NZDUSD": 100000.0,
        "USDCAD": 100000.0,
        "USDCHF": 100000.0,
        "EURGBP": 100000.0,
        "EURCHF": 100000.0,
        "EURJPY": 1000.0,
        "GBPJPY": 1000.0,
        "USDJPY": 1000.0,
        "CHFJPY": 1000.0,
        "CADJPY": 1000.0,
        "AUDJPY": 1000.0,
        "NZDJPY": 1000.0,
        "XAUUSD": 1000.0,
        "USDRUB": 1000.0,
        "EURRUB": 1000.0,
    }

    def _get_multiplier(self, instrument: str) -> float:
        """
        SRS ref: FR-1
        Determine price divisor for Dukascopy ticks based on an explicit metadata lookup table.
        """
        normalized = instrument.replace("/", "").replace("_", "").upper()
        if normalized in self.INSTRUMENT_MULTIPLIERS:
            return self.INSTRUMENT_MULTIPLIERS[normalized]
        
        logger.warning(f"Instrument '{instrument}' not found in metadata lookup table. Defaulting to 100000.0 multiplier.")
        return 100000.0

    def get_historical(self, instrument: str, start: datetime, end: datetime) -> List[Tick]:
        """
        Download & parse Dukascopy .bi5 tick files for `instrument` between `start` and `end`.
        Runs through detect_gaps() before returning.
        SRS ref: FR-1
        """
        ticks: List[Tick] = []
        multiplier = self._get_multiplier(instrument)
        
        # Dukascopy expects instruments like "EURUSD"
        normalized_instrument = instrument.replace("/", "").replace("_", "").upper()

        current_time = start.replace(minute=0, second=0, microsecond=0)
        
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TrustLedger/1.0"
        }
        
        while current_time < end:
            # Month is 0-indexed in Dukascopy URL: 00 for January
            url = f"{self.base_url}/{normalized_instrument}/{current_time.year}/{current_time.month - 1:02d}/{current_time.day:02d}/{current_time.hour:02d}h_ticks.bi5"
            
            try:
                response = requests.get(url, headers=headers, timeout=10)
                if response.status_code == 200 and len(response.content) > 0:
                    try:
                        # Decompress using raw LZMA (FORMAT_ALONE) as .bi5 files lack the .xz container
                        data = lzma.decompress(response.content, format=lzma.FORMAT_ALONE)
                        # Each tick is 20 bytes: 3 uints (time, ask, bid), 2 floats (ask_vol, bid_vol)
                        for i in range(0, len(data), 20):
                            chunk = data[i:i+20]
                            if len(chunk) == 20:
                                ms, ask, bid, a_vol, b_vol = struct.unpack('>IIIff', chunk)
                                tick_time = current_time + timedelta(milliseconds=ms)
                                
                                # Filter to exact start/end range
                                if start <= tick_time <= end:
                                    ticks.append(
                                        Tick(
                                            instrument=instrument,
                                            timestamp=tick_time,
                                            bid=bid / multiplier,
                                            ask=ask / multiplier,
                                            source=self.name
                                        )
                                    )
                    except lzma.LZMAError as e:
                        logger.error(f"LZMA decompression failed for {url}: {e}")
                elif response.status_code != 404:
                    logger.warning(f"Unexpected status code {response.status_code} fetching {url}")
            except Exception as e:
                logger.error(f"Error downloading or parsing {url}: {e}")
                
            current_time += timedelta(hours=1)
            
        # NFR-X / FR-1: Run the result through detect_gaps()
        gaps = detect_gaps(ticks)
        if gaps:
            logger.warning(f"Detected {len(gaps)} gaps in {instrument} historical data.")
            for prev, nxt, gap_secs in gaps:
                logger.debug(f"Gap: {gap_secs}s between {prev.timestamp} and {nxt.timestamp}")
                
        return ticks

    def stream_live(self, instrument: str):
        # Dukascopy free historical download has no live streaming feed.
        # This provider is validation/backtesting-only; live streaming
        # comes from whichever broker is chosen for Layer 5 (see
        # DECISIONS.md — broker TBD, OANDA unavailable for India).
        raise NotImplementedError("Dukascopy is a historical-only provider")
