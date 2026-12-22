"""Illustrative shock tests, independent of the historical distribution."""

import os
from .risk_analysis import validate


def stress(values, sectors, cash=0):
    total = validate(values, cash)
    result = {}

    macro = [
        (
            "rates",
            "Rates +100bp",
            ("bank", "financial", "realty", "real estate"),
            -0.08,
            -0.03,
        ),
        (
            "oil",
            "Crude +25%",
            ("airline", "aviation", "paint", "transport"),
            -0.12,
            -0.04,
        ),
        (
            "inr",
            "INR depreciates 10%",
            ("it", "information technology", "pharma"),
            0.04,
            -0.05,
        ),
        ("fii", "Heavy foreign selling", ("bank", "financial"), -0.12, -0.08),
        (
            "recession",
            "Global recession",
            ("it", "information technology", "metal", "auto"),
            -0.25,
            -0.15,
        ),
    ]

    def sector(k):
        return (sectors.get(k) or "Unknown").strip().lower()

    by_sector = {}
    for k, v in values.items():
        by_sector[sector(k)] = by_sector.get(sector(k), 0) + v
    largest_sector = max(by_sector, key=by_sector.get, default=None)
    largest = max(values, key=values.get, default=None)

    specs = []
    for percent in (5, 10, 20, 30):
        specs.append(
            (
                f"market_{percent}",
                f"All invested instruments fall {percent}%",
                "direct",
                [-percent / 100 for _ in values],
            )
        )
    for key, event, labels, special, base in macro:
        specs.append(
            (
                key,
                f"{event}. {', '.join(labels)} sectors {special:+.0%}, others {base:+.0%}",
                "estimated macro",
                [special if sector(k) in labels else base for k in values],
            )
        )
    specs.append(
        (
            "sector",
            f"Largest sector ({largest_sector}) falls 40%, unknowns grouped",
            "direct",
            [-0.4 if sector(k) == largest_sector else 0.0 for k in values],
        )
    )
    specs.append(
        (
            "largest",
            f"Largest holding ({largest}) falls 30%",
            "direct",
            [-0.3 if k == largest else 0.0 for k in values],
        )
    )

    if os.getenv("ATLAS_RUST") == "1":
        from .native_stats import stress_shocks

        native = stress_shocks(
            list(values.values()),
            [s[3] for s in specs],
            cash=cash,
            backend="auto",
        )
        if native is not None:
            for (key, description, kind, _), row in zip(specs, native, strict=True):
                result[key] = dict(
                    loss=round(row["loss"], 2),
                    loss_fraction=row["loss_fraction"],
                    type=kind,
                    assumptions=description,
                )
            return result

    vals = list(values.values())
    for key, description, kind, shocks in specs:
        loss = -sum(v * s for v, s in zip(vals, shocks))
        result[key] = dict(
            loss=round(loss, 2),
            loss_fraction=loss / total if total else None,
            type=kind,
            assumptions=description,
        )
    return result
