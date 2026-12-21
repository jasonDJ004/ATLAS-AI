"""Compare dated, sourced NSE/BSE equity snapshots. Rates are fractions."""

from datetime import date
from math import isfinite
import re
from statistics import median
from urllib.parse import urlsplit

from .fundamentals import fundamentals

COMMON = ("pe", "pb", "roe", "eps_growth", "dividend_yield")
METRICS = {
    "company": COMMON + ("roce", "margin", "debt_equity", "ev_ebitda"),
    "lender": COMMON + ("roa", "nim", "gnpa", "nnpa", "car"),
}
MULTIPLES = {"pe", "pb", "debt_equity", "ev_ebitda"}
LABELS = dict(
    pe="P/E",
    pb="P/B",
    roe="ROE",
    eps_growth="EPS growth",
    dividend_yield="Yield",
    roce="ROCE",
    margin="EBIT margin",
    debt_equity="D/E",
    ev_ebitda="EV/EBITDA",
    roa="ROA",
    nim="NIM",
    gnpa="GNPA",
    nnpa="NNPA",
    car="Capital ratio",
)


def annual_row(symbol, records, price, **metadata):
    """Convert an annual fundamentals input into a peer row."""
    values = fundamentals(records, price, financial=metadata.get("model") == "lender")
    return dict(metadata, symbol=symbol, period=f"FY{values['year']}", metrics=values)


def _validated(row):
    symbol = row.get("symbol", "")
    if not re.fullmatch(r"(NSE|BSE):[A-Z0-9][A-Z0-9.&_-]{0,17}", symbol):
        raise ValueError("Invalid exchange symbol")
    for field in ("issuer", "sector", "industry", "period", "basis", "source"):
        value = row.get(field)
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise ValueError("Missing or invalid " + field)
        if value.strip().casefold() in {"unknown", "n/a", "na", "unspecified", "-"}:
            raise ValueError("Unverified " + field)
    if not isinstance(row.get("metrics"), dict):
        raise ValueError("Expected a metrics dictionary")
    if row.get("model") not in METRICS or row["basis"] not in (
        "consolidated",
        "standalone",
    ):
        raise ValueError("Unsupported model or accounting basis")
    url = urlsplit(row["source"])
    if url.scheme != "https" or not url.hostname or url.username is not None:
        raise ValueError("Expected an HTTPS source")
    if not all(isinstance(row.get(k), str) for k in ("published", "as_of")):
        raise ValueError("Missing date")
    if date.fromisoformat(row["published"]) > date.fromisoformat(row["as_of"]):
        raise ValueError("Future disclosure")
    metrics = {}
    for key in METRICS[row["model"]]:
        v = row["metrics"].get(key)
        if v is not None:
            if type(v) not in (int, float) or not isfinite(v):
                raise ValueError("Non-finite or invalid metric")
            if key in ("pe", "pb", "ev_ebitda") and v <= 0:
                v = None
        metrics[key] = v
    return dict(row, metrics=metrics)


def compare_sector(target, universe, *, synthetic=False):
    """Filter a supplied universe before computing unweighted peer medians."""
    main = _validated(target)
    rows = [main]
    excluded = []
    seen = {main["issuer"].strip().casefold()}
    symbols = {main["symbol"]}
    for raw in universe:
        if not isinstance(raw, dict):
            excluded.append(("unknown", "Invalid record"))
            continue
        try:
            row = _validated(raw)
        except (KeyError, TypeError, ValueError) as error:
            excluded.append((raw.get("symbol", "unknown"), str(error)))
            continue
        issuer = row["issuer"].strip().casefold()
        reason = next(
            (
                k
                for k in ("sector", "industry", "model", "as_of", "period", "basis")
                if row[k].strip().casefold() != main[k].strip().casefold()
            ),
            None,
        )
        if row["symbol"] in symbols or issuer in seen:
            reason = "duplicate listing"
        if reason:
            excluded.append((row["symbol"], reason))
            continue
        seen.add(issuer)
        symbols.add(row["symbol"])
        rows.append(row)
    stats = {}
    for key, value in main["metrics"].items():
        valid = [r["metrics"][key] for r in rows[1:] if r["metrics"][key] is not None]
        mid = median(valid) if len(valid) >= 2 else None
        gap = None if value is None or mid is None else value - mid
        stats[key] = dict(count=len(valid), median=mid, gap=gap)
    key = "pb" if main["model"] == "lender" else "pe"
    metric = stats[key]
    premium = metric["gap"] / metric["median"] if metric["gap"] is not None else None
    if premium is None:
        brief = f"{LABELS[key]} comparison unavailable. Check the target and at least two matched peers."
    else:
        brief = (
            f"{main['symbol']} {LABELS[key]} is {main['metrics'][key]:.2f}× versus "
            f"{metric['median']:.2f}× for {metric['count']} matched peers "
            f"(median difference {premium:+.1%})."
        )
    return dict(
        rows=rows,
        excluded=excluded,
        stats=stats,
        primary=key,
        premium=premium,
        brief=("Synthetic demo · " if synthetic else "") + brief,
        synthetic=synthetic,
    )


def cells(report):
    main = report["rows"][0]
    cols = (
        report["primary"],
        "roe",
        "gnpa" if main["model"] == "lender" else "debt_equity",
        "eps_growth",
        "dividend_yield",
    )

    def fmt(key, v):
        return "—" if v is None else (f"{v:.2f}×" if key in MULTIPLES else f"{v:.1%}")

    body = [
        [r["symbol"]] + [fmt(k, r["metrics"][k]) for k in cols] for r in report["rows"]
    ]
    body.append(["Peer median"] + [fmt(k, report["stats"][k]["median"]) for k in cols])
    return [["Stock"] + [LABELS[k] for k in cols]] + body


def markdown(report):
    table = cells(report)
    main = report["rows"][0]
    lines = [
        report["brief"],
        f'{main["as_of"]} · {main["period"]} · {main["basis"]}',
        "",
        " | ".join(table[0]),
        " | ".join(["---"] * len(table[0])),
    ]
    lines.extend(" | ".join(row) for row in table[1:])
    return "\n".join(lines)
