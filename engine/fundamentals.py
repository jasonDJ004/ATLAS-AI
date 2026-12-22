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


def dcf(fcf0, growth, terminal_growth, wacc, years=5, net_debt=0.0, shares=1.0, backend="auto"):
    """2-stage DCF intrinsic value using Rust when enabled, with pure-Python fallback."""
    from . import native_stats

    rust = native_stats.dcf(
        fcf0, growth, terminal_growth, wacc, years=years, net_debt=net_debt, shares=shares, backend=backend
    )
    if rust is not None:
        return rust
    if (
        fcf0 <= 0
        or shares <= 0
        or not 1 <= int(years) <= 20
        or not (0 < wacc < 1)
        or not (-0.2 < terminal_growth < wacc)
        or not (-0.95 < growth < 5.0)
    ):
        raise ValueError("Invalid DCF inputs")
    pv_stage = 0.0
    fcf = float(fcf0)
    disc = 1.0
    for _ in range(int(years)):
        fcf *= 1.0 + growth
        disc *= 1.0 + wacc
        pv_stage += fcf / disc
    pv_terminal = (fcf * (1.0 + terminal_growth) / (wacc - terminal_growth)) / disc
    ev = pv_stage + pv_terminal
    equity = ev - float(net_debt)
    return dict(
        pv_stage=pv_stage,
        pv_terminal=pv_terminal,
        enterprise_value=ev,
        equity_value=equity,
        per_share_value=equity / float(shares),
    )


def reverse_dcf(price, fcf0, terminal_growth, wacc, years=5, net_debt=0.0, shares=1.0, backend="auto"):
    """Solve market-implied FCF growth rate embedded in `price`."""
    from . import native_stats

    rust = native_stats.reverse_dcf(
        price, fcf0, terminal_growth, wacc, years=years, net_debt=net_debt, shares=shares, backend=backend
    )
    if rust is not None:
        return rust
    if not isfinite(price) or price <= 0:
        raise ValueError("Invalid price")
    lo, hi = -0.35, 0.80
    v_lo = dcf(fcf0, lo, terminal_growth, wacc, years, net_debt, shares, backend="python")["per_share_value"]
    v_hi = dcf(fcf0, hi, terminal_growth, wacc, years, net_debt, shares, backend="python")["per_share_value"]
    if price < v_lo or price > v_hi:
        raise ValueError("Price out of DCF bracket")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        v_mid = dcf(fcf0, mid, terminal_growth, wacc, years, net_debt, shares, backend="python")["per_share_value"]
        if abs(v_mid - price) <= 1e-8 * max(1.0, price):
            return mid
        if v_mid < price:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def ddm(dps0, growth, terminal_growth, coe, years=5, backend="auto"):
    """Gordon / 2-stage Dividend Discount Model for banks/PSUs/utilities."""
    from . import native_stats

    rust = native_stats.ddm(dps0, growth, terminal_growth, coe, years=years, backend=backend)
    if rust is not None:
        return rust
    if dps0 <= 0 or not 0 <= int(years) <= 20 or not (0 < coe < 1) or terminal_growth >= coe:
        raise ValueError("Invalid DDM inputs")
    if int(years) == 0:
        return float(dps0) * (1.0 + terminal_growth) / (coe - terminal_growth)
    pv = 0.0
    div = float(dps0)
    disc = 1.0
    for _ in range(int(years)):
        div *= 1.0 + growth
        disc *= 1.0 + coe
        pv += div / disc
    return pv + (div * (1.0 + terminal_growth) / (coe - terminal_growth)) / disc


def piotroski_f(values, backend="auto"):
    """Piotroski F-Score (0..9) across profitability, leverage/liquidity, and efficiency."""
    from . import native_stats

    rust = native_stats.piotroski_f(values, backend=backend)
    if rust is not None:
        return rust
    if len(values) != 14 or any(not isfinite(x) for x in values):
        raise ValueError("Expected 14 finite floats for Piotroski F-Score")
    inp = values
    prof = int(inp[0] > 0) + int(inp[2] > 0) + int(inp[0] > inp[1]) + int(inp[2] > inp[3])
    lev = int(inp[4] < inp[5]) + int(inp[6] > inp[7]) + int(inp[8] <= inp[9])
    eff = int(inp[10] > inp[11]) + int(inp[12] > inp[13])
    return dict(score=prof + lev + eff, profitability=prof, leverage_liquidity=lev, efficiency=eff)


def altman_z(
    working_capital, retained_earnings, ebit, market_cap, revenue, total_assets, total_liabilities, backend="auto"
):
    """Altman Z-Score distress zone classifier (Safe / Grey / Distress)."""
    from . import native_stats

    rust = native_stats.altman_z(
        working_capital, retained_earnings, ebit, market_cap, revenue, total_assets, total_liabilities, backend=backend
    )
    if rust is not None:
        return rust
    if total_assets <= 0 or total_liabilities <= 0:
        raise ValueError("Assets and liabilities must be positive")
    z = (
        1.2 * (working_capital / total_assets)
        + 1.4 * (retained_earnings / total_assets)
        + 3.3 * (ebit / total_assets)
        + 0.6 * (market_cap / total_liabilities)
        + 1.0 * (revenue / total_assets)
    )
    zone = "distress" if z < 1.81 else ("grey" if z <= 2.99 else "safe")
    return dict(z_score=z, zone=zone)


def beneish_m(ratios, backend="auto"):
    """Beneish M-Score earnings-manipulation screening flag (flag=True if M > -1.78)."""
    from . import native_stats

    rust = native_stats.beneish_m(ratios, backend=backend)
    if rust is not None:
        return rust
    if len(ratios) != 8 or any(not isfinite(x) for x in ratios):
        raise ValueError("Expected 8 finite ratios for Beneish M-Score")
    r = ratios
    m = (
        -4.84
        + 0.92 * r[0]
        + 0.528 * r[1]
        + 0.404 * r[2]
        + 0.892 * r[3]
        + 0.115 * r[4]
        - 0.172 * r[5]
        + 4.679 * r[7]
        - 0.327 * r[6]
    )
    return dict(m_score=m, flag=m > -1.78)


def cash_quality(ocf, ebitda, net_income, working_capital_days=None):
    """Detect earnings-vs-cash-flow divergence and stretched working capital."""
    ocf_ebitda = ratio(ocf, ebitda)
    ocf_pat = ratio(ocf, net_income)
    flags = []
    if ocf is not None and net_income is not None and net_income > 0 and ocf < 0:
        flags.append(f"Negative operating cash flow ({ocf:+.2f}) despite positive profit ({net_income:.2f})")
    elif ocf_pat is not None and ocf_pat < 0.6:
        flags.append(f"Weak cash conversion: OCF/PAT = {ocf_pat:.2f} (< 0.60)")
    if working_capital_days is not None and working_capital_days > 150:
        flags.append(f"Stretched working capital cycle: {working_capital_days:.0f} days (> 150)")
    return dict(
        ocf_ebitda=ocf_ebitda,
        ocf_pat=ocf_pat,
        working_capital_days=working_capital_days,
        flags=flags,
    )
