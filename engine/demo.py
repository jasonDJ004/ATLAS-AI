"""Self-contained synthetic example. No personal files, broker or network."""

import json
from .portfolio import holdings
from .what_if import compare


def demo():
    book = holdings([dict(symbol="DEMO1", quantity=5, average=90, sector="IT")])
    cases = compare(
        book,
        {"DEMO1": 100, "DEMO2": 50, "DEMO3": 25},
        300,
        "DEMO2",
        "DEMO3",
        260,
        quantity=5,
        protected=[],
    )
    return {
        "label": "Synthetic demo only | INR | no live data",
        "scenarios": {
            name: dict(
                orders=r["orders"],
                value=round(r["total"], 2),
                cash=round(r["cash"], 2),
                charges=r["charges"],
                loss_on_30pct_crash=r["stress"]["market_30"]["loss"],
            )
            for name, r in cases.items()
            if name != "current"
        },
    }


if __name__ == "__main__":
    print(json.dumps(demo(), indent=2))


def visual_demo(fmt="png"):
    """Render the cash option from the offline fixture, with a synthetic date."""
    from .reporting import visual_brief

    cash_case = demo()["scenarios"]["C"]
    return visual_brief(
        "2026-01-01",
        scenario={"invested_value": cash_case["value"] - cash_case["cash"]},
        synthetic=True,
        fmt=fmt,
    )
