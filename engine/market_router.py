"""Unified multi-provider market data router with failover and SQLite TTL caching.

Strictly public exchange-qualified tickers only. Never sends private holdings, cash,
watchlists, or credentials to external endpoints.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import math
import os
import re
import sqlite3
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from .data_provider import IST, settings
from .storage import ROOT, checked, private_dir

DEFAULT_CACHE_DB = ROOT / "data/cache/market_router.sqlite"
_SYMBOL_RE = re.compile(r"^(?:(NSE|BSE):)?([A-Z0-9][A-Z0-9.&_-]{0,17})$")
_SECRET_ENV_VARS = ("TWELVEDATA_API_KEY", "FINNHUB_API_KEY", "ALPHAVANTAGE_API_KEY")
_TF_MAP = {
    "1D": ("1d", "5m", "5min"),
    "5D": ("5d", "15m", "15min"),
    "1M": ("1mo", "1d", "1day"),
    "6M": ("6mo", "1d", "1day"),
    "1Y": ("1y", "1d", "1day"),
    "3Y": ("3y", "1wk", "1week"),
    "5Y": ("5y", "1wk", "1week"),
}
_FINNHUB_TF_MAP = {
    "1D": ("5", 4),
    "5D": ("15", 8),
    "1M": ("D", 35),
    "6M": ("D", 185),
    "1Y": ("D", 370),
    "3Y": ("W", 3 * 366),
    "5Y": ("W", 5 * 366),
}
_AV_LIMIT_MAP = {"1M": 22, "6M": 130, "1Y": 252, "3Y": 156, "5Y": 260}


def _redact_secrets(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Mask any configured API key values if an upstream message echoes them."""
    out = str(text)
    candidates = [*(os.getenv(k, "").strip() for k in _SECRET_ENV_VARS), *extra_secrets]
    for secret in candidates:
        if secret and secret in out:
            out = out.replace(secret, "***")
    return out


def _http_get_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 12,
    provider: str = "upstream",
    secret: str = "",
) -> Any:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "ATLAS-AI/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise RuntimeError(f"{provider} HTTP 403: forbidden or unavailable on plan") from None
        if exc.code == 429:
            raise RuntimeError(f"{provider} HTTP 429: rate limited") from None
        raise RuntimeError(f"{provider} HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(
            _redact_secrets(f"{provider} network error: {exc.reason}", (secret,))
        ) from None


def _to_float_or_none(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _epoch_to_ist_iso(value: Any) -> str:
    num = _to_float_or_none(value)
    if num is None or num <= 0:
        return ""
    try:
        return datetime.fromtimestamp(num, IST).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def _parse_dt_to_ist_iso(dt_str: Any) -> str:
    raw = str(dt_str or "").strip()
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    else:
        dt = dt.astimezone(IST)
    return dt.isoformat()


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
    data = _http_get_json(url, provider="Twelve Data", secret=api_key)
    if data.get("status") != "ok" or not data.get("values"):
        raise RuntimeError(_redact_secrets(data.get("message") or "Twelve Data empty response", (api_key,)))
    intraday = tf in ("1D", "5D")
    bars = []
    for row in reversed(data["values"]):
        try:
            o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
            v = float(row.get("volume") or 0.0)
            if not all(math.isfinite(x) for x in (o, h, l, c, v)) or min(o, h, l, c) <= 0:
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


def _fetch_finnhub(exchange: str, bare: str, tf: str) -> dict[str, Any]:
    api_key = os.getenv("FINNHUB_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("FINNHUB_API_KEY not configured")
    spec = _FINNHUB_TF_MAP.get(tf)
    if not spec:
        raise RuntimeError(f"Finnhub timeframe {tf} unsupported")
    resolution, lookback_days = spec
    suffix = ".BO" if exchange == "BSE" else ".NS"
    now_utc = datetime.now(timezone.utc)
    to_ts = int(now_utc.timestamp())
    from_ts = int((now_utc - timedelta(days=lookback_days)).timestamp())
    params = urllib.parse.urlencode(
        {"symbol": f"{bare}{suffix}", "resolution": resolution, "from": from_ts, "to": to_ts}
    )
    url = f"https://finnhub.io/api/v1/stock/candle?{params}"
    headers = {"User-Agent": "ATLAS-AI/2.0", "X-Finnhub-Token": api_key}
    data = _http_get_json(url, headers=headers, provider="Finnhub", secret=api_key)
    if not isinstance(data, dict):
        raise RuntimeError("Finnhub returned invalid payload")
    if data.get("error"):
        raise RuntimeError(_redact_secrets(f"Finnhub error: {data['error']}", (api_key,)))
    status = data.get("s")
    if status != "ok":
        raise RuntimeError(f"Finnhub returned status {status!r}" if status else "Finnhub returned empty status")
    ts = data.get("t") or []
    opens = data.get("o") or []
    highs = data.get("h") or []
    lows = data.get("l") or []
    closes = data.get("c") or []
    volumes = data.get("v") or []
    n = min(len(ts), len(opens), len(highs), len(lows), len(closes))
    if n == 0:
        raise RuntimeError("Finnhub returned zero candles")
    intraday = tf in ("1D", "5D")
    rows = []
    for i in range(n):
        t_val = _to_float_or_none(ts[i])
        o = _to_float_or_none(opens[i])
        h = _to_float_or_none(highs[i])
        l = _to_float_or_none(lows[i])
        c = _to_float_or_none(closes[i])
        v = _to_float_or_none(volumes[i]) if i < len(volumes) else 0.0
        if t_val is None or t_val <= 0 or None in (o, h, l, c) or min(o, h, l, c) <= 0:
            continue
        rows.append((int(t_val), o, h, l, c, 0.0 if v is None or v < 0 else v))
    if not rows:
        raise RuntimeError("Finnhub returned zero valid bars")
    rows.sort(key=lambda r: r[0])
    bars = []
    for t_int, o, h, l, c, v in rows:
        t_key = t_int if intraday else datetime.fromtimestamp(t_int, timezone.utc).strftime("%Y-%m-%d")
        bars.append({"time": t_key, "open": o, "high": h, "low": l, "close": c, "volume": v})
    return {
        "symbol": f"{exchange}:{bare}",
        "timeframe": tf,
        "provider": "finnhub",
        "verified": False,
        "delayed": True,
        "observed_at": _epoch_to_ist_iso(rows[-1][0]),
        "current_price": bars[-1]["close"],
        "bars": bars,
    }


def _fetch_alphavantage(exchange: str, bare: str, tf: str) -> dict[str, Any]:
    api_key = os.getenv("ALPHAVANTAGE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ALPHAVANTAGE_API_KEY not configured")
    if tf in ("1D", "5D"):
        raise RuntimeError(f"Alpha Vantage intraday timeframe {tf} unsupported")
    limit = _AV_LIMIT_MAP.get(tf)
    if not limit:
        raise RuntimeError(f"Alpha Vantage timeframe {tf} unsupported")
    suffix = ".BSE" if exchange == "BSE" else ".NS"
    if tf in ("3Y", "5Y"):
        fn_name = "TIME_SERIES_WEEKLY"
        series_key = "Weekly Time Series"
        query = {"function": fn_name, "symbol": f"{bare}{suffix}", "apikey": api_key}
    else:
        fn_name = "TIME_SERIES_DAILY"
        series_key = "Time Series (Daily)"
        query = {
            "function": fn_name,
            "symbol": f"{bare}{suffix}",
            "outputsize": "compact" if tf == "1M" else "full",
            "apikey": api_key,
        }
    url = f"https://www.alphavantage.co/query?{urllib.parse.urlencode(query)}"
    data = _http_get_json(url, provider="Alpha Vantage", secret=api_key)
    if not isinstance(data, dict):
        raise RuntimeError("Alpha Vantage returned invalid payload")
    for err_key in ("Note", "Information", "Error Message"):
        msg = data.get(err_key)
        if msg:
            raise RuntimeError(_redact_secrets(f"Alpha Vantage {err_key}: {msg}", (api_key,)))
    series = data.get(series_key)
    if not isinstance(series, dict) or not series:
        raise RuntimeError(f"Alpha Vantage missing {series_key}")
    bars = []
    for day_str in sorted(series.keys()):
        row = series.get(day_str) or {}
        o = _to_float_or_none(row.get("1. open"))
        h = _to_float_or_none(row.get("2. high"))
        l = _to_float_or_none(row.get("3. low"))
        c = _to_float_or_none(row.get("4. close"))
        v = _to_float_or_none(row.get("5. volume"))
        if None in (o, h, l, c) or min(o, h, l, c) <= 0:
            continue
        bars.append(
            {
                "time": str(day_str)[:10],
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 0.0 if v is None or v < 0 else v,
            }
        )
    if not bars:
        raise RuntimeError("Alpha Vantage returned zero valid bars")
    bars = bars[-limit:]
    meta = data.get("Meta Data") or {}
    observed = str(meta.get("3. Last Refreshed") or bars[-1]["time"])[:19]
    return {
        "symbol": f"{exchange}:{bare}",
        "timeframe": tf,
        "provider": "alphavantage",
        "verified": False,
        "delayed": True,
        "observed_at": observed,
        "current_price": bars[-1]["close"],
        "bars": bars,
    }


def _fetch_yahoo(exchange: str, bare: str, tf: str) -> dict[str, Any]:
    suffix = ".BO" if exchange == "BSE" else ".NS"
    rng, iv, _ = _TF_MAP[tf]
    ticker = urllib.parse.quote(f"{bare}{suffix}", safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range={rng}&interval={iv}"
    raw = _http_get_json(url, headers={"User-Agent": "Mozilla/5.0"}, provider="Yahoo Finance")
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


def _default_providers() -> list[tuple[str, Callable[[str, str, str], dict[str, Any]]]]:
    return [
        ("twelvedata", _fetch_twelvedata),
        ("finnhub", _fetch_finnhub),
        ("alphavantage", _fetch_alphavantage),
        ("yahoo_public", _fetch_yahoo),
        ("local_nse_sqlite", _fetch_local_sqlite),
    ]


def provider_status() -> dict[str, Any]:
    """Return JSON-serializable status metadata for every market data provider.

    Never exposes environment variable values or credentials.
    """
    try:
        from .market_data import DB as NSE_DB

        local_exists = bool(NSE_DB.exists())
    except Exception:
        local_exists = False

    providers = [
        {
            "name": "twelvedata",
            "env_var": "TWELVEDATA_API_KEY",
            "configured": bool(os.getenv("TWELVEDATA_API_KEY", "").strip()),
            "requires_key": True,
            "plain_label": "Twelve Data (Keyed Primary Feed)",
            "capabilities": ["ohlcv", "intraday", "daily", "weekly", "quote"],
        },
        {
            "name": "finnhub",
            "env_var": "FINNHUB_API_KEY",
            "configured": bool(os.getenv("FINNHUB_API_KEY", "").strip()),
            "requires_key": True,
            "plain_label": "Finnhub (Keyed Prices & Company News)",
            "capabilities": ["ohlcv", "intraday", "daily", "weekly", "quote", "news"],
        },
        {
            "name": "alphavantage",
            "env_var": "ALPHAVANTAGE_API_KEY",
            "configured": bool(os.getenv("ALPHAVANTAGE_API_KEY", "").strip()),
            "requires_key": True,
            "plain_label": "Alpha Vantage (Keyed Daily & Weekly Backup)",
            "capabilities": ["ohlcv", "daily", "weekly"],
        },
        {
            "name": "yahoo_public",
            "env_var": None,
            "configured": True,
            "requires_key": False,
            "plain_label": "Yahoo Finance (Free Public Delayed Fallback)",
            "capabilities": ["ohlcv", "intraday", "daily", "weekly", "quote"],
        },
        {
            "name": "local_nse_sqlite",
            "env_var": None,
            "configured": local_exists,
            "requires_key": False,
            "plain_label": "Local NSE SQLite Archive (Offline Daily Backup)",
            "capabilities": ["ohlcv", "daily", "offline"],
        },
    ]
    return {
        "default_chain": [item["name"] for item in providers],
        "configured_count": sum(1 for item in providers if item["configured"]),
        "providers": providers,
    }


def _fetch_quote_twelvedata(exchange: str, bare: str) -> dict[str, Any]:
    api_key = os.getenv("TWELVEDATA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("TWELVEDATA_API_KEY not configured")
    params = urllib.parse.urlencode({"symbol": bare, "exchange": exchange, "apikey": api_key})
    url = f"https://api.twelvedata.com/quote?{params}"
    data = _http_get_json(url, provider="Twelve Data", secret=api_key)
    if not isinstance(data, dict) or data.get("status") == "error":
        raise RuntimeError(_redact_secrets(data.get("message") if isinstance(data, dict) else "Twelve Data quote error", (api_key,)))
    price = _to_float_or_none(data.get("close"))
    if price is None or price <= 0:
        price = _to_float_or_none(data.get("price"))
    if price is None or price <= 0:
        raise RuntimeError("Twelve Data quote missing valid price")
    observed = _epoch_to_ist_iso(data.get("timestamp")) or _parse_dt_to_ist_iso(data.get("datetime"))
    return {
        "symbol": f"{exchange}:{bare}",
        "price": price,
        "open": _to_float_or_none(data.get("open")),
        "high": _to_float_or_none(data.get("high")),
        "low": _to_float_or_none(data.get("low")),
        "previous_close": _to_float_or_none(data.get("previous_close")),
        "change": _to_float_or_none(data.get("change")),
        "change_pct": _to_float_or_none(data.get("percent_change")),
        "volume": _to_float_or_none(data.get("volume")),
        "currency": str(data.get("currency") or "INR"),
        "observed_at": observed,
        "provider": "twelvedata",
        "delayed": True,
        "verified": False,
    }


def _fetch_quote_finnhub(exchange: str, bare: str) -> dict[str, Any]:
    api_key = os.getenv("FINNHUB_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("FINNHUB_API_KEY not configured")
    suffix = ".BO" if exchange == "BSE" else ".NS"
    params = urllib.parse.urlencode({"symbol": f"{bare}{suffix}"})
    url = f"https://finnhub.io/api/v1/quote?{params}"
    headers = {"User-Agent": "ATLAS-AI/2.0", "X-Finnhub-Token": api_key}
    data = _http_get_json(url, headers=headers, provider="Finnhub", secret=api_key)
    if not isinstance(data, dict):
        raise RuntimeError("Finnhub quote returned invalid payload")
    if data.get("error"):
        raise RuntimeError(_redact_secrets(f"Finnhub error: {data['error']}", (api_key,)))
    price = _to_float_or_none(data.get("c"))
    if price is None or price <= 0:
        raise RuntimeError("Finnhub quote missing valid price")
    return {
        "symbol": f"{exchange}:{bare}",
        "price": price,
        "open": _to_float_or_none(data.get("o")),
        "high": _to_float_or_none(data.get("h")),
        "low": _to_float_or_none(data.get("l")),
        "previous_close": _to_float_or_none(data.get("pc")),
        "change": _to_float_or_none(data.get("d")),
        "change_pct": _to_float_or_none(data.get("dp")),
        "volume": None,
        "currency": "INR",
        "observed_at": _epoch_to_ist_iso(data.get("t")),
        "provider": "finnhub",
        "delayed": True,
        "verified": False,
    }


def _fetch_quote_yahoo(exchange: str, bare: str) -> dict[str, Any]:
    suffix = ".BO" if exchange == "BSE" else ".NS"
    ticker = urllib.parse.quote(f"{bare}{suffix}", safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=1d&interval=5m"
    raw = _http_get_json(url, headers={"User-Agent": "Mozilla/5.0"}, provider="Yahoo Finance")
    result = (raw.get("chart") or {}).get("result") or []
    if not result:
        raise RuntimeError("Yahoo Finance quote returned empty result")
    res = result[0]
    meta = res.get("meta") or {}
    price = _to_float_or_none(meta.get("regularMarketPrice"))
    if price is None or price <= 0:
        closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
        valid_closes = [_to_float_or_none(c) for c in closes]
        valid_closes = [c for c in valid_closes if c is not None and c > 0]
        if valid_closes:
            price = valid_closes[-1]
    if price is None or price <= 0:
        raise RuntimeError("Yahoo Finance quote missing valid price")
    prev_close = _to_float_or_none(meta.get("chartPreviousClose"))
    if prev_close is None:
        prev_close = _to_float_or_none(meta.get("previousClose"))
    change = round(price - prev_close, 4) if prev_close is not None and prev_close > 0 else None
    change_pct = round((change / prev_close) * 100.0, 4) if change is not None and prev_close else None
    return {
        "symbol": f"{exchange}:{bare}",
        "price": price,
        "open": _to_float_or_none(meta.get("regularMarketOpen")),
        "high": _to_float_or_none(meta.get("regularMarketDayHigh")),
        "low": _to_float_or_none(meta.get("regularMarketDayLow")),
        "previous_close": prev_close,
        "change": change,
        "change_pct": change_pct,
        "volume": _to_float_or_none(meta.get("regularMarketVolume")),
        "currency": str(meta.get("currency") or "INR"),
        "observed_at": _epoch_to_ist_iso(meta.get("regularMarketTime")),
        "provider": "yahoo_public",
        "delayed": True,
        "verified": False,
    }


def fetch_quote(
    symbol: str,
    *,
    providers: list[tuple[str, Callable[[str, str], dict[str, Any]]]] | None = None,
) -> dict[str, Any]:
    """Fetch a delayed public quote using Twelve Data -> Finnhub -> Yahoo chart meta."""
    exchange, bare = normalize_symbol(symbol)
    chain = providers or [
        ("twelvedata", _fetch_quote_twelvedata),
        ("finnhub", _fetch_quote_finnhub),
        ("yahoo_public", _fetch_quote_yahoo),
    ]
    errors = []
    for name, fn in chain:
        try:
            payload = fn(exchange, bare)
            price = _to_float_or_none(payload.get("price")) if isinstance(payload, dict) else None
            if price is not None and price > 0:
                payload.setdefault("verified", False)
                payload.setdefault("delayed", True)
                payload.setdefault("provider", name)
                payload["errors"] = errors
                return payload
            raise RuntimeError("missing valid price")
        except Exception as exc:
            errors.append(f"{name}: {_redact_secrets(str(exc))}")
    raise RuntimeError(f"All quote providers failed for {exchange}:{bare}: {'; '.join(errors)}")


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

    chain = providers or _default_providers()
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
            errors.append(f"{name}: {_redact_secrets(str(exc))}")
    raise RuntimeError(f"All providers failed for {exchange}:{bare} ({tf}): {'; '.join(errors)}")
