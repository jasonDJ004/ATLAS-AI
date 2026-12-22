"""Offline interactive HTML OHLCV charts for completed Indian exchange bars.

Static image (PNG/JPG/SVG) and PDF exports are strictly disabled.
"""

from hashlib import sha256
import json
import re

import numpy as np
import pandas as pd

from .storage import ROOT, checked, private_dir, write_private
from .technical_analysis import LEVEL_WINDOW, level_brief, prior_levels, rsi_series

FIELDS = ["open", "high", "low", "close", "volume"]
INTERVALS = ("1m", "5m", "15m", "30m", "1h", "1D", "1W", "1M")
_INTERVAL_TO_TF = {
    "1m": "1D",
    "5m": "1D",
    "15m": "5D",
    "30m": "5D",
    "1h": "1M",
    "1D": "1Y",
    "1W": "3Y",
    "1M": "5Y",
}


def prepare(bars, interval):
    if interval not in INTERVALS:
        raise ValueError("Unsupported interval")
    idx = bars.index
    if (
        not isinstance(idx, pd.DatetimeIndex)
        or idx.hasnans
        or not idx.is_unique
        or not idx.is_monotonic_increasing
        or len(idx) < 2
    ):
        raise ValueError("Provide at least two unique ascending timestamps")
    if not bars.columns.is_unique or not set(FIELDS) <= set(bars.columns):
        raise ValueError("Complete OHLCV required")
    df = bars[FIELDS].astype(float).copy()
    df.index = (
        idx.tz_convert("Asia/Kolkata") if idx.tz else idx.tz_localize("Asia/Kolkata")
    )
    if interval in ("1D", "1W", "1M"):
        freq = {"1D": "D", "1W": "W", "1M": "M"}[interval]
        if not df.index.tz_localize(None).to_period(freq).is_unique:
            raise ValueError("Duplicate session")
    else:
        duration = pd.Timedelta(interval.replace("m", "min"))
        if (df.index.to_series().diff().dropna() < duration).any():
            raise ValueError("Overlapping bars")
    if (
        not np.isfinite(df.values).all()
        or (df.volume < 0).any()
        or (df.low <= 0).any()
        or (df.high < df[["open", "close"]].max(axis=1)).any()
        or (df.low > df[["open", "close"]].min(axis=1)).any()
    ):
        raise ValueError("Invalid OHLCV range")
    for window in (20, 50, 200):
        df[f"sma{window}"] = df.close.rolling(window).mean()
    df["rsi"] = rsi_series(df.close)
    df["support"], df["resistance"] = prior_levels(df.high, df.low)
    return df


def _draw(df, symbol, source, interval, stamp, change, fmt, synthetic):
    """Render completed OHLCV bars into the offline TradingView Lightweight Charts HTML viewer."""
    from .visuals import trading_chart

    if fmt != "html":
        raise ValueError(
            "Static image and PDF generation is disabled; use live interactive 2D HTML ('html')."
        )
    intraday = interval not in ("1D", "1W", "1M")
    bars = []
    for ts, row in df.iterrows():
        key = int(ts.timestamp()) if intraday else ts.strftime("%Y-%m-%d")
        bars.append(
            {
                "time": key,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
            }
        )
    last = df.iloc[-1]
    supports = []
    if pd.notna(last.support):
        supports.append({"label": f"S {LEVEL_WINDOW}-bar", "price": float(last.support)})
    if pd.notna(last.sma50) and float(last.sma50) < float(last.close):
        supports.append({"label": "SMA50", "price": float(last.sma50)})
    resistances = []
    if pd.notna(last.resistance):
        resistances.append({"label": f"R {LEVEL_WINDOW}-bar", "price": float(last.resistance)})
    if pd.notna(last.sma50) and float(last.sma50) > float(last.close):
        resistances.append({"label": "SMA50", "price": float(last.sma50)})

    tf = _INTERVAL_TO_TF.get(interval, "1Y")
    as_of = df.index[-1].strftime("%Y-%m-%d")
    clean_symbol = symbol.replace(" ", "")
    if not re.fullmatch(r"(?:NSE:|BSE:)?[A-Z0-9][A-Z0-9.&_-]{0,17}", clean_symbol):
        clean_symbol = clean_symbol[:18]
    view = trading_chart(
        clean_symbol,
        as_of,
        title=f"{symbol} · {interval}",
        subtitle=f"{stamp} ({change:+.2%})",
        source=source,
        current_price=float(last.close),
        series_by_tf={tf: bars},
        supports=supports,
        resistances=resistances,
        default_tf=tf,
        synthetic=synthetic,
        fmt="html",
    )
    return view["html"].encode("utf-8")


def candles(
    symbol, bars, *, source, interval="1D", count=90, fmt="html", synthetic=False
):
    """Interval describes supplied bars. No resampling or network calls. Live HTML only."""
    if not re.fullmatch(r"(?:NSE|BSE):[A-Z0-9][A-Z0-9.& _-]{0,24}", symbol):
        raise ValueError("Expected an NSE or BSE symbol")
    if not source.strip() or not source.isprintable() or len(source) > 54:
        raise ValueError("Supply a short source label")
    if fmt != "html" or type(count) != int or not 2 <= count <= 300:
        raise ValueError(
            "Static image/PDF exports are disabled; choose fmt='html' and 2 to 300 bars"
        )
    frame = prepare(bars, interval).tail(count)
    last = frame.iloc[-1]
    change = last.close / frame.close.iloc[-2] - 1
    stamp = frame.index[-1].strftime(
        "%d %b %Y" if interval in ("1D", "1W", "1M") else "%d %b %Y  %H:%M IST"
    )
    digest = sha256(json.dumps([4, symbol, source, interval, fmt, synthetic]).encode())
    digest.update(frame.index.astype(str).str.cat(sep="|").encode())
    digest.update(frame.to_numpy().tobytes())
    path = checked(ROOT / "reports" / f"candles-{digest.hexdigest()[:24]}.html", ROOT)
    if not path.exists() or not path.stat().st_size:
        private_dir(path.parent)
        write_private(
            path, _draw(frame, symbol, source, interval, stamp, change, fmt, synthetic)
        )
    prefix = "Synthetic demo · " if synthetic else ""
    return dict(
        chart=path,
        format="html",
        interactive_2d=True,
        brief=f"{prefix}{symbol} · {interval} · {stamp} · ₹{last.close:,.2f} ({change:+.2%})\n"
        + level_brief(last.close, last.support, last.resistance),
        bars=len(frame),
        change=float(change),
        synthetic=synthetic,
        latest={k: None if pd.isna(v) else float(v) for k, v in last.items()},
    )
