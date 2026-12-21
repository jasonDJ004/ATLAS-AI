"""Illustrative shock tests, independent of the historical distribution."""

from .risk_analysis import validate


def stress(values, sectors, cash=0):
    total = validate(values, cash)
    result = {}

    def add(key, description, shock, kind="direct"):
        loss = -sum(v * shock(k) for k, v in values.items())
        result[key] = dict(
            loss=round(loss, 2),
            loss_fraction=loss / total if total else None,
            type=kind,
            assumptions=description,
        )

    for percent in (5, 10, 20, 30):
        add(
            f"market_{percent}",
            f"All invested instruments fall {percent}%",
            lambda k: -percent / 100,
        )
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

    for key, event, labels, special, base in macro:
        add(
            key,
            f"{event}. {', '.join(labels)} sectors {special:+.0%}, others {base:+.0%}",
            lambda k: special if sector(k) in labels else base,
            "estimated macro",
        )
    by_sector = {}
    for k, v in values.items():
        by_sector[sector(k)] = by_sector.get(sector(k), 0) + v
    largest_sector = max(by_sector, key=by_sector.get, default=None)
    add(
        "sector",
        f"Largest sector ({largest_sector}) falls 40%, unknowns grouped",
        lambda k: -0.4 if sector(k) == largest_sector else 0,
    )
    largest = max(values, key=values.get, default=None)
    add(
        "largest",
        f"Largest holding ({largest}) falls 30%",
        lambda k: -0.3 if k == largest else 0,
    )
    return result
