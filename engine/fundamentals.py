"""Comparable reported annual metrics. All rates are fractions."""

from math import isfinite


def ratio(a, b):
    if a is None or b is None or b <= 0:
        return None
    return a / b


def delta(a, b):
    if a is None or b is None:
        return None
    return a - b


def fundamentals(records, price, financial=False):
    """Annual statements keyed by fiscal year, past to present or unsorted."""
    years = sorted(records)
    if not years or not all(type(y) is int for y in years):
        raise ValueError("Fiscal years required")
    if price is not None and (not isfinite(price) or price <= 0):
        raise ValueError("Invalid price")
    if any(
        not isfinite(x) for r in records.values() for x in r.values() if x is not None
    ):
        raise ValueError("Invalid statement")
    y = years[-1]
    now = records[y].get
    prev = records.get(y - 1, {}).get

    def cagr(key):
        n = y - years[0]
        r = ratio(now(key), records[years[0]].get(key))
        return r ** (1 / n) - 1 if n and r is not None and r >= 0 else None

    def avg(key):
        if prev(key) is not None and now(key) is not None:
            return (prev(key) + now(key)) / 2

    pe = ratio(price, now("eps"))
    growth = delta(ratio(now("eps"), prev("eps")), 1)
    out = dict(
        year=y,
        start=years[0],
        revenue_cagr=cagr("revenue"),
        profit_cagr=cagr("profit"),
        eps_growth=growth,
        roe=ratio(now("profit"), avg("equity")),
        pe=pe,
        pb=ratio(price, now("bvps")),
        peg=ratio(pe, 100 * growth if growth is not None else None),
        dividend_yield=ratio(now("dps"), price),
        dilution=delta(ratio(now("shares"), prev("shares")), 1),
    )
    for key in ["promoter", "pledge"] + (
        ["gnpa", "nnpa", "car", "nim", "roa", "provision_coverage"] if financial else []
    ):
        out[key] = now(key)
        out[key + "_change"] = delta(now(key), prev(key))
    if not financial:
        margin = ratio(now("ebit"), now("revenue"))
        out.update(
            roce=ratio(now("ebit"), avg("capital_employed")),
            debt_equity=ratio(now("debt"), now("equity")),
            interest_coverage=ratio(now("ebit"), now("interest")),
            ev_ebitda=ratio(now("ev"), now("ebitda")),
            margin=margin,
            margin_change=delta(margin, ratio(prev("ebit"), prev("revenue"))),
            ocf=now("ocf"),
            fcf=delta(now("ocf"), now("capex")),
        )
    return out
