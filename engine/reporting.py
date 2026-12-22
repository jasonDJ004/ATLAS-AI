import json
from .storage import checked, ensure_private, private_dir, write_private
from .data_provider import ROOT, now, read


def save(markdown, values=None):
    path = ROOT / "reports" / now().strftime("atlas-%Y%m%d-%H%M%S-%f")
    private_dir(path.parent)
    write_private(path.with_suffix(".md"), markdown)
    if values:
        from .visuals import render_2d_html

        points = [
            dict(
                symbol=str(k),
                issuer=str(k),
                primary=round(float(v), 4),
                roe_pct=0.0,
                risk_val=0.0,
            )
            for k, v in values.items()
        ]
        payload = dict(
            kind="peers",
            title="Portfolio Allocation (INR)",
            as_of=now().strftime("%d %b %Y"),
            synthetic=False,
            format="html",
            interactive_2d=True,
            data=dict(
                symbol="",
                industry="Portfolio",
                primary_key="value",
                primary_label="Market value (INR)",
                risk_label="Weight",
                median_primary=None,
                premium=None,
                points=points,
                subtitle="Private local portfolio allocation snapshot (no PNG/PDF export).",
                footnote="Research only · Generated locally in INR.",
            ),
        )
        write_private(path.with_suffix(".html"), render_2d_html(payload))
    return path.with_suffix(".md")


def log(kind, **fields):
    if kind not in {"decisions", "risk_history", "lessons"}:
        raise ValueError(kind)
    if (
        kind == "decisions"
        and not {
            "symbol",
            "action",
            "reference_price",
            "rationale",
            "risks",
            "review_date",
            "assumptions",
        }
        <= fields.keys()
    ):
        raise ValueError("Incomplete decision")
    with ensure_private(ROOT / "memory" / (kind + ".jsonl")).open(
        "a", encoding="utf-8"
    ) as f:
        f.write(
            json.dumps(dict(fields, timestamp=now().isoformat()), allow_nan=False)
            + "\n"
        )


def protect(symbol):
    path = ROOT / "memory/investment_profile.json"
    profile = read(path)
    profile["protected"] = sorted(set(profile["protected"] + [symbol.upper()]))
    write_private(path, json.dumps(profile, indent=2))


def review(prices, records=None, benchmark="NIFTY"):
    """Adjusted closes indexed by IST trading date. First close strictly after call."""
    import pandas as pd

    if records is None:
        records = [
            json.loads(x)
            for x in checked(ROOT / "memory/decisions.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
    rows = []
    pending = []
    if not prices.index.is_unique or not prices.index.is_monotonic_increasing:
        raise ValueError("Unsorted dates")
    for r in records:
        s = r["symbol"]
        deadline = pd.Timestamp(r["review_date"]).date()
        direction = {
            "BUY": 1,
            "ACCUMULATE": 1,
            "SELL": -1,
            "REDUCE": -1,
            "AVOID": -1,
        }.get(r["action"])
        if not direction:
            continue
        if (
            deadline >= now().date()
            or s not in prices
            or benchmark not in prices
            or prices.empty
            or prices.index[-1].date() < deadline
        ):
            pending.append(r)
            continue
        start = pd.Timestamp(r["timestamp"]).tz_convert("Asia/Kolkata").date()
        frame = prices.loc[
            (prices.index.date > start) & (prices.index.date <= deadline),
            [s, benchmark],
        ]
        if len(frame) < 2 or frame.isna().any().any() or (frame <= 0).any().any():
            pending.append(r)
            continue
        path = frame / frame.iloc[0] - 1
        ret, b = path.iloc[-1]
        rows.append(
            dict(
                symbol=s,
                action=r["action"],
                start=str(frame.index[0]),
                end=str(frame.index[-1]),
                return_stock=ret,
                relative=ret - b,
                success=bool(direction * (ret - b) > 0),
                adverse=min(0, (direction * path[s]).min()),
                thesis=r.get("rationale"),
            )
        )
    return dict(
        rows=rows,
        pending=len(pending),
        successful=sum(x["success"] for x in rows),
        unsuccessful=sum(not x["success"] for x in rows),
        **{
            k: sum(x[k] for x in rows) / len(rows) if rows else None
            for k in ("return_stock", "relative")
        },
    )


def visual_brief(as_of, *, scenario=None, stock=None, fmt="html", synthetic=False):
    """Return one live interactive 2D HTML chart from an existing analysis without rerunning models."""
    from . import visuals

    if (scenario is None) == (stock is None):
        raise ValueError("Provide exactly one scenario or stock")
    if scenario is not None:
        chart = visuals.stress(
            as_of, scenario["invested_value"], fmt=fmt, synthetic=synthetic
        )
        loss = chart["scenarios"][-1]["inr"]
        line = f"A 30% fall would cost ₹{loss:,.2f} on ₹{chart['reference']:,.2f} invested, with cash unchanged."
    else:
        chart = visuals.valuation(
            stock["symbol"],
            as_of,
            stock["price"],
            stock["eps"],
            stock["multiples"],
            fmt=fmt,
            synthetic=synthetic,
        )
        low, base, high = chart["scenarios"]
        line = (
            f"{stock['symbol']} at ₹{chart['reference']:,.2f}. "
            f"Three illustrative values are ₹{low['inr']:,.2f}, ₹{base['inr']:,.2f} "
            f"and ₹{high['inr']:,.2f}."
        )
    prefix = "Synthetic demo · " if synthetic else ""
    return {**chart, "brief": f"{prefix}{chart['as_of']} · {line}"}
