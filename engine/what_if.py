"""Immutable mark-to-market scenarios. Positive orders buy, negative orders sell."""

from copy import deepcopy
from .data_provider import read
from .portfolio import number, shares
from .position_sizing import affordable
from .transaction_costs import charges
from .risk_analysis import risk, score
from .stress_testing import stress
from .monte_carlo import simulate, simulate_many


def scenario(
    book,
    quotes,
    cash,
    orders=None,
    *,
    prices=None,
    sectors=None,
    protected=None,
    contribution=0,
    ratings=None,
    rates=None,
    _cases=None,
    **simulation
):
    protected = (
        read("memory/investment_profile.json")["protected"]
        if protected is None
        else protected
    )
    blocked = {s.upper().split(":")[-1] for s in protected}
    qty = {k: v["quantity"] for k, v in book.items()}
    sectors = {**{k: v["sector"] for k, v in book.items()}, **(sectors or {})}
    cash = number(cash) + number(contribution)
    fees = 0
    for s, d in (orders or {}).items():
        if not d:
            continue
        shares(abs(d))
        if not number(quotes[s]):
            raise ValueError("Missing price")
        if d < 0 and s.upper().split(":")[-1] in blocked:
            raise ValueError("Protected holding")
        qty[s] = qty.get(s, 0) + d
        if qty[s] < 0:
            raise ValueError("Insufficient shares")
        fee = charges(d, quotes[s], (rates or {}).get(s))
        fees += fee
        cash -= d * number(quotes[s]) + fee
    if cash < -1e-8:
        raise ValueError("Insufficient cash")
    cash = max(cash, 0)
    values = {k: n * number(quotes[k]) for k, n in qty.items() if n}
    if any(v <= 0 for v in values.values()):
        raise ValueError("Missing price")
    total = sum(values.values()) + cash
    weights = {k: v / total for k, v in values.items()}
    groups = {}
    for k, w in weights.items():
        label = sectors.get(k) or "Unknown"
        groups[label] = groups.get(label, 0) + w
    limits = read("config/risk_limits.json")
    components = {}
    for key in limits:
        inputs = ratings or {}
        if all(inputs.get(k, {}).get(key) is not None for k in weights):
            components[key] = sum(w * inputs[k][key] for k, w in weights.items())
    components["concentration"] = min(100, 200 * max(weights.values(), default=0))
    result = dict(
        total=total,
        invested_value=sum(values.values()),
        cash=cash,
        charges=fees,
        contribution=contribution,
        orders=orders or {},
        weights=weights,
        sectors=groups,
        stock_count=len(values),
        hhi=sum(w * w for w in weights.values()),
        stress=stress(values, sectors, cash),
        risk=None,
        simulation=None,
    )
    if prices is not None:
        metrics = risk(values, prices, cash)
        components["volatility"] = min(100, 250 * metrics["volatility"])
        result["risk"] = metrics
        if _cases is None:
            result["simulation"] = simulate(
                values, prices, cash, entry_fees=fees, **simulation
            )
        else:
            _cases.append((values, cash, fees))
    result["risk_score"] = score(components, limits) if total else None
    return result


def compare(
    book,
    quotes,
    cash,
    target,
    alternative,
    budget,
    quantity=None,
    contribution=0,
    *,
    prices=None,
    sectors=None,
    protected=None,
    ratings=None,
    rates=None,
    **simulation
):
    if target == alternative:
        raise ValueError("Choose a distinct alternative")
    if number(budget) > number(cash) + number(contribution):
        raise ValueError("Insufficient cash")

    cases = []

    def run(orders, extra):
        return scenario(
            book,
            quotes,
            cash,
            orders,
            contribution=extra,
            prices=prices,
            sectors=sectors,
            protected=protected,
            ratings=ratings,
            rates=rates,
            _cases=cases,
        )

    out = {"current": run({}, 0)}
    if number(contribution):
        out["C"] = run({}, contribution)
    for option, s in [("A", target), ("B", alternative)]:
        max_n = affordable(budget, quotes[s], (rates or {}).get(s))
        n = shares(quantity) if option == "A" and quantity is not None else max_n
        if n > max_n:
            raise ValueError("Insufficient budget including charges")
        out[option] = run({s: n}, contribution)
    if prices is not None:
        reports = simulate_many(cases, prices, **simulation)
        for item, report in zip(out.values(), reports, strict=True):
            item["simulation"] = report
    if "C" not in out:
        out["C"] = deepcopy(out["current"])
    return out
