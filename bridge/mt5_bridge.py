"""
Bridge — MetaTrader 5 REST Bridge Server
Runs inside the Wine container or Windows environment to bridge HTTP requests to the MT5 Client Terminal.
"""
import os
import sys
import logging
import threading
from typing import Optional
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from contextlib import asynccontextmanager

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mt5_bridge")

# Conditional MT5 import
MT5_AVAILABLE = False
try:
    if sys.platform == "win32" or "WINEPREFIX" in os.environ:
        import MetaTrader5 as mt5
        MT5_AVAILABLE = True
        logger.info("MetaTrader5 library loaded successfully.")
    else:
        logger.warning("Not running on Windows/Wine. Starting in Mock/Simulation mode.")
except ImportError:
    logger.warning("MetaTrader5 library not found. Starting in Mock/Simulation mode.")


_mt5_lock = None
_mt5_connected = False


def _ensure_mt5() -> bool:
    """
    Thread-safe check/repair of the MT5 terminal connection.

    Returns True if the terminal is reachable right now. If initialize() was
    never attempted, or the terminal dropped, it retries synchronously so the
    bridge heals itself the moment the MT5 terminal comes back up.
    """
    global _mt5_connected
    if not MT5_AVAILABLE:
        return False
    if _mt5_lock is None:
        return _mt5_connected
    with _mt5_lock:
        try:
            if _mt5_connected:
                # Cheap liveness probe — if account_info is None the terminal dropped.
                if mt5.account_info() is not None:
                    return True
                logger.warning("MT5 terminal connection lost; reconnecting...")
                _mt5_connected = False
            if mt5.initialize():
                _mt5_connected = True
                logger.info("Connected to MT5 terminal successfully.")
                return True
            logger.warning(f"MT5 terminal not ready yet: {mt5.last_error()}")
        except Exception as exc:
            logger.warning(f"MT5 ensure error: {exc}")
        return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _mt5_lock
    if MT5_AVAILABLE:
        _mt5_lock = threading.Lock()
        _ensure_mt5()
    yield
    if MT5_AVAILABLE:
        with _mt5_lock:
            mt5.shutdown()
            _mt5_connected = False
        logger.info("Disconnected from MT5 terminal.")


from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="TrustLedger MT5 REST Bridge", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    """
    Liveness endpoint. The API's bridge probe and the watchdog use this to
    decide whether the MT5 terminal is actually connected (not just the HTTP
    server being up).
    """
    return {
        "status": "ok",
        "mt5_available": MT5_AVAILABLE,
        "terminal_connected": _ensure_mt5(),
    }


# --- Symbol resolution ---

# Common display-name aliases mapped to base instrument names.  These are
# broker-agnostic: the resolver matches the *base* against the live symbol
# list of the connected account, so any suffix convention (".m", ".std",
# ".Cash", plain) is handled automatically.
COMMON_ALIASES = {
    "US30": "US30",
    "DJ30": "US30",
    "DOW": "US30",
    "SPX500": "US500",
    "SP500": "US500",
    "S&P500": "US500",
    "NAS100": "US100",
    "NDQ": "US100",
    "NASDAQ": "US100",
    "GER40": "DE40",
    "GERMAN40": "DE40",
    "UK100": "UK100",
    "FTSE100": "UK100",
    "JP225": "JP225",
    "NIKKEI": "JP225",
    "WTI": "WTI",
    "XAUUSD": "XAUUSD",
    "GOLD": "XAUUSD",
    "XAGUSD": "XAGUSD",
    "SILVER": "XAGUSD",
}

_symbol_cache = {"names": None, "ts": 0.0}
_mock_positions: dict = {}


def _live_symbol_names() -> list:
    """Live symbol list of the connected account, cached for ~5 seconds."""
    import time
    now = time.time()
    if _symbol_cache["names"] is None or now - _symbol_cache["ts"] > 5.0:
        names = []
        if MT5_AVAILABLE and _ensure_mt5():
            syms = mt5.symbols_get()
            if syms is not None:
                names = [s.name for s in syms]
        _symbol_cache["names"] = names
        _symbol_cache["ts"] = now
    return _symbol_cache["names"]


def _base_name(name: str) -> str:
    """Strip a broker suffix: 'EURUSD.m' -> 'EURUSD', 'US30.std' -> 'US30'."""
    return name.split(".")[0].upper()


def resolve_symbol(requested: str) -> str:
    """
    Resolve an arbitrary requested symbol name against the LIVE symbol list
    of the connected account.  Data-driven: works for any broker/account
    without hardcoding suffix conventions.

    1. Exact (case-insensitive) match.
    2. Base-name match (requested base equals a live symbol's base).
    3. Common-alias expansion, then base-name match.
    4. Fallback: return the requested symbol untouched.
    """
    req = (requested or "").strip()
    if not req:
        return requested
    req_upper = req.upper()

    live = _live_symbol_names()
    if not live:
        return requested

    # 1. Exact (case-insensitive) match.
    for name in live:
        if name.upper() == req_upper:
            return name

    # 2. Base-name match (requested symbol may already carry no suffix).
    req_base = _base_name(req)
    candidates = []
    for name in live:
        if _base_name(name) == req_base:
            candidates.append(name)
    if candidates:
        # Prefer the exact case-insensitive match if present, else the first.
        for name in candidates:
            if name.upper() == req_upper:
                return name
        return candidates[0]

    # 3. Common-alias expansion.
    alias = COMMON_ALIASES.get(req_upper)
    if alias:
        alias_upper = alias.upper()
        for name in live:
            if _base_name(name) == alias_upper:
                return name
        for name in live:
            if name.upper() == alias_upper:
                return name

    # 4. Fallback.
    return requested


# --- Schemas ---
class ConnectPayload(BaseModel):
    account: str
    password: str
    server: str


class OrderPayload(BaseModel):
    account_id: Optional[str] = "acc_1"
    symbol: str
    side: str  # BUY | SELL
    volume: float
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None


class ClosePayload(BaseModel):
    account_id: str
    symbol: str
    ticket: Optional[int] = None


class ModifyPayload(BaseModel):
    account_id: str
    symbol: str
    stop_loss: float
    take_profit: float


# --- Endpoints ---

@app.post("/connect")
def connect_mt5(payload: ConnectPayload):
    """
    Attempts to initialize and login to a specific MT5 account.
    """
    if not MT5_AVAILABLE:
        # Mock mode success for local Linux testing
        logger.info(f"Mocking connection login for account: {payload.account} on server: {payload.server}")
        return {
            "status": "success",
            "message": f"Mock connected to MT5 account {payload.account} successfully."
        }

    try:
        acc_id = int(payload.account)
    except ValueError:
        raise HTTPException(status_code=400, detail="Account ID must be numeric.")

    # Ensure the terminal is reachable, then attempt the login.
    if not _ensure_mt5():
        raise HTTPException(status_code=503, detail=f"MT5 terminal not connected: {mt5.last_error() if MT5_AVAILABLE else 'library unavailable'}")

    login_success = mt5.login(login=acc_id, password=payload.password, server=payload.server)
    if not login_success:
        error_code = mt5.last_error()
        raise HTTPException(status_code=401, detail=f"Failed to log into MT5 account. Error code: {error_code}")

    logger.info(f"Connected to MT5 account {payload.account} on server {payload.server}")
    return {
        "status": "success",
        "message": f"Successfully logged into MT5 account {payload.account}."
    }


@app.get("/account")
def get_account(account_id: str):
    """
    Returns account balance, equity, active positions, and daily profit/loss.
    """
    if not MT5_AVAILABLE:
        # Mock mode fallback for local Linux testing
        return {
            "status": "success",
            "account_id": account_id,
            "balance": 10000.0,
            "equity": 10250.0,
            "daily_pnl": 250.0,
            "open_positions": {"EURUSD": 0.1}
        }

    if not _ensure_mt5():
        raise HTTPException(status_code=503, detail="MT5 terminal not connected.")

    # Query active MT5 account info
    acc_info = mt5.account_info()
    if acc_info is None:
        raise HTTPException(status_code=500, detail="Failed to retrieve MT5 account info.")

    # Query active positions
    positions = mt5.positions_get()
    open_positions = {}
    if positions:
        for pos in positions:
            symbol = pos.symbol
            volume = pos.volume
            open_positions[symbol] = open_positions.get(symbol, 0.0) + volume

    # Calculate daily PnL (for demo/mock purposes, or from historical deals)
    # MT5 does not expose a simple "daily_pnl" property directly; we calculate it from equity vs balance
    daily_pnl = acc_info.equity - acc_info.balance

    return {
        "status": "success",
        "account_id": account_id,
        "balance": acc_info.balance,
        "equity": acc_info.equity,
        "daily_pnl": daily_pnl,
        "open_positions": open_positions
    }


@app.get("/positions")
def get_positions(account_id: str = "acc_1"):
    """
    Returns list of detailed open position records from MT5 or mock engine.
    """
    if not MT5_AVAILABLE:
        positions = []
        for sym, vol in _mock_positions.items():
            if vol != 0:
                positions.append({
                    "ticket": 998801,
                    "symbol": sym,
                    "side": "BUY" if vol > 0 else "SELL",
                    "volume": abs(vol),
                    "entryPrice": 1.15920,
                    "floatingPnl": 0.0,
                    "sl": 0.0,
                    "tp": 0.0
                })
        return {"status": "success", "positions": positions}

    if not _ensure_mt5():
        return {"status": "success", "positions": []}

    raw_positions = mt5.positions_get()
    if not raw_positions:
        return {"status": "success", "positions": []}

    result = []
    for p in raw_positions:
        side = "BUY" if p.type == mt5.ORDER_TYPE_BUY else "SELL"
        result.append({
            "ticket": int(p.ticket),
            "symbol": p.symbol,
            "side": side,
            "volume": float(p.volume),
            "entryPrice": float(p.price_open),
            "floatingPnl": float(p.profit),
            "sl": float(p.sl),
            "tp": float(p.tp)
        })
    return {"status": "success", "positions": result}


def _resolve_fill_mode(symbol: str) -> int:
    """
    Resolve the symbol's first supported order-filling mode.
    filling_mode is a bitmask: bit0=FOK, bit1=IOC, bit2=RETURN.
    Prefer FOK (fastest to guarantee) over IOC, and IOC over RETURN.
    """
    fill_mode = mt5.ORDER_FILLING_FOK
    try:
        sinfo = mt5.symbol_info(symbol)
        if sinfo is not None:
            mask = int(sinfo.filling_mode)
            if mask & 1:
                fill_mode = mt5.ORDER_FILLING_FOK
            elif mask & 2:
                fill_mode = mt5.ORDER_FILLING_IOC
            elif mask & 4:
                fill_mode = mt5.ORDER_FILLING_RETURN
    except Exception:
        pass
    return fill_mode


@app.post("/order")
def place_order(payload: OrderPayload):
    """
    Places a market Buy or Sell order in MT5.
    """
    if not MT5_AVAILABLE:
        logger.info(f"Mocking order placement: {payload}")
        return {
            "status": "success",
            "ticket": 999999,
            "symbol": payload.symbol,
            "volume": payload.volume
        }

    # Resolve order type
    order_type = mt5.ORDER_TYPE_BUY if payload.side.upper() == "BUY" else mt5.ORDER_TYPE_SELL

    if not _ensure_mt5():
        return {
            "status": "failed",
            "reason": "MT5 terminal not connected."
        }

    sym = resolve_symbol(payload.symbol)
    mt5.symbol_select(sym, True)
    fill_mode = _resolve_fill_mode(sym)
    tick = mt5.symbol_info_tick(sym)
    if tick is None:
        return {"status": "failed", "reason": f"No tick available for {sym}: {mt5.last_error()}"}
    req_price = float(tick.ask if order_type == mt5.ORDER_TYPE_BUY else tick.bid)

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": sym,
        "volume": payload.volume,
        "type": order_type,
        "price": req_price,
        "deviation": 20,
        "magic": 222007,
        "comment": "TrustLedger Execution Gate",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": fill_mode,
    }

    if payload.stop_loss:
        request["sl"] = payload.stop_loss
    if payload.take_profit:
        request["tp"] = payload.take_profit

    result = mt5.order_send(request)
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        return {
            "status": "failed",
            "reason": f"MT5 trade send failed: code {result.retcode}, error: {mt5.last_error()}"
        }

    fill_price = float(getattr(result, "price", 0.0) or req_price)
    return {
        "status": "success",
        "ticket": result.order,
        "symbol": sym,
        "volume": payload.volume,
        "price": fill_price,
    }


@app.post("/close")
def close_position(payload: ClosePayload):
    """
    Closes open positions on a given symbol (or a specific ticket when provided),
    returning realised PnL metadata for TrustLedger's live risk ledger.
    """
    if not MT5_AVAILABLE:
        logger.info(f"Mocking position close for symbol: {payload.symbol}")
        return {"status": "success", "closed": []}

    if not _ensure_mt5():
        return {"status": "failed", "reason": "MT5 terminal not connected."}

    sym = resolve_symbol(payload.symbol)
    positions = mt5.positions_get(ticket=int(payload.ticket)) if payload.ticket is not None else mt5.positions_get(symbol=sym)
    if not positions and payload.ticket is None and sym != payload.symbol:
        positions = mt5.positions_get(symbol=payload.symbol)
    if not positions:
        return {"status": "success", "message": "No open positions found to close.", "closed": []}

    closed_records = []
    out_entries = {
        getattr(mt5, "DEAL_ENTRY_OUT", 1),
        getattr(mt5, "DEAL_ENTRY_INOUT", 2),
        getattr(mt5, "DEAL_ENTRY_OUT_BY", 3),
    }
    for pos in positions:
        # Send opposite order to close out the position deal
        close_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        tick = mt5.symbol_info_tick(pos.symbol)
        if tick is None:
            return {"status": "failed", "reason": f"No tick for {pos.symbol}"}
        price = float(tick.bid if close_type == mt5.ORDER_TYPE_SELL else tick.ask)
        pre_profit = float(getattr(pos, "profit", 0.0) or 0.0)
        entry_px = float(getattr(pos, "price_open", 0.0) or 0.0)
        pos_side = "BUY" if pos.type == mt5.ORDER_TYPE_BUY else "SELL"

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": pos.symbol,
            "volume": pos.volume,
            "type": close_type,
            "position": pos.ticket,
            "price": price,
            "deviation": 20,
            "magic": 222007,
            "comment": "TrustLedger Emergency Close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": _resolve_fill_mode(pos.symbol),
        }
        result = mt5.order_send(request)
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            return {
                "status": "failed",
                "reason": f"Failed to close position {pos.ticket}: {result.comment}"
            }

        realised_pnl = pre_profit
        close_px = float(getattr(result, "price", 0.0) or price)
        try:
            deals = mt5.history_deals_get(position=int(pos.ticket))
            if deals:
                closing = [d for d in deals if getattr(d, "entry", -1) in out_entries]
                if closing:
                    realised_pnl = sum(
                        float(getattr(d, "profit", 0.0) or 0.0)
                        + float(getattr(d, "commission", 0.0) or 0.0)
                        + float(getattr(d, "swap", 0.0) or 0.0)
                        for d in closing
                    )
                    close_px = float(getattr(closing[-1], "price", close_px) or close_px)
        except Exception:
            pass

        closed_records.append({
            "ticket": int(pos.ticket),
            "symbol": str(pos.symbol),
            "side": pos_side,
            "volume": float(pos.volume),
            "entryPrice": entry_px,
            "closePrice": close_px,
            "profit": round(float(realised_pnl), 6),
        })

    return {"status": "success", "closed": closed_records}


@app.get("/deals")
def get_closed_deals(days: int = 7, position_id: Optional[int] = None):
    """Returns recent closing deals (SL/TP/manual exits) from MT5 history."""
    if not MT5_AVAILABLE:
        return {"status": "success", "deals": []}

    if not _ensure_mt5():
        return {"status": "success", "deals": []}

    from datetime import datetime, timedelta, timezone
    out_entries = {
        getattr(mt5, "DEAL_ENTRY_OUT", 1),
        getattr(mt5, "DEAL_ENTRY_INOUT", 2),
        getattr(mt5, "DEAL_ENTRY_OUT_BY", 3),
    }
    try:
        if position_id is not None:
            raw_deals = mt5.history_deals_get(position=int(position_id))
        else:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            since = now - timedelta(days=max(1, min(int(days), 90)))
            raw_deals = mt5.history_deals_get(since, now + timedelta(minutes=5))
    except Exception:
        raw_deals = None

    if not raw_deals:
        return {"status": "success", "deals": []}

    deals = []
    for d in raw_deals:
        if getattr(d, "entry", -1) not in out_entries:
            continue
        deals.append({
            "deal": int(getattr(d, "ticket", 0) or 0),
            "order": int(getattr(d, "order", 0) or 0),
            "position_id": int(getattr(d, "position_id", 0) or 0),
            "symbol": str(getattr(d, "symbol", "") or ""),
            "volume": float(getattr(d, "volume", 0.0) or 0.0),
            "price": float(getattr(d, "price", 0.0) or 0.0),
            "profit": float(getattr(d, "profit", 0.0) or 0.0),
            "commission": float(getattr(d, "commission", 0.0) or 0.0),
            "swap": float(getattr(d, "swap", 0.0) or 0.0),
            "time": int(getattr(d, "time", 0) or 0),
        })
    return {"status": "success", "deals": deals}


@app.post("/modify")
def modify_position(payload: ModifyPayload):
    """
    Modifies Stop Loss and Take Profit bounds of active positions.
    """
    if not MT5_AVAILABLE:
        logger.info(f"Mocking modification for symbol: {payload.symbol}")
        return {"status": "success"}

    if not _ensure_mt5():
        return {"status": "failed", "reason": "MT5 terminal not connected."}

    positions = mt5.positions_get(symbol=payload.symbol)
    if not positions:
        raise HTTPException(status_code=404, detail="No active positions found to modify.")

    for pos in positions:
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": pos.symbol,
            "position": pos.ticket,
            "sl": payload.stop_loss,
            "tp": payload.take_profit
        }
        result = mt5.order_send(request)
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            return {
                "status": "failed",
                "reason": f"Failed to modify position SL/TP for ticket {pos.ticket}: {result.comment}"
            }

    return {"status": "success"}


@app.get("/symbols")
def get_symbols():
    """
    Returns the list of symbol names available in the connected MT5 terminal.
    """
    if not MT5_AVAILABLE:
        # Mock mode fallback list of major symbols
        return {
            "status": "success",
            "symbols": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "US30", "SPX500"]
        }
    
    symbols = mt5.symbols_get()
    if symbols is None:
        return {
            "status": "success",
            "symbols": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "US30", "SPX500"]
        }
    
    symbol_names = [s.name for s in symbols]
    return {
        "status": "success",
        "symbols": symbol_names
    }


@app.get("/resolve")
def resolve_mt5_symbol(symbol: str):
    """
    Resolve an arbitrary requested symbol name against the connected account's
    live MT5 symbol list.  Data-driven, not hardcoded to any suffix format.
    """
    return {
        "status": "success",
        "requested": symbol,
        "resolved": resolve_symbol(symbol),
    }


@app.get("/tick")
def get_tick(symbol: str):
    """
    Returns the latest real tick for a symbol from the connected MT5 terminal.
    """
    if not MT5_AVAILABLE:
        return {"status": "error", "message": "MetaTrader5 not available"}

    if not _ensure_mt5():
        return {"status": "error", "message": "MT5 terminal not connected"}

    # Symbols must be added to the Market Watch before ticks are available.
    symbol = resolve_symbol(symbol)
    mt5.symbol_select(symbol, True)

    from datetime import datetime, timezone
    raw = mt5.symbol_info_tick(symbol)
    if raw is None:
        return {"status": "error", "message": f"No tick for {symbol}: {mt5.last_error()}"}

    # Fetch authoritative current M1 bar snapshot directly from MT5 terminal
    bar_info = None
    try:
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, 1)
        if rates is not None and len(rates) > 0:
            r = rates[0]
            vol = float(r["tick_volume"] if "tick_volume" in r.dtype.names else (r["real_volume"] if "real_volume" in r.dtype.names else 0.0))
            bar_info = {
                "time": int(r["time"]),
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": vol
            }
    except Exception as e:
        logger.debug(f"Could not copy current bar for {symbol}: {e}")

    return {
        "status": "success",
        "symbol": symbol,
        "time": int(raw.time),
        "bid": float(raw.bid),
        "ask": float(raw.ask),
        "last": float(raw.last or raw.bid),
        "volume": float(raw.volume or 0.0),
        "bar": bar_info,
        "bar_time": bar_info["time"] if bar_info else None,
        "bar_open": bar_info["open"] if bar_info else None,
        "bar_high": bar_info["high"] if bar_info else None,
        "bar_low": bar_info["low"] if bar_info else None,
        "bar_close": bar_info["close"] if bar_info else None,
        "bar_volume": bar_info["volume"] if bar_info else None,
    }


@app.get("/history")
def get_history(symbol: str, timeframe: str = "1m", count: int = 1000):
    """
    Fetches historical candlestick rates from the connected MT5 terminal or live market data provider.
    """
    if not MT5_AVAILABLE:
        import httpx
        from datetime import datetime, timezone

        sym_map = {
            'EURUSD': 'EURUSD=X',
            'GBPUSD': 'GBPUSD=X',
            'USDJPY': 'USDJPY=X',
            'XAUUSD': 'GC=F',
            'US30': '^DJI',
            'SPX500': '^GSPC',
            'NDQ': '^IXIC'
        }
        tf_map = {
            '1s': ('1m', '1d'),
            '5s': ('1m', '1d'),
            '10s': ('1m', '1d'),
            '15s': ('1m', '1d'),
            '30s': ('1m', '1d'),
            '45s': ('1m', '1d'),
            '1m': ('1m', '5d'),
            '2m': ('2m', '5d'),
            '3m': ('1m', '5d'),
            '5m': ('5m', '5d'),
            '10m': ('5m', '5d'),
            '15m': ('15m', '1mo'),
            '30m': ('30m', '1mo'),
            '45m': ('15m', '1mo'),
            '1H': ('1h', '1mo'),
            '1h': ('1h', '1mo'),
            '2h': ('1h', '2mo'),
            '3h': ('1h', '3mo'),
            '4H': ('60m', '3mo'),
            '4h': ('60m', '3mo'),
            'D': ('1d', '1y'),
            '1D': ('1d', '1y'),
            '1d': ('1d', '1y'),
            '1w': ('1wk', '2y'),
            '1W': ('1wk', '2y'),
            'W': ('1wk', '2y'),
            '1mo': ('1mo', '5y'),
            '1M': ('1mo', '5y'),
            'M': ('1mo', '5y'),
            '3mo': ('1mo', '5y'),
            '6mo': ('1mo', '5y'),
            '12mo': ('1mo', '5y'),
        }
        yf_symbol = sym_map.get(symbol.upper(), f'{symbol.upper()}=X')
        interval, rng = tf_map.get(timeframe, ('1m', '1d'))

        try:
            url = f'https://query1.finance.yahoo.com/v8/finance/chart/{yf_symbol}?interval={interval}&range={rng}'
            r = httpx.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=8.0)
            if r.status_code == 200:
                res = r.json()['chart']['result'][0]
                timestamps = res.get('timestamp', [])
                quote = res['indicators']['quote'][0]
                opens = quote.get('open', [])
                highs = quote.get('high', [])
                lows = quote.get('low', [])
                closes = quote.get('close', [])
                volumes = quote.get('volume', [])

                bars = []
                for i in range(len(timestamps)):
                    o, h, l, c, v = opens[i], highs[i], lows[i], closes[i], volumes[i]
                    if None in (o, h, l, c):
                        continue
                    o_val, h_val, l_val, c_val = float(o), float(h), float(l), float(c)
                    if h_val <= l_val or (h_val == o_val and l_val == o_val):
                        spread = 0.00008 if o_val < 10 else 0.08
                        h_val = max(h_val, max(o_val, c_val) + spread / 2)
                        l_val = min(l_val, min(o_val, c_val) - spread / 2)

                    dt = datetime.fromtimestamp(timestamps[i], tz=timezone.utc)
                    bars.append({
                        "timestamp": dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "open": round(o_val, 5 if o_val < 10 else 2),
                        "high": round(h_val, 5 if h_val < 10 else 2),
                        "low": round(l_val, 5 if l_val < 10 else 2),
                        "close": round(c_val, 5 if c_val < 10 else 2),
                        "volume": int(v or 100)
                    })
                if bars:
                    return {
                        "status": "success",
                        "symbol": symbol,
                        "bars": bars[-count:]
                    }
        except Exception as err:
            logger.warning(f"Live market fetch failed for {symbol}: {err}")

        # No synthetic fallback — return error so callers know data is unavailable
        raise HTTPException(status_code=503, detail=f"MT5 terminal unavailable for {symbol}. Start MT5 or use local Parquet store.")

    # Map timeframe string to MT5 timeframe constants
    tf_map = {
        "1m": getattr(mt5, "TIMEFRAME_M1", 1),
        "2m": getattr(mt5, "TIMEFRAME_M2", getattr(mt5, "TIMEFRAME_M1", 1)),
        "3m": getattr(mt5, "TIMEFRAME_M3", getattr(mt5, "TIMEFRAME_M1", 1)),
        "4m": getattr(mt5, "TIMEFRAME_M4", getattr(mt5, "TIMEFRAME_M1", 1)),
        "5m": getattr(mt5, "TIMEFRAME_M5", 5),
        "6m": getattr(mt5, "TIMEFRAME_M6", getattr(mt5, "TIMEFRAME_M5", 5)),
        "10m": getattr(mt5, "TIMEFRAME_M10", getattr(mt5, "TIMEFRAME_M5", 5)),
        "12m": getattr(mt5, "TIMEFRAME_M12", getattr(mt5, "TIMEFRAME_M5", 5)),
        "15m": getattr(mt5, "TIMEFRAME_M15", 15),
        "20m": getattr(mt5, "TIMEFRAME_M20", getattr(mt5, "TIMEFRAME_M15", 15)),
        "30m": getattr(mt5, "TIMEFRAME_M30", getattr(mt5, "TIMEFRAME_M15", 15)),
        "1h": getattr(mt5, "TIMEFRAME_H1", 16385),
        "1H": getattr(mt5, "TIMEFRAME_H1", 16385),
        "2h": getattr(mt5, "TIMEFRAME_H2", getattr(mt5, "TIMEFRAME_H1", 16385)),
        "3h": getattr(mt5, "TIMEFRAME_H3", getattr(mt5, "TIMEFRAME_H1", 16385)),
        "4h": getattr(mt5, "TIMEFRAME_H4", 16388),
        "4H": getattr(mt5, "TIMEFRAME_H4", 16388),
        "6h": getattr(mt5, "TIMEFRAME_H6", getattr(mt5, "TIMEFRAME_H4", 16388)),
        "8h": getattr(mt5, "TIMEFRAME_H8", getattr(mt5, "TIMEFRAME_H4", 16388)),
        "12h": getattr(mt5, "TIMEFRAME_H12", getattr(mt5, "TIMEFRAME_H4", 16388)),
        "D": getattr(mt5, "TIMEFRAME_D1", 16408),
        "1D": getattr(mt5, "TIMEFRAME_D1", 16408),
        "1d": getattr(mt5, "TIMEFRAME_D1", 16408),
        "1w": getattr(mt5, "TIMEFRAME_W1", 32769),
        "1W": getattr(mt5, "TIMEFRAME_W1", 32769),
        "W": getattr(mt5, "TIMEFRAME_W1", 32769),
        "1mo": getattr(mt5, "TIMEFRAME_MN1", 49153),
        "1M": getattr(mt5, "TIMEFRAME_MN1", 49153),
        "M": getattr(mt5, "TIMEFRAME_MN1", 49153),
    }
    
    mt5_tf = tf_map.get(timeframe, getattr(mt5, "TIMEFRAME_M1", 1))

    # Ensure the symbol is in the Market Watch so copy_rates succeeds.
    symbol = resolve_symbol(symbol)
    mt5.symbol_select(symbol, True)

    rates = mt5.copy_rates_from_pos(symbol, mt5_tf, 0, count)
    if rates is None or len(rates) == 0:
        raise HTTPException(status_code=404, detail=f"Failed to copy historical rates for {symbol} from MT5 terminal.")

    from datetime import datetime, timezone
    bars = []
    for r in rates:
        dt = datetime.fromtimestamp(r['time'], tz=timezone.utc)
        bars.append({
            "timestamp": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "open": float(r['open']),
            "high": float(r['high']),
            "low": float(r['low']),
            "close": float(r['close']),
            "volume": int(r['tick_volume'])
        })

    return {
        "status": "success",
        "symbol": symbol,
        "bars": bars
    }
