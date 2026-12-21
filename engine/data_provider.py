import json, hashlib, math
from datetime import datetime
from zoneinfo import ZoneInfo
from .storage import ROOT, checked, private_dir, write_private

IST = ZoneInfo("Asia/Kolkata")


def now():
    return datetime.now(IST)


def read(path):
    return json.loads(checked(ROOT / path, ROOT).read_text(encoding="utf-8"))


settings = read("config/settings.json")


def fresh(timestamp, kind="quote"):
    try:
        stamp = datetime.fromisoformat(timestamp)
        return (
            stamp.tzinfo is not None
            and 0
            <= (now() - stamp).total_seconds()
            <= 60 * settings["ttl_minutes"][kind]
        )
    except (ValueError, TypeError):
        return False


def verified(q):
    return bool(
        isinstance(q, dict)
        and isinstance(q.get("source"), str)
        and q["source"].strip()
        and q.get("verified") is True
        and fresh(q.get("timestamp"))
        and type(q.get("price")) in (float, int)
        and math.isfinite(q["price"])
        and q["price"] > 0
    )


def cached(kind, key, fetch):
    path = (
        ROOT
        / "data/market_cache"
        / hashlib.sha256((kind + ":" + key).encode()).hexdigest()
    )
    private_dir(path.parent)
    if path.exists():
        item = read(path)
        if item.get("source") and fresh(item.get("timestamp"), kind):
            return item
    item = fetch()
    if not item.get("source") or not fresh(item.get("timestamp"), kind):
        raise ValueError("Missing provenance or stale data")
    write_private(path, json.dumps(item, allow_nan=False))
    return item


def broker(operation, authorized_reads, **kwargs):
    if settings["execution"] != "RESEARCH_ONLY" or operation not in {
        "holdings",
        "positions",
        "funds",
        "quotes",
        "historical_prices",
        "orders",
        "trades",
    }:
        raise PermissionError(operation)
    return authorized_reads[operation](**kwargs)


def opportunity(components, quote, *, complete=False, critical=False):
    from .risk_analysis import score

    result = score(components, settings["opportunity"])
    result.pop("category")
    v = result["score"]
    if not complete or result["missing"] or not verified(quote):
        label = "WAIT FOR DATA"
    elif critical:
        label = "Critical risk — block purchase"
    else:
        label = next(
            label
            for minimum, label in [
                (85, "Strong buy candidate"),
                (70, "Buy candidate"),
                (55, "Hold or watchlist"),
                (40, "Weak investment case"),
                (0, "Avoid or review for exit"),
            ]
            if v >= minimum
        )
    return dict(**result, interpretation=label)
