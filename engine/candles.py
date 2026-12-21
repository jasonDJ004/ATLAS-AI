"""Offline OHLCV charts for completed Indian exchange bars."""

from hashlib import sha256
from io import BytesIO
import json
import re

import numpy as np
import pandas as pd

from .storage import ROOT, checked, private_dir, write_private
from .technical_analysis import LEVEL_WINDOW, level_brief, prior_levels, rsi_series

FIELDS = ["open", "high", "low", "close", "volume"]
INTERVALS = ("1m", "5m", "15m", "30m", "1h", "1D", "1W", "1M")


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


def candles(
    symbol, bars, *, source, interval="1D", count=90, fmt="png", synthetic=False
):
    """Interval describes supplied bars. No resampling or network calls."""
    if not re.fullmatch(r"(?:NSE|BSE):[A-Z0-9][A-Z0-9.& _-]{0,24}", symbol):
        raise ValueError("Expected an NSE or BSE symbol")
    if not source.strip() or not source.isprintable() or len(source) > 54:
        raise ValueError("Supply a short source label")
    if fmt not in ("png", "pdf") or type(count) != int or not 2 <= count <= 300:
        raise ValueError("Choose png/pdf and 2 to 300 bars")
    frame = prepare(bars, interval).tail(count)
    last = frame.iloc[-1]
    change = last.close / frame.close.iloc[-2] - 1
    stamp = frame.index[-1].strftime(
        "%d %b %Y" if interval in ("1D", "1W", "1M") else "%d %b %Y  %H:%M IST"
    )
    digest = sha256(json.dumps([3, symbol, source, interval, fmt, synthetic]).encode())
    digest.update(frame.index.astype(str).str.cat(sep="|").encode())
    digest.update(frame.to_numpy().tobytes())
    path = checked(ROOT / "reports" / f"candles-{digest.hexdigest()[:24]}.{fmt}", ROOT)
    if not path.exists() or not path.stat().st_size:
        private_dir(path.parent)
        write_private(
            path, _draw(frame, symbol, source, interval, stamp, change, fmt, synthetic)
        )
    prefix = "Synthetic demo · " if synthetic else ""
    return dict(
        chart=path,
        brief=f"{prefix}{symbol} · {interval} · {stamp} · ₹{last.close:,.2f} ({change:+.2%})\n"
        + level_brief(last.close, last.support, last.resistance),
        bars=len(frame),
        change=float(change),
        synthetic=synthetic,
        latest={k: None if pd.isna(v) else float(v) for k, v in last.items()},
    )


def _volume(value):
    for scale, suffix in [(1e9, "B"), (1e6, "M"), (1e3, "K")]:
        if value >= scale:
            return f"{value/scale:.2f}{suffix}"
    return f"{value:g}"


def _draw(df, symbol, source, interval, stamp, change, fmt, synthetic):
    from matplotlib import rc_context
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator, FuncFormatter

    bg, grid, fg, muted = "#101722", "#273243", "#ebeff7", "#a1b1c8"
    up, down, violet = "#21c4a4", "#ff606e", "#bd95ff"
    last = df.iloc[-1]
    x = np.arange(len(df))
    colors = np.where(df.close >= df.open, up, down)
    with rc_context(
        {"text.usetex": False, "text.parse_math": False, "font.family": "DejaVu Sans"}
    ):
        fig = Figure(figsize=(14, 8.3), dpi=140, facecolor=bg)
        FigureCanvasAgg(fig)

        def text(x, y, s, c=fg, size=11, bold=False, align="left"):
            fig.text(
                x,
                y,
                s,
                color=c,
                fontsize=size,
                weight="bold" if bold else "normal",
                va="center",
                ha=align,
            )

        text(0.032, 0.953, f"{symbol}   ·   {interval}", size=17, bold=True)
        text(
            0.46,
            0.953,
            f"₹{last.close:,.2f}   {change:+.2%}",
            up if change >= 0 else down,
            15,
            True,
        )
        text(
            0.965,
            0.953,
            ("SYNTHETIC   /   " if synthetic else "") + stamp,
            muted,
            11,
            True,
            "right",
        )
        text(
            0.032,
            0.906,
            "     ".join(f"{k[0].upper()}  {last[k]:,.2f}" for k in FIELDS[:4]),
            colors[-1],
        )
        text(0.965, 0.906, "ATLAS    /    INR", muted, 10, True, "right")
        panels = fig.add_gridspec(
            3,
            1,
            left=0.034,
            right=0.91,
            bottom=0.105,
            top=0.835,
            height_ratios=(4.6, 1, 1.45),
            hspace=0.07,
        )
        price, vol, rsi = [fig.add_subplot(panels[i]) for i in range(3)]
        ticks = np.unique(np.linspace(0, len(x) - 1, min(8, len(x)), dtype=int))
        for ax in (price, vol, rsi):
            ax.set_facecolor(bg)
            ax.set_axisbelow(True)
            ax.grid(color=grid, linewidth=0.62)
            ax.yaxis.tick_right()
            ax.tick_params(
                colors=muted, length=0, pad=8, labelsize=9, labelbottom=False
            )
            ax.set_xticks(ticks)
            ax.set_xlim(-1, len(x) + max(1, len(x) * 0.025))
            for spine in ax.spines.values():
                spine.set_color(grid)
        price.vlines(x, df.low, df.high, color=colors, lw=1)
        price.bar(
            x,
            df.close - df.open,
            bottom=df.open,
            width=0.69,
            color=colors,
            edgecolor=colors,
            linewidth=0.6,
        )
        flat = (df.close == df.open).values
        price.hlines(
            df.close.values[flat],
            x[flat] - 0.345,
            x[flat] + 0.345,
            colors=colors[flat],
            lw=1.2,
        )
        price.yaxis.set_major_locator(MaxNLocator(8))
        price.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:,.2f}"))
        price.margins(y=0.08)
        for i, (n, c) in enumerate(
            [(20, "#ffbd55"), (50, "#58acff"), (200, "#ea8cda")]
        ):
            line = df[f"sma{n}"]
            if line.count() >= 1:
                price.plot(
                    x,
                    line,
                    color=c,
                    lw=1.35,
                    marker="o" if line.count() == 1 else None,
                    ms=3,
                )
                text(
                    0.034 + i * 0.175,
                    0.862,
                    f"SMA {n}    {line.iloc[-1]:,.2f}",
                    c,
                    10,
                    True,
                )

        if pd.isna(last.support):
            text(
                0.965,
                0.862,
                "Support and resistance unavailable   /   Need 21 bars",
                muted,
                10,
                False,
                "right",
            )
        else:
            for label, level, color, anchor, dash in (
                ("Support", last.support, "#50e3b6", 0.745, (6, 3)),
                ("Resistance", last.resistance, "#ff8890", 0.965, (2, 2)),
            ):
                text(
                    anchor,
                    0.862,
                    f"{label} ({LEVEL_WINDOW})   ₹{level:,.2f}",
                    color,
                    10,
                    True,
                    "right",
                )
                price.hlines(
                    level,
                    max(-0.5, len(df) - LEVEL_WINDOW - 1.5),
                    len(df) + 0.5,
                    color=color,
                    linestyles=(0, dash),
                    linewidth=1.6,
                    zorder=4,
                )

        def tag(ax, y, c, label):
            lo, hi = ax.get_ylim()
            gap = (hi - lo) * (0.05 if ax is price else 0.16)
            ax.set_yticks(
                [
                    tick
                    for tick in ax.get_yticks()
                    if lo < tick < hi and abs(tick - y) > gap
                ]
            )
            ax.axhline(y, color=c, ls=(0, (3, 3)), lw=0.85, alpha=0.85)
            ax.text(
                1.003,
                y,
                label,
                transform=ax.get_yaxis_transform(),
                va="center",
                color=bg,
                bbox=dict(boxstyle="round,pad=.32", fc=c, ec="none"),
                fontsize=9,
                weight="bold",
            )

        tag(price, last.close, colors[-1], f"{last.close:,.2f}")
        vol.bar(x, df.volume, width=0.69, color=colors, alpha=0.75)
        vol.set_ylim(0, max(1, df.volume.max() * 1.45))
        vol.yaxis.set_major_locator(MaxNLocator(3, prune="both"))
        vol.yaxis.set_major_formatter(FuncFormatter(lambda y, _: _volume(y)))
        vol.text(
            0.01,
            0.77,
            "VOL   " + _volume(last.volume),
            color=fg,
            transform=vol.transAxes,
            fontsize=9,
        )
        rsi.set_ylim(0, 100)
        rsi.set_yticks([30, 50, 70])
        rsi.axhspan(30, 70, color=violet, alpha=0.1)
        for level in (30, 70):
            rsi.axhline(level, ls="--", lw=0.85, color=violet, alpha=0.65)
        rsi.plot(x, df.rsi, color=violet, lw=1.45)
        label = "RSI 14"
        if pd.notna(last.rsi):
            tag(rsi, last.rsi, violet, f"{last.rsi:.1f}")
        else:
            label += "   /   Insufficient history"
        rsi.text(
            0.01,
            0.81,
            label,
            color=violet,
            transform=rsi.transAxes,
            fontsize=9,
            backgroundcolor=bg,
        )
        style = (
            "%d %b"
            if interval == "1D"
            else ("%b %y" if interval in ("1W", "1M") else "%d %b %H:%M")
        )
        rsi.set_xticklabels(df.index[ticks].strftime(style))
        rsi.tick_params(labelbottom=True)
        text(0.034, 0.028, source, muted, 9)
        text(
            0.965,
            0.028,
            f"{len(df)} BARS    /    IST    /    HISTORICAL SNAPSHOT",
            muted,
            9,
            False,
            "right",
        )
        buf = BytesIO()
        fig.savefig(buf, format=fmt)
        fig.clear()
        return buf.getvalue()
