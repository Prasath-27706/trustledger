"""
Deribit Real-Time Options Open Interest Gamma Exposure (GEX) Provider.
Integrates free public Deribit REST API (no authentication required)
to calculate institutional Dealer Gamma Exposure (Call GEX, Put GEX, Net GEX),
Call Wall (Resistance), Put Wall (Support), and Zero Gamma Flip Ray.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from layer1_data.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError

logger = logging.getLogger(__name__)

# Expiry date parsing: e.g. "27NOV26" -> (27, 11, 2026)
EXPIRY_REGEX = re.compile(r"^(\d{1,2})([A-Z]{3})(\d{2})$")
MONTHS_MAP = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12
}


class DeribitGEXProvider:
    """
    Real-Time Options GEX Provider powered by Deribit's free public market data.
    Provides institutional Gamma Exposure ladders for BTC, ETH, SOL, etc.
    Features:
      - Live Black-Scholes gamma calculation per option contract
      - Dollar GEX aggregation per strike (Gamma * OI * Spot^2 * 0.01)
      - Call Wall (major dealer call resistance) & Put Wall (major dealer put support)
      - Zero Gamma Flip Ray (volatility pinning vs volatility acceleration transition)
      - In-memory 60-second TTL cache to prevent rate-limiting and protect thread loop
      - Circuit breaker protected for resilient fallback
    """

    name: str = "deribit_gex"

    def __init__(
        self,
        cache_ttl_seconds: float = 60.0,
        request_timeout: float = 6.0,
    ) -> None:
        self.cache_ttl = cache_ttl_seconds
        self.request_timeout = request_timeout
        self.circuit_breaker = CircuitBreaker(
            "deribit_gex", failure_threshold=4, recovery_timeout=25.0, success_threshold=2
        )
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._cache_ts: Dict[str, float] = {}

    def get_circuit_status(self) -> dict:
        return self.circuit_breaker.get_status()

    @staticmethod
    def normalize_currency(symbol: str) -> str:
        """Extracts base currency (e.g. BTCUSD, BTC/USD, BTC -> BTC)."""
        s = symbol.upper().replace("/", "").replace("-", "").replace("_", "").strip()
        if "BTC" in s:
            return "BTC"
        if "ETH" in s:
            return "ETH"
        if "SOL" in s:
            return "SOL"
        if "XRP" in s:
            return "XRP"
        return s

    def _fetch_deribit_book_summary(self, currency: str) -> List[Dict[str, Any]]:
        """Synchronously queries Deribit public book summary endpoint."""
        url = f"https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency={currency}&kind=option"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "TrustLedger-OrderFlow/2.0 (Debian x86_64; Institutional Architecture)",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=self.request_timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("result", [])

    def calculate_gex_from_options(
        self,
        options_data: List[Dict[str, Any]],
        currency: str,
        current_spot: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Parses raw Deribit option summaries and calculates the full GEX profile.
        """
        now = datetime.now(timezone.utc)
        now_ts = now.timestamp()

        strikes_map: Dict[float, Dict[str, float]] = {}
        spot_samples: List[float] = []
        total_call_oi = 0.0
        total_put_oi = 0.0

        for opt in options_data:
            name = opt.get("instrument_name", "")
            parts = name.split("-")
            if len(parts) != 4:
                continue
            curr, exp_str, strike_str, opt_type = parts
            try:
                strike = float(strike_str)
            except ValueError:
                continue
            opt_type = opt_type.upper()

            oi = float(opt.get("open_interest") or 0.0)
            if oi <= 0:
                continue

            underlying = float(opt.get("underlying_price") or opt.get("estimated_delivery_price") or 0.0)
            if underlying > 0:
                spot_samples.append(underlying)

            # Parse Expiry (08:00:00 UTC)
            m = EXPIRY_REGEX.match(exp_str)
            if not m:
                continue
            day = int(m.group(1))
            mon = MONTHS_MAP.get(m.group(2), 1)
            yr = int("20" + m.group(3))

            try:
                exp_dt = datetime(yr, mon, day, 8, 0, 0, tzinfo=timezone.utc)
                t_sec = exp_dt.timestamp() - now_ts
                if t_sec <= 0:
                    continue  # Skip expired contract
                T = max(0.0001, t_sec / (365.25 * 86400.0))
            except Exception:
                T = 0.1

            # Implied Volatility
            iv = float(opt.get("mark_iv") or 50.0) / 100.0
            if iv <= 0.01:
                iv = 0.50

            S = current_spot or (spot_samples[0] if spot_samples else (80000.0 if currency == "BTC" else 2500.0))
            denom = S * iv * math.sqrt(T)

            # Black-Scholes analytical gamma
            if denom > 0:
                # r assumed ~ 0.03
                d1 = (math.log(S / strike) + (0.03 + 0.5 * iv * iv) * T) / (iv * math.sqrt(T))
                phi = math.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
                gamma = phi / denom
            else:
                gamma = 0.0

            # Dollar GEX: Gamma * OI * S^2 * 0.01 ($ per 1% price change)
            dollar_gex = gamma * oi * (S ** 2) * 0.01

            if strike not in strikes_map:
                strikes_map[strike] = {
                    "call_gex": 0.0,
                    "put_gex": 0.0,
                    "call_oi": 0.0,
                    "put_oi": 0.0,
                }

            if opt_type == "C":
                strikes_map[strike]["call_gex"] += dollar_gex
                strikes_map[strike]["call_oi"] += oi
                total_call_oi += oi
            else:
                strikes_map[strike]["put_gex"] += dollar_gex
                strikes_map[strike]["put_oi"] += oi
                total_put_oi += oi

        spot_final = current_spot or (spot_samples[0] if spot_samples else 80000.0)
        sorted_strikes = sorted(strikes_map.keys())

        max_call_gex = -1.0
        call_wall = spot_final
        max_put_gex = -1.0
        put_wall = spot_final
        prev_net = None
        flip_price = None
        net_gamma_sum = 0.0

        strikes_out: List[Dict[str, Any]] = []

        for k in sorted_strikes:
            s_data = strikes_map[k]
            net_gex = s_data["call_gex"] - s_data["put_gex"]
            net_gamma_sum += net_gex

            if s_data["call_gex"] > max_call_gex:
                max_call_gex = s_data["call_gex"]
                call_wall = k
            if s_data["put_gex"] > max_put_gex:
                max_put_gex = s_data["put_gex"]
                put_wall = k

            # Zero Gamma Flip: crossing of net gamma from negative to positive or vice-versa
            if prev_net is not None and ((prev_net < 0 and net_gex >= 0) or (prev_net >= 0 and net_gex < 0)):
                if flip_price is None or abs(k - spot_final) < abs(flip_price - spot_final):
                    flip_price = k
            prev_net = net_gex

            strikes_out.append({
                "strike": k,
                "callGex": round(s_data["call_gex"], 2),
                "putGex": round(s_data["put_gex"], 2),
                "netGex": round(net_gex, 2),
                "callOi": round(s_data["call_oi"], 2),
                "putOi": round(s_data["put_oi"], 2),
            })

        flip_final = flip_price or spot_final
        regime = "POSITIVE" if spot_final >= flip_final else "NEGATIVE"

        return {
            "symbol": f"{currency}USD",
            "currency": currency,
            "source": f"DERIBIT_{currency}_OPTIONS_OI",
            "currentPrice": round(spot_final, 2),
            "flipPrice": round(flip_final, 2),
            "callWall": round(call_wall, 2),
            "putWall": round(put_wall, 2),
            "regime": regime,
            "netGammaSum": round(net_gamma_sum, 2),
            "totalOpenInterest": round(total_call_oi + total_put_oi, 2),
            "callOpenInterest": round(total_call_oi, 2),
            "putOpenInterest": round(total_put_oi, 2),
            "contractCount": len(options_data),
            "strikesCount": len(strikes_out),
            "strikes": strikes_out,
            "isSynthetic": False,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def get_options_gex(
        self,
        symbol_or_currency: str = "BTC",
        current_spot: Optional[float] = None,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """
        Retrieves real Deribit Options GEX for the requested currency/symbol.
        Uses in-memory 60s caching and circuit breaker protection.
        """
        curr = self.normalize_currency(symbol_or_currency)
        now = datetime.now(timezone.utc).timestamp()

        # Check Cache
        if not force_refresh and curr in self._cache and (now - self._cache_ts.get(curr, 0)) < self.cache_ttl:
            cached = self._cache[curr]
            if current_spot and current_spot > 0:
                cached["currentPrice"] = current_spot
                cached["regime"] = "POSITIVE" if current_spot >= cached["flipPrice"] else "NEGATIVE"
            return cached

        if not self.circuit_breaker.can_execute():
            # If circuit breaker open, return stale cache if available
            if curr in self._cache:
                logger.warning("Deribit GEX circuit breaker OPEN; serving stale cache for %s", curr)
                return self._cache[curr]
            raise CircuitBreakerOpenError(f"Deribit GEX circuit breaker OPEN for {curr}")

        try:
            raw_options = self._fetch_deribit_book_summary(curr)
            if not raw_options:
                raise ValueError(f"Empty book summary response from Deribit for {curr}")

            gex_result = self.calculate_gex_from_options(raw_options, curr, current_spot=current_spot)
            self._cache[curr] = gex_result
            self._cache_ts[curr] = now
            self.circuit_breaker.record_success()
            return gex_result
        except Exception as e:
            self.circuit_breaker.record_failure()
            logger.warning("Deribit GEX query failed for %s (%s); checking cache fallback.", curr, e)
            if curr in self._cache:
                return self._cache[curr]
            raise

    async def get_options_gex_async(
        self,
        symbol_or_currency: str = "BTC",
        current_spot: Optional[float] = None,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """Async wrapper delegating network I/O to a worker thread."""
        return await asyncio.to_thread(
            self.get_options_gex,
            symbol_or_currency=symbol_or_currency,
            current_spot=current_spot,
            force_refresh=force_refresh,
        )

