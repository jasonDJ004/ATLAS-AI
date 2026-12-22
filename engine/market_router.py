"""Unified multi-provider market data router with failover and SQLite TTL caching.

Strictly public exchange-qualified tickers only. Never sends private holdings, cash,
watchlists, or credentials to external endpoints.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import os
import re
import sqlite3
from typing import Any, Callable
import urllib.parse
import urllib.request

from .data_provider import IST, settings
from .storage import ROOT, checked, private_dir

DEFAULT_CACHE_DB = ROOT / "data/cache/market_router.sqlite"
_SYMBOL_RE = re.compile(r"^(?:(NSE|BSE):)?([A-Z0-9][A-Z0-9.&_-]{0,17})$")
_TF_MAP = {
    "1D": ("1d", "5m", "5min"),
    "5D": ("5d", "15m", "15min"),
    "1M": ("1mo", "1d", "1day"),
    "6M": ("6mo", "1d", "1day"),
    "1Y": ("1y", "1d", "1day"),
    "3Y": ("3y", "1wk", "1week"),
    "5Y": ("5y", "1wk", "1week"),
}


def normalize_symbol(symbol: str) -> tuple[str, str]:
    """Return `(exchange, bare_symbol)` or raise ValueError."""
    raw = str(symbol).strip().upper()
    m = _SYMBOL_RE.fullmatch(raw)
    if not m:
        raise ValueError(f"Invalid exchange symbol: {symbol!r}")
    return (m.group(1) or "NSE", m.group(2))


def _init_cache(db_path):
    p = checked(db_path, ROOT) if str(db_path).startswith(str(ROOT)) else db_path
    if not p.parent.exists():
        private_dir(p.parent)
    with closing(sqlite3.connect(p)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ohlcv_cache (
                cache_key TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )
            """
        )
        conn.commit()
    return p


def _cache_get(db_path, key: str, ttl_seconds: int) -> dict[str, Any] | None:
    if not db_path.exists():
        return None
    with closing(sqlite3.connect(db_path)) as conn:
        row = conn.execute(
            "SELECT provider, fetched_at, payload FROM ohlcv_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
    if not row:
        return None
    provider, fetched_at, raw = row
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(fetched_at)).total_seconds()
    except ValueError:
        return None
    if 0 <= age <= ttl_seconds:
        data = json.loads(raw)
        data["cached"] = True
        data["cache_age_s"] = round(age, 1)
        data["provider"] = provider
        return data
    return None


def _cache_put(db_path, key: str, provider: str, payload: dict[str, Any]) -> None:
    _init_cache(db_path)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            "REPLACE INTO ohlcv_cache (cache_key, provider, fetched_at, payload) VALUES (?, ?, ?, ?)",
            (key, provider, datetime.now(timezone.utc).isoformat(), json.dumps(payload)),
        )
        conn.commit()


def _fetch_twelvedata(exchange: str, bare: str, tf: str) -> dict[str, Any]:
    api_key = os.getenv("TWELVEDATA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("TWELVEDATA_API_KEY not configured")
    _, _, td_iv = _TF_MAP[tf]
    out_size = {"1D": 78, "5D": 125, "1M": 22, "6M": 130, "1Y": 252, "3Y": 156, "5Y": 260}[tf]
    params = urllib.parse.urlencode(
        {"symbol": bare, "exchange": exchange, "interval": td_iv, "outputsize": out_size, "apikey": api_key}
    )
    url = f"https://api.twelvedata.com/time_series?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "ATLAS-AI/2.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("status") != "ok" or not data.get("values"):
        raise RuntimeError(data.get("message") or "Twelve Data empty response")
    intraday = tf in ("1D", "5D")
    bars = []
    for row in reversed(data["values"]):
        try:
            o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
            v = float(row.get("volume") or 0.0)
            if min(o, h, l, c) <= 0:
                continue
            dt_str = row["datetime"]
            if intraday:
                dt = datetime.fromisoformat(dt_str).replace(tzinfo=IST)
                t_key = int(dt.timestamp())
            else:
                t_key = dt_str[:10]
            bars.append({"time": t_key, "open": o, "high": h, "low": l, "close": c, "volume": v})
        except (KeyError, ValueError, TypeError):
            continue
    if not bars:
        raise RuntimeError("Twelve Data returned zero valid bars")
    return {
        "symbol": f"{exchange}:{bare}",
        "timeframe": tf,
        "provider": "twelvedata",
        "verified": False,
        "delayed": True,
        "observed_at": str(data["values"][0].get("datetime") or ""),
        "current_price": bars[-1]["close"],
        "bars": bars,
    }


def _fetch_yahoo(exchange: str, bare: str, tf: str) -> dict[str, Any]:
    suffix = ".BO" if exchange == "BSE" else ".NS"
    rng, iv, _ = _TF_MAP[tf]
    ticker = urllib.parse.quote(f"{bare}{suffix}", safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range={rng}&interval={iv}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    result = (raw.get("chart") or {}).get("result") or []
    if not result:
        raise RuntimeError("Yahoo Finance returned empty result")
    res = result[0]
    ts = res.get("timestamp") or []
    q = (res.get("indicators") or {}).get("quote", [{}])[0]
    intraday = tf in ("1D", "5D")
    bars = []
    for i, t in enumerate(ts):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        v = q.get("volume", [0] * len(ts))[i] or 0
        if None in (o, h, l, c) or min(o, h, l, c) <= 0:
            continue
        t_key = int(t) if intraday else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
        bars.append({"time": t_key, "open": float(o), "high": float(h), "low": float(l), "close": float(c), "volume": float(v)})
    if not bars:
        raise RuntimeError("Yahoo Finance returned zero valid bars")
    meta = res.get("meta") or {}
    mkt_time = meta.get("regularMarketTime")
    observed = (
        datetime.fromtimestamp(mkt_time, IST).isoformat()
        if isinstance(mkt_time, (int, float))
        else ""
    )
    return {
        "symbol": f"{exchange}:{bare}",
        "timeframe": tf,
        "provider": "yahoo_public",
        "verified": False,
        "delayed": True,
        "observed_at": observed,
        "current_price": float(meta.get("regularMarketPrice") or bars[-1]["close"]),
        "bars": bars,
    }


def _fetch_local_sqlite(exchange: str, bare: str, tf: str) -> dict[str, Any]:
    if exchange != "NSE" or tf in ("1D", "5D"):
        raise RuntimeError("Local NSE SQLite archive serves daily historical NSE bars only")
    from .market_data import DB as NSE_DB

    if not NSE_DB.exists():
        raise RuntimeError("Local NSE SQLite archive not found")
    limit = {"1M": 22, "6M": 130, "1Y": 252, "3Y": 756, "5Y": 1260}[tf]
    with closing(sqlite3.connect(NSE_DB)) as conn:
        rows = conn.execute(
            "SELECT day, open, high, low, close, volume FROM prices WHERE symbol = ? ORDER BY day DESC LIMIT ?",
            (f"{exchange}:{bare}", limit),
        ).fetchall()
    if not rows:
        raise RuntimeError(f"No archived bars for {bare} in nse.sqlite")
    bars = [
        {"time": d, "open": float(o), "high": float(h), "low": float(l), "close": float(c), "volume": float(v)}
        for d, o, h, l, c, v in reversed(rows)
    ]
    return {
        "symbol": f"{exchange}:{bare}",
        "timeframe": tf,
        "provider": "local_nse_sqlite",
        "verified": False,
        "delayed": True,
        "observed_at": bars[-1]["time"],
        "current_price": bars[-1]["close"],
        "bars": bars,
    }


def fetch_ohlcv(
    symbol: str,
    timeframe: str = "1Y",
    *,
    providers: list[tuple[str, Callable[[str, str, str], dict[str, Any]]]] | None = None,
    cache_db=DEFAULT_CACHE_DB,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch OHLCV with ordered provider failover and TTL caching.

    Returns dict with `provider`, `bars`, `current_price`, `observed_at`, `verified`,
    `delayed`, `cached`, and `errors` (list of skipped upstream failures).
    """
    exchange, bare = normalize_symbol(symbol)
    tf = timeframe.upper()
    if tf not in _TF_MAP:
        raise ValueError(f"Unsupported timeframe: {timeframe!r}")

    ttl_min = settings["ttl_minutes"]["quote" if tf in ("1D", "5D") else "history"]
    cache_key = f"{exchange}:{bare}:{tf}"
    if use_cache and providers is None:
        cached = _cache_get(cache_db, cache_key, ttl_min * 60)
        if cached is not None:
            cached.setdefault("errors", [])
            return cached

    chain = providers or [
        ("twelvedata", _fetch_twelvedata),
        ("yahoo_public", _fetch_yahoo),
        ("local_nse_sqlite", _fetch_local_sqlite),
    ]
    errors = []
    for name, fn in chain:
        try:
            payload = fn(exchange, bare, tf)
            if payload and payload.get("bars"):
                payload["errors"] = errors
                payload["cached"] = False
                if use_cache and providers is None:
                    _cache_put(cache_db, cache_key, name, payload)
                return payload
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    raise RuntimeError(f"All providers failed for {exchange}:{bare} ({tf}): {'; '.join(errors)}")
