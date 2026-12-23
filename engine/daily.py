"""One local, read-only review of the latest stored NSE session."""

import argparse
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import json
from math import isfinite
from pathlib import Path
from urllib.parse import urlparse

from . import market_data
from .fast_cache import FastTTLCache, cached_call
from .reader import daily_summary, alert_explanation
from .data_provider import now, verified, IST
from .market_router import normalize_symbol
from .portfolio import holdings, summary
from .storage import ROOT, checked
from .stress_testing import stress


def desktop():
    """Operator-owned paths, never accepted as tool inputs."""
    return {
        "settings_file": ROOT / "data/daily.json",
        "watchlist_file": ROOT / "config/watchlist.json",
        "portfolio_file": ROOT / "data/portfolio.csv",
    }


def _load(path, default):
    if not path or not checked(path).exists():
        return default
    return json.loads(Path(path).read_text(encoding="utf8"))


def _symbol(raw):
    if not isinstance(raw, str):
        raise ValueError("Invalid ticker")
    return ":".join(normalize_symbol(raw))


def _threshold(value):
    if type(value) not in (int, float) or not isfinite(value) or value <= 0:
        raise ValueError("Expected a positive threshold")
    return value


# Only market data is reusable. A profile's holdings, thresholds, watchlist,
# calendar and broker quotes must be read independently for each request.
_MARKETS = FastTTLCache(max_entries=2, default_ttl_s=60)
_MAX_LEADERS = 20


@dataclass(frozen=True)
class _Market:
    rows: dict = field(default_factory=dict)
    closes: dict = field(default_factory=dict)
    breadth: dict = field(
        default_factory=lambda: dict(advances=0, declines=0, flat=0, unmatched=0)
    )
    gainers: list = field(default_factory=list)
    losers: list = field(default_factory=list)
    volume: list = field(default_factory=list)


def _revision(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _market(path, today):
    if not path:
        return [], _Market()
    path = checked(path)
    if not path.is_file():
        return [], _Market()
    with closing(market_data._reader(path)) as db:
        # Check the archive and WAL before taking the SQLite snapshot. Include
        # the import manifest so replacements and backfills also invalidate it.
        revision = _revision(path), _revision(Path(str(path) + "-wal"))
        db.execute("BEGIN")
        manifest = tuple(
            db.execute(
                "SELECT day,source,digest,imported,count FROM sessions WHERE day<=? ORDER BY day DESC LIMIT 21",
                (today.isoformat(),),
            )
        )
        if not manifest:
            return [], _Market()
        sessions = [(r[0], r[1]) for r in manifest]
        snapshot, _ = cached_call(
            (path, revision, manifest),
            lambda: _scan_market(db, [d for d, _ in sessions]),
            cache=_MARKETS,
        )
        return sessions, snapshot


def _scan_market(db, days):
    prices = {}
    for symbol, day, close, high, low, volume in db.execute(
        """SELECT symbol,day,close,high,low,volume FROM prices
           WHERE day BETWEEN ? AND ? ORDER BY day""",
        (days[-1], days[0]),
    ):
        prices.setdefault(symbol, {})[day] = (close, high, low, volume)
    rows = {s: _metrics(s, h, days) for s, h in prices.items() if days[0] in h}
    # Keep only closes for trend charts, including earlier values of missing stocks.
    closes = {
        s: tuple(h[d][0] if d in h else None for d in reversed(days))
        for s, h in prices.items()
    }
    comparable = [r for r in rows.values() if r["change_pct"] is not None]
    up = [r for r in comparable if r["change_pct"] > 0]
    down = [r for r in comparable if r["change_pct"] < 0]
    volume = [r for r in comparable if r["volume_ratio"] is not None]
    breadth = dict(
        advances=len(up),
        declines=len(down),
        flat=len(comparable) - len(up) - len(down),
        unmatched=len(rows) - len(comparable),
    )

    def leaders(group, key, direction):
        return sorted(group, key=lambda r: (direction * r[key], r["symbol"]))[
            :_MAX_LEADERS
        ]

    return _Market(
        rows=rows,
        closes=closes,
        breadth=breadth,
        gainers=leaders(up, "change_pct", -1),
        losers=leaders(down, "change_pct", 1),
        volume=leaders(volume, "volume_ratio", -1),
    )


def _metrics(symbol, history, days):
    close, _, _, volume = history[days[0]]
    previous = history.get(days[1]) if len(days) > 1 else None

    def change(n):
        if n < len(days) and days[n] in history:
            return round((close / history[days[n]][0] - 1) * 100, 8)

    prior = [history[d] for d in days[1:] if d in history]
    ratio = support = resistance = None
    if len(prior) == 20:
        mean = sum(r[3] for r in prior) / 20
        ratio = volume / mean if mean else None
        support = min(r[2] for r in prior)
        resistance = max(r[1] for r in prior)
    return dict(
        symbol=symbol,
        close=close,
        previous=previous[0] if previous else None,
        change_pct=change(1),
        five_pct=change(5),
        twenty_pct=change(20),
        volume=volume,
        volume_ratio=ratio,
        support=support,
        resistance=resistance,
    )


def _signals(row, move, multiple, bands):
    changes = []
    if row["change_pct"] is not None and abs(row["change_pct"]) >= move:
        changes.append("Large move")
    if row["volume_ratio"] is not None and row["volume_ratio"] >= multiple:
        changes.append("Unusual volume")
    if row["support"] is not None:
        if row["close"] > row["resistance"]:
            changes.append("Above prior 20 highs")
        if row["close"] < row["support"]:
            changes.append("Below prior 20 lows")
    prev = row["previous"]
    if prev is not None:
        if "above" in bands and prev < bands["above"] <= row["close"]:
            changes.append(f'Crossed up ₹{bands["above"]:g}')
        if "below" in bands and prev > bands["below"] >= row["close"]:
            changes.append(f'Crossed down ₹{bands["below"]:g}')
    return changes


def _positions(book, rows, concentration):
    marks = {s: rows[s]["close"] for s in book if s in rows}
    report = summary(book, marks)
    exposure = {}
    for symbol, position in report["holdings"].items():
        prev = rows.get(symbol, {}).get("previous")
        position["impact"] = (
            (marks[symbol] - prev) * position["quantity"] if prev else None
        )
        if position["weight"] is not None:
            sector = position["sector"]
            exposure[sector] = exposure.get(sector, 0) + position["weight"]
    impacts = [p["impact"] for p in report["holdings"].values()]
    report["impact_pct"] = report["pnl_pct"] = None
    report["impact"] = sum(impacts) if None not in impacts else None
    report["sectors"] = dict(sorted(exposure.items(), key=lambda pair: -pair[1]))
    report["stress"] = {}
    report["concentration_limit_pct"] = concentration
    report["concentrated"] = []
    if not report["missing"]:
        positions = report["holdings"]
        values = {s: r["value"] for s, r in positions.items()}
        shocks = stress(values, {s: r["sector"] for s, r in positions.items()})
        report["stress"] = {
            k: shocks[k]
            for k in ("market_5", "market_10", "market_20", "largest", "sector")
        }
        report["concentrated"] = [
            s for s, r in positions.items() if r["weight"] * 100 >= concentration
        ]
        report["pnl_pct"] = (
            100 * report["pnl"] / report["invested"] if report["invested"] else None
        )
        prev_value = (
            report["value"] - report["impact"] if report["impact"] is not None else None
        )
        report["impact_pct"] = (
            100 * report["impact"] / prev_value if prev_value else None
        )
    return report


def broker_values(portfolio, quotes):
    """Keep broker marks separate from the prior stored close and history-only alerts."""
    held = portfolio["holdings"]
    missing = [s for s in held if not verified(quotes.get(s))]
    if missing:
        return {"missing": missing}
    stamps = [
        datetime.fromisoformat(quotes[s]["timestamp"]).astimezone(IST) for s in held
    ]
    value = sum(held[s]["quantity"] * quotes[s]["price"] for s in held)
    return dict(
        missing=[],
        value=value,
        pnl=value - portfolio["invested"],
        oldest=min(stamps).isoformat(),
        newest=max(stamps).isoformat(),
    )


def _agenda(events, today):
    out = []
    for event in events:
        day = date.fromisoformat(event["date"])
        if not today <= day <= today + timedelta(days=7):
            continue
        url = urlparse(event["source"])
        if (
            url.scheme != "https"
            or not url.hostname
            or not isinstance(event["title"], str)
        ):
            raise ValueError("Invalid calendar entry")
        out.append(
            dict(
                date=day.isoformat(),
                title=event["title"][:140],
                symbol=_symbol(event["symbol"]),
                source=event["source"],
            )
        )
    return sorted(out, key=lambda e: e["date"])


def brief(
    database,
    config,
    *,
    symbols=None,
    include_portfolio=True,
    move_pct=None,
    volume_multiple=None,
    limit=5,
):
    """Never send saved symbols or positions to a remote provider."""
    at = now()
    settings = _load(config.get("settings_file"), config)
    watch = symbols if symbols is not None else settings.get("watchlist")
    if watch is None:
        watch = _load(config.get("watchlist_file"), [])
    if (
        not isinstance(watch, list)
        or len(watch) > 100
        or type(limit) != int
        or not 1 <= limit <= _MAX_LEADERS
    ):
        raise ValueError("Invalid watchlist or limit")
    selected = list(dict.fromkeys(_symbol(s) for s in watch))
    move = _threshold(settings.get("move_pct", 3) if move_pct is None else move_pct)
    multiple = _threshold(
        settings.get("volume_multiple", 2)
        if volume_multiple is None
        else volume_multiple
    )
    bands = {
        _symbol(s): {key: _threshold(v) for key, v in levels.items()}
        for s, levels in settings.get("levels", {}).items()
    }
    if any(
        set(t) - {"above", "below"} or t.get("below", 0) >= t.get("above", float("inf"))
        for t in bands.values()
    ):
        raise ValueError("Check alert levels")
    book = {}
    warnings = []
    if include_portfolio:
        path = config.get("portfolio_file")
        if path and checked(path).exists():
            book = holdings(path, exchange="NSE")
        if not book:
            warnings.append(
                "No holdings configured for this profile. Showing the market instead."
            )
    concentration = _threshold(settings.get("concentration_pct", 25))
    if concentration > 100:
        raise ValueError("Invalid concentration threshold")
    sessions, market = _market(database, at.date())
    rows, closes = market.rows, market.closes
    days = [d for d, _ in sessions]
    if not days:
        warnings.append("No price history. Sync the NSE database first.")
    elif (at.date() - date.fromisoformat(days[0])).days > 3:
        warnings.append("Latest stored session is over three calendar days old.")
    if len(days) < 21:
        warnings.append(
            "Fewer than 21 stored dates. Volume ratios and prior levels unavailable."
        )
    if any(
        (date.fromisoformat(a) - date.fromisoformat(b)).days > 4
        for a, b in zip(days, days[1:])
    ):
        warnings.append(
            "Gap over four calendar days. Verify holidays and missing files."
        )
    hits = []
    tracked = []
    missing = []
    for s in dict.fromkeys(selected + list(book)):
        if s not in rows:
            missing.append(s)
            continue
        row = rows[s]
        signals = _signals(row, move, multiple, bands.get(s, {}))
        if signals:
            hits.append(
                dict(
                    symbol=s,
                    reasons=signals,
                    explanation=alert_explanation(dict(row, signals=signals)),
                )
            )
        tracked.append(
            dict(
                row,
                signals=signals,
                closes=list(closes[s]),
            )
        )
    if missing:
        warnings.append("No matching NSE close for " + ", ".join(missing))
    portfolio = _positions(book, rows, concentration) if book else None
    if portfolio:
        # Revalue today's book at each close. Never fill a missing price with zero.
        portfolio["trend"] = [
            (
                sum(closes[s][i] * pos["quantity"] for s, pos in book.items())
                if all(s in closes and closes[s][i] is not None for s in book)
                else None
            )
            for i in range(len(days))
        ]
    if portfolio and portfolio["impact"] is None:
        warnings.append(
            "Some prices are missing. Totals that need them are unavailable."
        )
    result = dict(
        generated=at.isoformat(),
        include_portfolio=include_portfolio,
        session=days[0] if days else None,
        previous_session=days[1] if len(days) > 1 else None,
        dates=list(reversed(days)),
        sources=list(dict.fromkeys(source for _, source in sessions)),
        basis="Stored NSE closing prices in rupees. No live feed or adjustments for splits and dividends. Dates may be missing. Research only.",
        thresholds=dict(move_pct=move, volume_multiple=multiple),
        watchlist=selected,
        tracked=tracked,
        missing=missing,
        alerts=hits,
        # Return independent copies. Callers may annotate the result.
        breadth=market.breadth.copy(),
        gainers=[r.copy() for r in market.gainers[:limit]],
        losers=[r.copy() for r in market.losers[:limit]],
        unusual=[
            r.copy() for r in market.volume[:limit] if r["volume_ratio"] >= multiple
        ],
        portfolio=portfolio,
        calendar=_agenda(settings.get("calendar", []), at.date()),
        warnings=warnings,
    )
    result["reader"] = daily_summary(result)
    return result


def describe(report):
    b = report["breadth"]
    reader = report.get("reader") or daily_summary(report)
    lines = [
        reader["headline"],
        reader["detail"],
        report["basis"],
        f'{report["session"] or "No session"} vs {report["previous_session"] or "unavailable"}',
    ]
    p = report["portfolio"]
    if p:
        fresh = report.get("broker")
        if fresh and not fresh["missing"]:
            lines.append(
                f'Broker marks {fresh["oldest"]} to {fresh["newest"]} · ₹{fresh["value"]:,.2f} · gain or loss since purchase ₹{fresh["pnl"]:+,.2f}'
            )
        lines.append(
            f'Value at the close ₹{p["value"]:,.2f} · gain or loss since purchase ₹{p["pnl"]:+,.2f}'
            if p["value"] is not None
            else "Incomplete holdings coverage"
        )
        if p["stress"]:
            lines.append(
                f'10% fall across holdings · hypothetical loss ₹{p["stress"]["market_10"]["loss"]:,.2f}'
            )
        if p["concentrated"]:
            lines.append(
                f'At least {p["concentration_limit_pct"]}% each · '
                + ", ".join(p["concentrated"])
            )
    lines.extend(report["warnings"])
    lines.append(
        f'Market · {b["advances"]} up · {b["declines"]} down · {b["flat"]} flat · {b["unmatched"]} without prior close'
    )
    lines.append("Holdings and watchlist" if p else "Watchlist")
    for row in report["tracked"]:
        delta = row["change_pct"]
        lines.append(
            f'{row["symbol"]} ₹{row["close"]:,.2f} '
            + (f"{delta:+.2f}%" if delta is not None else "—")
            + (" · " + alert_explanation(row) if row["signals"] else "")
        )
    for key, label in [
        ("gainers", "Gainers"),
        ("losers", "Decliners"),
        ("unusual", "Unusual volume"),
    ]:
        lines.append(
            label
            + " · "
            + (
                ", ".join(
                    r["symbol"]
                    + (
                        f' {r["volume_ratio"]:.1f}×'
                        if key == "unusual"
                        else f' {r["change_pct"]:+.2f}%'
                    )
                    for r in report[key]
                )
                or "—"
            )
        )
    lines.extend(
        f'{e["date"]} · {e["symbol"]} · {e["title"]} · {e["source"]}'
        for e in report["calendar"]
    )
    if report["sources"]:
        lines.append("Latest source · " + report["sources"][0])
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", nargs="+")
    parser.add_argument("--no-portfolio", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--sync",
        choices=["nse", "archive"],
        help="Explicitly update the last 7 calendar days first",
    )
    args = parser.parse_args()
    if args.sync:
        import sys

        sync = market_data.sync(market_data.DB, 7, args.sync)
        print(json.dumps(sync), file=sys.stderr)
        if not sync["sessions_in_window"] or any(
            code != "HTTP 404" for code in sync["issues"].values()
        ):
            parser.exit(
                1, "Sync incomplete. Run without --sync for the stored report.\n"
            )
    result = brief(
        market_data.DB,
        desktop(),
        symbols=args.watch,
        include_portfolio=not args.no_portfolio,
    )
    print(json.dumps(result, allow_nan=False) if args.json else describe(result))
