"""
Bridge — MetaTrader 5 REST Bridge Server
Runs inside the Wine container or Windows environment to bridge HTTP requests to the MT5 Client Terminal.
"""
import os
import sys
import logging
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    if MT5_AVAILABLE:
        # Initialize connection to MT5 terminal
        if not mt5.initialize():
            logger.error(f"MT5 terminal initialization failed: {mt5.last_error()}")
        else:
            logger.info("Connected to MT5 terminal successfully.")
    yield
    if MT5_AVAILABLE:
        mt5.shutdown()
        logger.info("Disconnected from MT5 terminal.")


app = FastAPI(title="TrustLedger MT5 REST Bridge", version="1.0.0", lifespan=lifespan)


# --- Schemas ---
class ConnectPayload(BaseModel):
    account: str
    password: str
    server: str


class OrderPayload(BaseModel):
    account_id: str
    symbol: str
    side: str  # BUY | SELL
    volume: float
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None


class ClosePayload(BaseModel):
    account_id: str
    symbol: str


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

    # Try logging in
    if not mt5.initialize():
        raise HTTPException(status_code=500, detail=f"MT5 terminal initialization failed: {mt5.last_error()}")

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

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": payload.symbol,
        "volume": payload.volume,
        "type": order_type,
        "price": mt5.symbol_info_tick(payload.symbol).ask if order_type == mt5.ORDER_TYPE_BUY else mt5.symbol_info_tick(payload.symbol).bid,
        "deviation": 20,
        "magic": 222007,
        "comment": "TrustLedger Execution Gate",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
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

    return {
        "status": "success",
        "ticket": result.order,
        "symbol": payload.symbol,
        "volume": payload.volume
    }


@app.post("/close")
def close_position(payload: ClosePayload):
    """
    Closes open positions on a given symbol.
    """
    if not MT5_AVAILABLE:
        logger.info(f"Mocking position close for symbol: {payload.symbol}")
        return {"status": "success"}

    positions = mt5.positions_get(symbol=payload.symbol)
    if not positions:
        return {"status": "success", "message": "No open positions found to close."}

    for pos in positions:
        # Send opposite order to close out the position deal
        close_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        price = mt5.symbol_info_tick(payload.symbol).bid if close_type == mt5.ORDER_TYPE_SELL else mt5.symbol_info_tick(payload.symbol).ask
        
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
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        result = mt5.order_send(request)
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            return {
                "status": "failed",
                "reason": f"Failed to close position {pos.ticket}: {result.comment}"
            }

    return {"status": "success"}


@app.post("/modify")
def modify_position(payload: ModifyPayload):
    """
    Modifies Stop Loss and Take Profit bounds of active positions.
    """
    if not MT5_AVAILABLE:
        logger.info(f"Mocking modification for symbol: {payload.symbol}")
        return {"status": "success"}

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
            '1m': ('1m', '5d'),
            '5m': ('5m', '5d'),
            '15m': ('15m', '1mo'),
            '1H': ('1h', '1mo'),
            '1h': ('1h', '1mo'),
            '4H': ('60m', '3mo'),
            '4h': ('60m', '3mo'),
            'D': ('1d', '1y'),
            '1d': ('1d', '1y')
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
                    dt = datetime.fromtimestamp(timestamps[i], tz=timezone.utc)
                    bars.append({
                        "timestamp": dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "open": round(float(o), 5 if o < 10 else 2),
                        "high": round(float(h), 5 if h < 10 else 2),
                        "low": round(float(l), 5 if l < 10 else 2),
                        "close": round(float(c), 5 if c < 10 else 2),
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

        # Emergency fallback if internet is completely offline
        import random
        from datetime import timedelta
        bars = []
        base_price = 1.0850
        step = 0.0001
        now = datetime.now(timezone.utc)
        for i in range(count):
            bar_time = now - timedelta(minutes=(count - i))
            open_p = base_price
            close_p = base_price + (random.random() - 0.5) * 2 * step
            high_p = max(open_p, close_p) + random.random() * step
            low_p = min(open_p, close_p) - random.random() * step
            bars.append({
                "timestamp": bar_time.strftime("%Y-%m-%d %H:%M:%S"),
                "open": round(open_p, 5),
                "high": round(high_p, 5),
                "low": round(low_p, 5),
                "close": round(close_p, 5),
                "volume": 100
            })
            base_price = close_p
        return {"status": "success", "symbol": symbol, "bars": bars}

    # Map timeframe string to MT5 timeframe constants
    tf_map = {
        "1m": mt5.TIMEFRAME_M1,
        "5m": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15,
        "1H": mt5.TIMEFRAME_H1,
        "4H": mt5.TIMEFRAME_H4,
        "D": mt5.TIMEFRAME_D1,
        "1d": mt5.TIMEFRAME_D1,
    }
    
    mt5_tf = tf_map.get(timeframe, mt5.TIMEFRAME_M1)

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
