"""
Durable Live Risk Ledger & Warm-Up Persistence Store.

Persists the live operational state needed for Layer 3/4 predictive risk &
sizing (`OnlineBayesMeta`, `WalkForwardIsotonicSizer`, and `MechanismChain`
channels) to survive API server restarts without resetting to cold start:

  1. `live_channels.json`       — registered (symbol, timeframe) channels
  2. `live_open_positions.json` — open live orders with exact ENTRY-bar
                                  `meta_features`, `epistemic_u`, and `risk_ucb`
                                  captured at order placement time
  3. `live_outcomes.jsonl`      — append-only settled trade outcomes keyed by
                                  `(trade_key, scope_key)` for idempotent,
                                  strictly causal chronological replay on restart

When `state_dir` is None, operates purely in-memory (ideal for isolated tests).
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger("live_risk_store")

DEFAULT_MAX_OUTCOMES_PER_SCOPE = 4000


def canonical_symbol(symbol: object) -> str:
    """Normalize broker/UI variants ('EUR_USD', 'EUR/USD', 'EURUSD.m') -> 'EURUSD'."""
    s = str(symbol or "").strip().upper()
    s = s.replace("_", "").replace("/", "")
    for sep in (".", "-", " "):
        if sep in s:
            s = s.split(sep)[0]
    return s


def canonical_timeframe(timeframe: object) -> str:
    """Normalize timeframe strings ('1h' -> '1H', '1m' -> '1m', 'd' -> '1D')."""
    t = str(timeframe or "1m").strip()
    low = t.lower()
    if low in ("1h", "h1"):
        return "1H"
    if low in ("2h", "h2"):
        return "2H"
    if low in ("3h", "h3"):
        return "3H"
    if low in ("4h", "h4"):
        return "4H"
    if low in ("6h", "h6"):
        return "6H"
    if low in ("8h", "h8"):
        return "8H"
    if low in ("12h", "h12"):
        return "12H"
    if low in ("d", "1d", "d1"):
        return "1D"
    if low in ("w", "1w", "w1"):
        return "1W"
    if low in ("mo", "1mo", "mn1"):
        return "1M"
    return low


def scope_key(symbol: object, timeframe: object) -> str:
    return f"{canonical_symbol(symbol)}|{canonical_timeframe(timeframe)}"


def make_trade_key(account_id: object, symbol: object, ticket: object) -> str:
    acc = str(account_id or "acc_1").strip() or "acc_1"
    csym = canonical_symbol(symbol)
    tkt = str(ticket)
    return f"{acc}|{csym}|{tkt}"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: str, payload: object) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, separators=(",", ":"))
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _append_jsonl(path: str, records: Sequence[Dict]) -> None:
    if not records:
        return
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass


def _parse_iso_epoch(ts: object) -> float:
    if isinstance(ts, (int, float)):
        return float(ts)
    s = str(ts or "").strip()
    if not s:
        return 0.0
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.fromisoformat(s.replace(" ", "T"))
        except ValueError:
            return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


class LiveRiskStore:
    """Thread-safe durable persistence for channels, open entry contexts, and settled outcomes."""

    def __init__(
        self,
        state_dir: Optional[str] = None,
        max_outcomes_per_scope: int = DEFAULT_MAX_OUTCOMES_PER_SCOPE,
    ) -> None:
        self.state_dir = os.path.abspath(state_dir) if state_dir else None
        self.max_outcomes_per_scope = max(100, int(max_outcomes_per_scope))
        self._lock = threading.RLock()

        self._channels_path = (
            os.path.join(self.state_dir, "live_channels.json")
            if self.state_dir else None
        )
        self._open_path = (
            os.path.join(self.state_dir, "live_open_positions.json")
            if self.state_dir else None
        )
        self._outcomes_path = (
            os.path.join(self.state_dir, "live_outcomes.jsonl")
            if self.state_dir else None
        )

        self._channels: List[Dict] = []
        self._open_positions: Dict[str, Dict] = {}
        self._outcomes_by_scope: Dict[str, List[Dict]] = {}
        self._settled_keys: Set[Tuple[str, str]] = set()
        self._seq_counter: int = 0
        self._next_sim_ticket: int = 998800

        if self.state_dir:
            os.makedirs(self.state_dir, exist_ok=True)
            self._load_from_disk()

    # ------------------------------------------------------------------
    # Boot load
    # ------------------------------------------------------------------
    def _load_from_disk(self) -> None:
        with self._lock:
            # 1. Channels
            if self._channels_path and os.path.exists(self._channels_path):
                try:
                    with open(self._channels_path, "r", encoding="utf-8") as f:
                        raw = json.load(f)
                    if isinstance(raw, list):
                        self._channels = [
                            dict(c) for c in raw
                            if isinstance(c, dict) and c.get("symbol")
                        ]
                except Exception as exc:
                    logger.warning("Failed loading live_channels.json: %s", exc)

            # 2. Open positions (preserving entry-bar features across restart)
            if self._open_path and os.path.exists(self._open_path):
                try:
                    with open(self._open_path, "r", encoding="utf-8") as f:
                        raw = json.load(f)
                    if isinstance(raw, dict):
                        for k, v in raw.items():
                            if isinstance(v, dict):
                                self._open_positions[str(k)] = dict(v)
                                try:
                                    tkt = int(v.get("ticket") or 0)
                                    if tkt >= self._next_sim_ticket and tkt < 1_000_000:
                                        self._next_sim_ticket = tkt + 1
                                except (TypeError, ValueError):
                                    pass
                except Exception as exc:
                    logger.warning("Failed loading live_open_positions.json: %s", exc)

            # 3. Settled outcomes JSONL (resilient to trailing corrupt lines)
            if self._outcomes_path and os.path.exists(self._outcomes_path):
                loaded: List[Dict] = []
                try:
                    with open(self._outcomes_path, "r", encoding="utf-8") as f:
                        for lineno, line in enumerate(f, start=1):
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                rec = json.loads(line)
                            except ValueError as exc:
                                logger.warning(
                                    "Skipping malformed live_outcomes line %d: %s",
                                    lineno, exc,
                                )
                                continue
                            if isinstance(rec, dict):
                                loaded.append(rec)
                except Exception as exc:
                    logger.warning("Failed reading live_outcomes.jsonl: %s", exc)

                for rec in loaded:
                    tkey = str(rec.get("trade_key") or "")
                    skey = str(rec.get("scope_key") or scope_key(
                        rec.get("canon_symbol") or rec.get("symbol"),
                        rec.get("canon_timeframe") or rec.get("timeframe"),
                    ))
                    if not tkey or (tkey, skey) in self._settled_keys:
                        continue
                    self._settled_keys.add((tkey, skey))
                    seq = int(rec.get("seq") or (self._seq_counter + 1))
                    if seq >= self._seq_counter:
                        self._seq_counter = seq
                    self._outcomes_by_scope.setdefault(skey, []).append(rec)

                for skey, recs in self._outcomes_by_scope.items():
                    recs.sort(key=lambda r: (
                        _parse_iso_epoch(r.get("closed_ts")),
                        _parse_iso_epoch(r.get("opened_ts")),
                        int(r.get("seq") or 0),
                    ))
                    if len(recs) > self.max_outcomes_per_scope:
                        self._outcomes_by_scope[skey] = recs[-self.max_outcomes_per_scope:]

    # ------------------------------------------------------------------
    # Channel registry persistence
    # ------------------------------------------------------------------
    def list_channels(self) -> List[Dict]:
        with self._lock:
            return [dict(c) for c in self._channels]

    def save_channel(self, symbol: str, timeframe: str) -> None:
        with self._lock:
            skey = scope_key(symbol, timeframe)
            updated = False
            for c in self._channels:
                if scope_key(c.get("symbol"), c.get("timeframe")) == skey:
                    c["symbol"] = str(symbol)
                    c["timeframe"] = str(timeframe)
                    updated = True
                    break
            if not updated:
                self._channels.append({
                    "symbol": str(symbol),
                    "timeframe": str(timeframe),
                    "registered_at": _utc_now_iso(),
                })
            if self._channels_path:
                try:
                    _atomic_write_json(self._channels_path, self._channels)
                except Exception as exc:
                    logger.warning("Failed persisting live_channels.json: %s", exc)

    def remove_channel(self, symbol: str, timeframe: str) -> None:
        with self._lock:
            skey = scope_key(symbol, timeframe)
            before = len(self._channels)
            self._channels = [
                c for c in self._channels
                if scope_key(c.get("symbol"), c.get("timeframe")) != skey
            ]
            if len(self._channels) != before and self._channels_path:
                try:
                    _atomic_write_json(self._channels_path, self._channels)
                except Exception as exc:
                    logger.warning("Failed updating live_channels.json: %s", exc)

    # ------------------------------------------------------------------
    # Simulated ticket allocation (collision-free across closes/restarts)
    # ------------------------------------------------------------------
    def next_sim_ticket(self, existing_tickets: Optional[Sequence[int]] = None) -> int:
        with self._lock:
            floor = self._next_sim_ticket
            for t in (existing_tickets or ()):
                try:
                    ti = int(t)
                    if ti < 1_000_000 and ti >= floor:
                        floor = ti + 1
                except (TypeError, ValueError):
                    pass
            for rec in self._open_positions.values():
                try:
                    ti = int(rec.get("ticket") or 0)
                    if ti < 1_000_000 and ti >= floor:
                        floor = ti + 1
                except (TypeError, ValueError):
                    pass
            self._next_sim_ticket = floor + 1
            return floor

    # ------------------------------------------------------------------
    # Open positions + entry-bar context persistence
    # ------------------------------------------------------------------
    def _flush_open(self) -> None:
        if self._open_path:
            try:
                _atomic_write_json(self._open_path, self._open_positions)
            except Exception as exc:
                logger.warning("Failed persisting live_open_positions.json: %s", exc)

    def record_open(
        self,
        account_id: str,
        symbol: str,
        side: str,
        volume: float,
        ticket: int,
        entry_price: Optional[float] = None,
        execution_source: str = "simulation",
        contexts: Optional[Dict[str, Dict]] = None,
        opened_ts: Optional[str] = None,
    ) -> Dict:
        with self._lock:
            self._seq_counter += 1
            tkey = make_trade_key(account_id, symbol, ticket)
            rec = {
                "trade_key": tkey,
                "account_id": str(account_id or "acc_1"),
                "ticket": int(ticket),
                "symbol": str(symbol),
                "canon_symbol": canonical_symbol(symbol),
                "side": str(side or "BUY").upper(),
                "volume": float(volume),
                "entry_price": float(entry_price) if entry_price is not None else None,
                "execution_source": str(execution_source or "simulation"),
                "opened_ts": str(opened_ts or _utc_now_iso()),
                "opened_seq": self._seq_counter,
                "last_known_pnl": None,
                "missing_polls": 0,
                "contexts": {k: dict(v) for k, v in (contexts or {}).items()},
            }
            self._open_positions[tkey] = rec
            self._flush_open()
            return dict(rec)

    def list_open(
        self,
        account_id: Optional[str] = None,
        symbol: Optional[str] = None,
        ticket: Optional[int] = None,
        execution_source: Optional[str] = None,
    ) -> List[Dict]:
        with self._lock:
            csym = canonical_symbol(symbol) if symbol else None
            out: List[Dict] = []
            for rec in self._open_positions.values():
                if account_id is not None and rec.get("account_id") != str(account_id):
                    # When ticket is explicitly supplied, allow matching even if
                    # UI vs broker agent differed in account_id label.
                    if ticket is None:
                        continue
                if csym is not None and rec.get("canon_symbol") != csym:
                    continue
                if ticket is not None and int(rec.get("ticket", -1)) != int(ticket):
                    continue
                if execution_source is not None and rec.get("execution_source") != execution_source:
                    continue
                out.append(dict(rec))
            return out

    def update_open_observation(
        self,
        trade_key: str,
        entry_price: Optional[float] = None,
        floating_pnl: Optional[float] = None,
        missing_polls: Optional[int] = None,
    ) -> None:
        with self._lock:
            rec = self._open_positions.get(trade_key)
            if rec is None:
                return
            changed = False
            if entry_price is not None and float(entry_price) > 0.0:
                if not rec.get("entry_price"):
                    rec["entry_price"] = float(entry_price)
                    changed = True
            if floating_pnl is not None:
                rec["last_known_pnl"] = float(floating_pnl)
                changed = True
            if missing_polls is not None and int(rec.get("missing_polls", 0)) != int(missing_polls):
                rec["missing_polls"] = int(missing_polls)
                changed = True
            if changed:
                self._flush_open()

    def close_position_record(
        self,
        trade_key: str,
        pnl: Optional[float] = None,
        exit_price: Optional[float] = None,
        close_source: str = "api_close",
        closed_ts: Optional[str] = None,
    ) -> List[Dict]:
        """Pop an open position, resolve its signed PnL, and persist one settled
        outcome per captured entry context. Idempotent across restarts/retries."""
        with self._lock:
            pos = self._open_positions.pop(trade_key, None)
            if pos is None:
                return []
            self._flush_open()

            resolved_pnl = pnl
            if resolved_pnl is None:
                ep = pos.get("entry_price")
                if ep is not None and float(ep) > 0.0 and exit_price is not None and float(exit_price) > 0.0:
                    side_sign = 1.0 if str(pos.get("side", "BUY")).upper() == "BUY" else -1.0
                    resolved_pnl = (float(exit_price) - float(ep)) * side_sign * float(pos.get("volume") or 1.0)
                elif pos.get("last_known_pnl") is not None:
                    resolved_pnl = float(pos["last_known_pnl"])

            if resolved_pnl is None:
                return []

            loss_flag = bool(float(resolved_pnl) <= 0.0)
            close_time = str(closed_ts or _utc_now_iso())
            contexts = pos.get("contexts") or {}
            new_records: List[Dict] = []

            for ctx_key, ctx in contexts.items():
                if (trade_key, ctx_key) in self._settled_keys:
                    continue
                u_val = ctx.get("epistemic_u")
                feats = ctx.get("meta_features")
                r_ucb = ctx.get("risk_ucb")
                if u_val is None and feats is None and r_ucb is None:
                    continue
                self._seq_counter += 1
                rec = {
                    "seq": self._seq_counter,
                    "trade_key": trade_key,
                    "scope_key": ctx_key,
                    "account_id": pos.get("account_id"),
                    "ticket": pos.get("ticket"),
                    "symbol": ctx.get("symbol") or pos.get("symbol"),
                    "canon_symbol": ctx.get("canon_symbol") or pos.get("canon_symbol"),
                    "timeframe": ctx.get("timeframe"),
                    "canon_timeframe": ctx.get("canon_timeframe"),
                    "side": pos.get("side"),
                    "volume": pos.get("volume"),
                    "entry_price": pos.get("entry_price"),
                    "exit_price": float(exit_price) if exit_price is not None else None,
                    "pnl": round(float(resolved_pnl), 6),
                    "loss": loss_flag,
                    "epistemic_u": float(u_val) if u_val is not None else None,
                    "meta_features": [float(x) for x in feats] if feats is not None else None,
                    "risk_ucb": float(r_ucb) if r_ucb is not None else None,
                    "regime": ctx.get("regime"),
                    "bar_timestamp": ctx.get("bar_timestamp"),
                    "opened_ts": pos.get("opened_ts"),
                    "closed_ts": close_time,
                    "close_source": close_source,
                }
                self._settled_keys.add((trade_key, ctx_key))
                bucket = self._outcomes_by_scope.setdefault(ctx_key, [])
                bucket.append(rec)
                if len(bucket) > self.max_outcomes_per_scope:
                    del bucket[:-self.max_outcomes_per_scope]
                new_records.append(rec)

            if new_records and self._outcomes_path:
                try:
                    _append_jsonl(self._outcomes_path, new_records)
                except Exception as exc:
                    logger.warning("Failed appending live_outcomes.jsonl: %s", exc)
            return [dict(r) for r in new_records]

    # ------------------------------------------------------------------
    # Replay / inspection queries
    # ------------------------------------------------------------------
    def outcomes_for(self, symbol: str, timeframe: str) -> List[Dict]:
        with self._lock:
            skey = scope_key(symbol, timeframe)
            return [dict(r) for r in self._outcomes_by_scope.get(skey, [])]

    def summary(self) -> Dict:
        with self._lock:
            return {
                "state_dir": self.state_dir,
                "channels": [dict(c) for c in self._channels],
                "open_positions": len(self._open_positions),
                "open_tickets": [
                    {
                        "trade_key": k,
                        "symbol": v.get("symbol"),
                        "ticket": v.get("ticket"),
                        "side": v.get("side"),
                        "execution_source": v.get("execution_source"),
                        "contexts": list((v.get("contexts") or {}).keys()),
                    }
                    for k, v in self._open_positions.items()
                ],
                "outcomes_by_scope": {
                    skey: len(recs) for skey, recs in self._outcomes_by_scope.items()
                },
                "total_outcomes": sum(len(v) for v in self._outcomes_by_scope.values()),
            }
