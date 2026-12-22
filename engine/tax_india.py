"""Indian equity delivery STCG/LTCG FIFO capital-gains estimator (research-only).

Default rates reflect post-FY24 Union Budget listed equity delivery rules:
- STCG (< 365 days): 20.0%
- LTCG (>= 365 days): 12.5% on aggregate annual LTCG above ₹1,25,000 exemption.

Always verify exact tax liability with a qualified CA / Form 26AS / AIS.
"""

from __future__ import annotations

from datetime import date
from math import isfinite
from typing import Any

STCG_RATE = 0.20
LTCG_RATE = 0.125
LTCG_EXEMPTION_INR = 125_000.0


def _parse_day(val: str | date) -> date:
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val)[:10])


def estimate_sale_tax(
    lots: list[dict[str, Any]],
    sell_qty: int | float,
    sell_price: float,
    sell_date: str | date,
    *,
    prior_ltcg_ytd: float = 0.0,
    stcg_rate: float = STCG_RATE,
    ltcg_rate: float = LTCG_RATE,
    ltcg_exemption: float = LTCG_EXEMPTION_INR,
    fees: float = 0.0,
) -> dict[str, Any]:
    """FIFO capital-gains estimate for a proposed Indian equity delivery sale."""
    if not isfinite(sell_qty) or sell_qty <= 0:
        raise ValueError("sell_qty must be positive")
    if not isfinite(sell_price) or sell_price <= 0:
        raise ValueError("sell_price must be positive")
    if not isfinite(prior_ltcg_ytd) or not isfinite(fees) or fees < 0:
        raise ValueError("Invalid prior_ltcg_ytd or fees")

    s_date = _parse_day(sell_date)
    ordered = sorted(lots, key=lambda l: _parse_day(l["buy_date"]))
    remaining = float(sell_qty)
    st_gain = 0.0
    lt_gain = 0.0
    cost_basis = 0.0
    breakdown: list[dict[str, Any]] = []

    for lot in ordered:
        if remaining <= 1e-12:
            break
        l_qty = float(lot["qty"])
        l_price = float(lot["buy_price"])
        if l_qty <= 0 or not isfinite(l_price) or l_price < 0:
            raise ValueError("Invalid lot qty or buy_price")
        b_date = _parse_day(lot["buy_date"])
        if b_date > s_date:
            raise ValueError("Lot buy_date cannot be after sell_date")
        take = min(remaining, l_qty)
        days = (s_date - b_date).days
        cost = take * l_price
        proceeds = take * sell_price
        gain = proceeds - cost
        bucket = "LTCG" if days >= 365 else "STCG"
        if bucket == "LTCG":
            lt_gain += gain
        else:
            st_gain += gain
        cost_basis += cost
        breakdown.append(
            {
                "buy_date": b_date.isoformat(),
                "qty": round(take, 4),
                "holding_days": days,
                "bucket": bucket,
                "cost": round(cost, 2),
                "proceeds": round(proceeds, 2),
                "gain": round(gain, 2),
            }
        )
        remaining -= take

    if remaining > 1e-9:
        raise ValueError(f"Insufficient lot quantity to match sell_qty={sell_qty}")

    gross_proceeds = float(sell_qty) * float(sell_price)
    net_gain_before_tax = gross_proceeds - cost_basis - fees
    # Allocate fees proportionally across gain buckets (conservative simple split)
    total_abs = abs(st_gain) + abs(lt_gain)
    st_fee = fees * (abs(st_gain) / total_abs) if total_abs > 0 else fees
    lt_fee = fees - st_fee
    adj_st = st_gain - st_fee
    adj_lt = lt_gain - lt_fee

    st_tax = max(0.0, adj_st) * stcg_rate
    exemption_left = max(0.0, ltcg_exemption - max(0.0, prior_ltcg_ytd))
    taxable_lt = max(0.0, max(0.0, adj_lt) - exemption_left)
    lt_tax = taxable_lt * ltcg_rate
    total_tax = st_tax + lt_tax

    return {
        "gross_proceeds": round(gross_proceeds, 2),
        "cost_basis": round(cost_basis, 2),
        "fees": round(fees, 2),
        "stcg_gain": round(adj_st, 2),
        "ltcg_gain": round(adj_lt, 2),
        "ltcg_exemption_used": round(min(max(0.0, adj_lt), exemption_left), 2),
        "stcg_tax": round(st_tax, 2),
        "ltcg_tax": round(lt_tax, 2),
        "estimated_tax": round(total_tax, 2),
        "post_tax_proceeds": round(gross_proceeds - fees - total_tax, 2),
        "net_gain_after_tax": round(net_gain_before_tax - total_tax, 2),
        "lots": breakdown,
    }
