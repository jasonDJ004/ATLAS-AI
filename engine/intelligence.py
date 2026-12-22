"""Research-only reporting on a verified, common close snapshot."""

import argparse
import ctypes as ct
import json
from datetime import date, time
from functools import lru_cache
from statistics import median
from urllib.parse import urlparse

import numpy as np

from .data_provider import now
from .native_stats import library_path
from .research import _stamp, windows
from .screener import screen

PERIODS = (1, 5, 21, 63, 126, 252)
CASES = ("good day", "bad day", "bull", "bear", "sector crash")
GROUPS = ("FII/FPI", "DII", "Mutual funds", "Retail", "Promoters")


@lru_cache
def _native():
    lib = ct.CDLL(str(library_path()))
    vec = np.ctypeslib.ndpointer(np.float64, flags=("C_CONTIGUOUS", "ALIGNED"))
    lib.atlas_history_v1.argtypes = [vec, ct.c_size_t, ct.c_size_t, ct.c_uint, vec]
    lib.atlas_history_v1.restype = ct.c_int
    lib.atlas_ownership_v1.argtypes = [ct.c_double, ct.c_double]
    lib.atlas_ownership_v1.restype = ct.c_double
    return lib


def _run(rows, h, case=0):
    if rows.ndim != 2 or rows.shape[1] != 3:
        raise ValueError("Expected aligned stock, sector and market returns")
    out = np.empty(6)
    if _native().atlas_history_v1(rows, len(rows), h, case, out):
        raise ValueError("Invalid or extreme return history")
    return [None if np.isnan(x) else round(float(x), 8) for x in out]


def _ownership(filings, at, symbols):
    latest = {}
    for f in filings:
        stamp = _stamp(f["disclosed"])
        if stamp > at or f["symbol"] not in symbols:
            continue
        period = date.fromisoformat(f["period"])
        source = urlparse(f["source"])
        if (
            period > stamp.date()
            or (period.month, period.day) not in ((3, 31), (6, 30), (9, 30), (12, 31))
            or source.scheme != "https"
            or not source.hostname
            or f["group"] not in GROUPS
            or type(f["pct"]) not in (float, int)
            or not 0 <= f["pct"] <= 100
        ):
            raise ValueError("Invalid quarterly disclosure")
        key = (f["group"], f["symbol"])
        q = period.year * 4 + period.month // 3
        history = latest.setdefault(key, {})
        if q not in history or stamp > history[q][0]:
            history[q] = (stamp, f)
        elif stamp == history[q][0] and f != history[q][1]:
            raise ValueError("Conflicting filings")
    result = {g: [] for g in GROUPS}
    for (group, symbol), history in latest.items():
        q = max(history)
        current = history[q][1]
        previous = history[q - 1][1] if q - 1 in history else None
        delta = (
            None
            if previous is None
            else round(_native().atlas_ownership_v1(current["pct"], previous["pct"]), 6)
        )
        result[group].append(
            dict(symbol=symbol, current=current, previous=previous, change_pp=delta)
        )
    for group, items in result.items():
        items.sort(key=lambda r: r["symbol"])
        result[group] = dict(holdings=sorted(items, key=lambda r: -r["current"]["pct"]))
        for name, sign in (("increases", 1), ("reductions", -1)):
            ranked = sorted(items, key=lambda r: -sign * (r["change_pp"] or 0))
            result[group][name] = [
                r["symbol"] for r in ranked if sign * (r["change_pp"] or 0) > 0
            ]
    return result


def _events(events, at, symbol, sector, days, rows):
    grouped = windows(events, at)
    seen = set()
    news = []
    for e in grouped["30d"] + grouped["upcoming30d"]:
        key = (e["source"], e["event"], e["disclosed"])
        if key in seen or not (
            e["scope"] == "market"
            or symbol in e["stocks"]
            or (e["scope"] == "sector" and sector == e.get("sector"))
        ):
            continue
        seen.add(key)
        stamp = _stamp(e["disclosed"])
        i = next(
            (
                i
                for i, d in enumerate(days)
                if d > stamp.date()
                or (d == stamp.date() and stamp.time() < time(15, 30))
            ),
            None,
        )
        reaction = None
        if rows is not None and i and _stamp(e["date"]) <= at:
            reaction = dict(
                session=days[i].isoformat(),
                stock=rows[i - 1, 0],
                sector=rows[i - 1, 1],
                market=rows[i - 1, 2],
            )
        news.append(dict(event=e, observed=reaction))
    return news


def _reactions(news):
    """Count each reaction session once per analyst-assigned direction."""
    result = {}
    for direction in ("positive", "negative", "neutral"):
        observations = {
            item["observed"]["session"]: item["observed"]
            for item in news
            if item["observed"] and item["event"]["impact"] == direction
        }
        if observations:
            result[direction] = dict(
                sessions=len(observations),
                **{
                    key: median(row[key] for row in observations.values())
                    for key in ("stock", "sector", "market")
                },
            )
    return result


def _history(stock, universe, days):
    def closes(s):
        if not s.get("closes"):
            return None
        prices = np.asarray(s["closes"], dtype=float)
        if (
            prices.shape != (len(days),)
            or not np.isfinite(prices).all()
            or (prices <= 0).any()
        ):
            raise ValueError("Expected positive closes aligned with sessions")
        return prices

    own = closes(stock)
    sector = closes({"closes": stock.get("sector_closes")})
    market = closes({"closes": universe.get("nifty50")})
    if any(x is None for x in (own, sector, market)) or len(days) < 2:
        return None, {}, {}
    prices = np.column_stack([own, sector, market])
    rows = np.ascontiguousarray(prices[1:] / prices[:-1] - 1)
    peers = {}
    seen = {stock.get("issuer") or stock["symbol"]}
    for other in universe["stocks"]:
        issuer = other.get("issuer") or other["symbol"]
        if (
            issuer in seen
            or other["sector"] != stock["sector"]
            or not stock.get("industry")
            or other.get("industry") != stock["industry"]
        ):
            continue
        values = closes(other)
        if values is not None:
            peers[other["symbol"]] = values
            seen.add(issuer)
    periods = {}
    for h in PERIODS:
        if h > len(rows):
            continue
        r, b, m, dd, vol, beta = _run(rows, h)
        comparison = {
            k: float(p[-1] / p[-1 - h] - 1) for k, p in peers.items() if p is not None
        }
        weight = stock.get("sector_weights", {}).get(days[-1 - h].isoformat())
        if weight is not None and not 0 <= weight <= 1:
            raise ValueError("Invalid index weight")
        periods[h] = dict(
            stock=r,
            sector=b,
            nifty50=m,
            excess_sector=r - b,
            excess_market=r - m,
            max_drawdown=dd,
            annual_volatility=vol,
            sector_beta=beta,
            peers=comparison,
            peer_median=median(comparison.values()) if len(comparison) >= 2 else None,
            estimated_contribution=None if weight is None else weight * r,
        )
    simulations = {}
    for case, name in enumerate(CASES, 1):
        simulations[name] = {}
        for h in (1, 5, 20, 60):
            n, lo, mid, hi, loss, dd = (
                _run(rows, h, case) if len(rows) >= h else (0,) * 6
            )
            simulations[name][h] = dict(
                windows=int(n),
                **(
                    dict(
                        p05=lo,
                        median=mid,
                        p95=hi,
                        loss_probability=loss,
                        worst_drawdown=dd,
                    )
                    if n >= 10
                    else dict(warning="Insufficient history")
                ),
            )
    return rows, periods, simulations


def analyze(snapshot, symbols=None):
    """None selects the top five. Explicit symbols retain all exclusion warnings."""
    at = _stamp(snapshot["as_of"])
    if at > now():
        raise ValueError("Future snapshot")
    days = [date.fromisoformat(d) for d in snapshot.get("sessions", [])]
    if days != sorted(set(days)) or (
        days
        and (
            days[-1] > at.date() or (days[-1] == at.date() and at.time() < time(15, 30))
        )
    ):
        raise ValueError("Use completed, ordered sessions")
    stocks = {s["symbol"]: s for s in snapshot["stocks"]}
    candidates = []
    for s in snapshot["stocks"]:
        q = s.get("quote")
        if q and q.get("timestamp") and _stamp(q["timestamp"]) > at:
            q = None
        candidates.append(dict(s, components=s.get("components", {}), quote=q))
    ranking = screen(
        candidates, limit=5 if symbols is None else max(1, len(stocks)), backend="rust"
    )
    scores = {r["symbol"]: r for r in ranking["shortlist"]}
    selected = list(scores) if symbols is None else list(dict.fromkeys(symbols))
    if symbols is not None and (not selected or set(selected) - stocks.keys()):
        raise ValueError("Unknown or empty manual selection")
    reports = {}
    for symbol in selected:
        s = stocks[symbol]
        rows, periods, simulations = _history(s, snapshot, days)
        score = scores.get(symbol)
        factors = (
            sorted(score["components"], key=score["components"].get, reverse=True)
            if score
            else []
        )
        news = _events(snapshot.get("events", []), at, symbol, s["sector"], days, rows)
        reports[symbol] = dict(
            sector=s["sector"],
            screen=score,
            strongest=factors[:2],
            weakest=factors[-2:],
            evidence=s.get("evidence", {}),
            risks=s.get("risks", []),
            periods=periods,
            missing_sessions=[h for h in PERIODS if h not in periods],
            simulations=simulations,
            news=news,
            reactions=_reactions(news),
        )
    return dict(
        as_of=at.isoformat(),
        mode="auto" if symbols is None else "manual",
        sources=snapshot.get("sources", []),
        last_close=days[-1].isoformat() if days else None,
        stocks=reports,
        excluded=ranking["excluded"],
        ownership=_ownership(snapshot.get("filings", []), at, stocks),
    )


def markdown(report):
    def pct(x):
        return "—" if x is None else f"{x:.2%}"

    def line(*cells):
        return (
            "| "
            + " | ".join(str(v).replace("|", "/").replace("\n", " ") for v in cells)
            + " |"
        )

    out = [
        "# ATLAS research · " + report["mode"],
        f'As of {report["as_of"]} · last completed close {report["last_close"] or "unavailable"}',
        "Historical scenarios are conditional estimates. News reactions show association only.",
        "Sources · " + ", ".join(report["sources"]),
    ]
    for row in report["excluded"]:
        out.append(f'- {row["symbol"]} excluded from ranking — {row["reason"]}')
    for symbol, s in report["stocks"].items():
        out.append(f'## {symbol} · {s["sector"]}')
        if s["screen"]:
            score = s["screen"]
            out.extend(
                [
                    f'Score {score["score"]}/100 · INR {score["price"]} · {score["source"]} · {score["timestamp"]}',
                    "Highest grades · "
                    + ", ".join(s["strongest"])
                    + " · Lowest grades · "
                    + ", ".join(s["weakest"]),
                ]
            )
        else:
            out.append("Manual review only · ineligible for ranking")
        for factor, note in s["evidence"].items():
            out.append(f"- {factor} — {note}")
        out.append("Risks · " + (", ".join(s["risks"]) or "No risk notes supplied"))
        if s["missing_sessions"]:
            out.append("Missing lookbacks (sessions) · " + str(s["missing_sessions"]))
        if s["periods"]:
            out.extend(
                [
                    "",
                    "| Sessions | Stock | Sector | Nifty 50 | vs sector | vs market | Peer median | Drawdown | Ann. vol | Sector beta | Contribution |",
                    "|---|---|---|---|---|---|---|---|---|---|---|",
                ]
            )
            for h, p in s["periods"].items():
                out.append(
                    line(
                        h,
                        *(
                            pct(p[k])
                            for k in (
                                "stock",
                                "sector",
                                "nifty50",
                                "excess_sector",
                                "excess_market",
                                "peer_median",
                                "max_drawdown",
                                "annual_volatility",
                            )
                        ),
                        p["sector_beta"] if p["sector_beta"] is not None else "—",
                        pct(p["estimated_contribution"]),
                    )
                )
            for h, p in s["periods"].items():
                out.append(
                    f"\nPeers over {h} sessions · "
                    + (
                        ", ".join(f"{k} {pct(v)}" for k, v in p["peers"].items())
                        or "unavailable"
                    )
                )
            out.extend(
                [
                    "",
                    "### Historical scenarios · 10,000 draws",
                    "| Scenario | Sessions | Windows | P05 | Median | P95 | Loss chance | Worst drawdown |",
                    "|---|---|---|---|---|---|---|---|",
                ]
            )
            for name, paths in s["simulations"].items():
                for h, p in paths.items():
                    out.append(
                        line(
                            name,
                            h,
                            p["windows"],
                            p.get("warning", pct(p.get("p05"))),
                            *(
                                pct(p.get(k))
                                for k in (
                                    "median",
                                    "p95",
                                    "loss_probability",
                                    "worst_drawdown",
                                )
                            ),
                        )
                    )
        out.append("\n### News")
        if not s["news"]:
            out.append("No matching disclosures supplied in the event windows.")
        for direction, values in s["reactions"].items():
            out.append(
                f'- {direction.title()} news · median over {values["sessions"]} session(s) · stock {pct(values["stock"])} · sector {pct(values["sector"])} · Nifty 50 {pct(values["market"])}'
            )
        for item in s["news"]:
            e = item["event"]
            out.append(
                f'- {e["disclosed"]} · {e["scope"]} · {e["event"]} ({e["impact"]}, severity {e["severity"]}, confidence {e["confidence"]}) — {e["mechanism"]}. Short term {e["short"]}. Long term {e["long"]}. {e["source"]}'
            )
            r = item["observed"]
            if r:
                out.append(
                    f'  - {r["session"]} close-to-close · stock {pct(r["stock"])} · sector {pct(r["sector"])} · Nifty 50 {pct(r["market"])}'
                )
    out.append("## Quarterly ownership · all supplied stocks")
    for group, g in report["ownership"].items():
        out.append("### " + group)
        if not g["holdings"]:
            out.append("No filing supplied.")
        for direction in ("increases", "reductions"):
            if g[direction]:
                out.append(direction.title() + " · " + ", ".join(g[direction]))
        for row in g["holdings"]:
            f = row["current"]
            prev = row["previous"]
            change = (
                f'previous {prev["pct"]}% ({prev["period"]}, {prev["source"]}), {row["change_pp"]:+.2f} pp'
                if prev
                else "previous quarter unavailable"
            )
            names = ", ".join(f.get("names", [])) or "names unavailable"
            out.append(
                f'- {row["symbol"]} · {f["period"]} · {f["pct"]}% · {change} · {names} · {f["source"]}'
            )
    return "\n".join(out)


def main():
    from .storage import checked

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot")
    parser.add_argument("--symbols", nargs="+")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = analyze(
        json.loads(checked(args.snapshot).read_text(encoding="utf8")), args.symbols
    )
    print(
        json.dumps(report, indent=2, allow_nan=False) if args.json else markdown(report)
    )


if __name__ == "__main__":
    main()
