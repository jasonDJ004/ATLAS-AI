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


def visual_demo(fmt="html"):
    """Render the cash option from the offline fixture, with a synthetic date."""
    from .reporting import visual_brief

    cash_case = demo()["scenarios"]["C"]
    return visual_brief(
        "2026-01-01",
        scenario={"invested_value": cash_case["value"] - cash_case["cash"]},
        synthetic=True,
        fmt=fmt,
    )


def peer_demo():
    """Offline sample, never used as live market evidence."""
    from .peers import compare_sector

    def fixture(i, pe, roe, debt, growth):
        return dict(
            symbol=f"NSE:DEMO{i}",
            issuer=f"Example {i}",
            sector="Materials",
            industry="Mining",
            model="company",
            basis="consolidated",
            period="FY2025",
            as_of="2025-06-30",
            published="2025-05-15",
            source="https://example.invalid",
            metrics=dict(
                pe=pe, roe=roe, debt_equity=debt, eps_growth=growth, dividend_yield=0.02
            ),
        )

    return compare_sector(
        fixture(1, 8, 0.23, 0.2, 0.12),
        [
            fixture(2, 11, 0.17, 0.6, 0.05),
            fixture(3, 9, 0.10, 0.9, -0.03),
            fixture(4, 13, 0.26, 0.35, 0.16),
        ],
        synthetic=True,
    )


def candle_demo(fmt="html"):
    """Seeded fictional OHLCV, independent of all personal state."""
    import numpy as np
    import pandas as pd
    from .candles import candles

    rng = np.random.default_rng(37)
    dates = pd.bdate_range("2025-01-01", periods=310)
    close = 125 * np.exp(np.cumsum(rng.normal(0.001, 0.016, len(dates))))
    opening = np.r_[125, close[:-1]] * rng.uniform(0.993, 1.007, len(dates))
    df = pd.DataFrame(
        dict(
            open=opening,
            close=close,
            high=np.maximum(opening, close) * rng.uniform(1.001, 1.014, len(dates)),
            low=np.minimum(opening, close) * rng.uniform(0.986, 0.999, len(dates)),
            volume=rng.integers(100000, 1500000, len(dates)),
        ),
        index=dates,
    )
    return candles(
        "NSE:DEMO",
        df,
        source="ATLAS   /   Fictional OHLCV example",
        synthetic=True,
        fmt=fmt,
    )
