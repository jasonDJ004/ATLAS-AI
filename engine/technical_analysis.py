"""End-of-session indicators on consistent adjusted OHLCV."""

import os
import numpy as np
import pandas as pd


def _wilder(series, n=14):
    values = series.dropna()
    if len(values) < n:
        return np.nan
    seed = values.iloc[:n].mean()
    for item in values.iloc[n:]:
        seed += (item - seed) / n
    return seed


def rsi_series(close, n=14):
    """Wilder RSI with an arithmetic seed and no partial-window values."""
    delta = close.diff()
    if len(close) <= n:
        return pd.Series(np.nan, index=close.index)

    def smooth(values):
        tail = values.iloc[n:].copy()
        tail.iloc[0] = values.iloc[1 : n + 1].mean()
        return tail.ewm(alpha=1 / n, adjust=False).mean()

    up = smooth(delta.clip(lower=0))
    down = smooth((-delta).clip(lower=0))
    total = up + down
    return (100 * up / total).mask(total == 0, 50).reindex(close.index)


LEVEL_WINDOW = 20


def prior_levels(high, low):
    """Rolling boundaries for each bar, excluding the bar under review."""
    return (
        low.shift().rolling(LEVEL_WINDOW).min(),
        high.shift().rolling(LEVEL_WINDOW).max(),
    )


def level_brief(close, support, resistance):
    """Describe a close relative to its previous range, without a trade signal."""
    if pd.isna(support) or pd.isna(resistance):
        return "Support and resistance unavailable · need 21 complete high/low bars"
    if close > resistance:
        position = "Closed above resistance"
    elif close < support:
        position = "Closed below support"
    elif support == resistance:
        position = "Flat prior range"
    elif close == support:
        position = "At support"
    elif close == resistance:
        position = "At resistance"
    else:
        position = "Inside range"
    return (
        f"Prior {LEVEL_WINDOW} bars · Support ₹{support:,.2f} · "
        f"Resistance ₹{resistance:,.2f} · {position}"
    )


def technical(bars, nifty=None):
    """Calculate latest metrics, using only complete windows."""
    if bars.empty or not bars.index.is_unique or not bars.index.is_monotonic_increasing:
        raise ValueError("Require ascending, unique sessions")
    out = {}
    close = bars["close"].astype(float)
    if not np.isfinite(close).all() or (close <= 0).any():
        raise ValueError("Invalid close")
    close_arr = close.to_numpy(dtype=np.float64, copy=False)
    has_hl = {"high", "low"} <= set(bars)
    hi = lo = None
    if has_hl:
        hi, lo = bars.high.astype(float), bars.low.astype(float)
        if (
            not np.isfinite([hi, lo]).all()
            or (lo <= 0).any()
            or (hi < close).any()
            or (lo > close).any()
        ):
            raise ValueError("Inconsistent adjusted range")
    native_out = None
    if os.getenv("ATLAS_RUST") == "1":
        from .native_stats import technical_metrics

        native_out = technical_metrics(
            close_arr,
            hi.to_numpy(dtype=np.float64, copy=False) if has_hl else None,
            lo.to_numpy(dtype=np.float64, copy=False) if has_hl else None,
            backend="auto",
        )
    if native_out is not None:
        a, b, c = native_out["sma20"], native_out["sma50"], native_out["sma200"]
        p = float(close.iloc[-1])
        out = {
            "sma20": a,
            "sma50": b,
            "sma200": c,
            "trend": (
                None
                if c is None
                else ("up" if p > a > b > c else "down" if p < a < b < c else "mixed")
            ),
            "rsi14": native_out["rsi14"],
            "macd": native_out["macd"],
            "signal": native_out["signal"],
            "histogram": native_out["histogram"],
            "lower": native_out["lower"],
            "upper": native_out["upper"],
            "atr14": native_out["atr14"],
            "support": native_out["support"],
            "resistance": native_out["resistance"],
            "volume": None,
            "avg_volume20": None,
            "relative20": None,
        }
    else:
        for n in (20, 50, 200):
            out[f"sma{n}"] = close.rolling(n).mean().iloc[-1]
        a, b, c = (out[f"sma{n}"] for n in (20, 50, 200))
        p = close.iloc[-1]
        out["trend"] = (
            None
            if pd.isna(c)
            else ("up" if p > a > b > c else "down" if p < a < b < c else "mixed")
        )
        out["rsi14"] = rsi_series(close).iloc[-1]

        def ema(s, n):
            return s.ewm(span=n, min_periods=n, adjust=False).mean()

        macd = ema(close, 12) - ema(close, 26)
        signal = ema(macd, 9)
        out.update(
            macd=macd.iloc[-1], signal=signal.iloc[-1], histogram=(macd - signal).iloc[-1]
        )
        spread = 2 * close.rolling(20).std(ddof=0).iloc[-1]
        out.update(
            lower=a - spread,
            upper=a + spread,
            atr14=None,
            support=None,
            resistance=None,
            volume=None,
            avg_volume20=None,
            relative20=None,
        )
        if has_hl:
            tr = pd.concat(
                [hi - lo, (hi - close.shift()).abs(), (lo - close.shift()).abs()], axis=1
            ).max(axis=1)
            support, resistance = prior_levels(hi, lo)
            out.update(
                atr14=_wilder(tr),
                support=support.iloc[-1],
                resistance=resistance.iloc[-1],
            )
    if "volume" in bars:
        vol = bars.volume.astype(float)
        if (vol < 0).any() or np.isinf(vol).any():
            raise ValueError("Invalid volume")
        out.update(volume=vol.iloc[-1], avg_volume20=vol.rolling(20).mean().iloc[-1])
    if nifty is not None and len(close) >= 21:
        idx = nifty.reindex(close.index[-21:]).astype(float)
        if np.isfinite(idx).all() and (idx > 0).all():
            out["relative20"] = (p / close.iloc[-21]) / (idx.iloc[-1] / idx.iloc[0]) - 1
    return {
        k: None if pd.isna(v) else v if isinstance(v, str) else float(v)
        for k, v in out.items()
    }
