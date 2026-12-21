"""Codex entry points. No network, model or order execution."""

import json
from .storage import ensure_private, private_dir
from .data_provider import ROOT, read, verified, now
from .portfolio import holdings, realized, summary
from .what_if import scenario


def initialize():
    for directory in ["data", "data/market_cache", "reports", "memory"]:
        private_dir(ROOT / directory)
    for file, default in {
        "config/watchlist.json": "[]",
        "memory/investment_profile.json": json.dumps(
            dict(
                objectives=None,
                risk_tolerance=None,
                horizon=None,
                budget=None,
                cash=None,
                protected=[],
            )
        ),
        "data/portfolio.csv": "symbol,quantity,average,sector",
        "data/transactions.csv": "timestamp,symbol,side,quantity,price,charges",
    }.items():
        path = ROOT / file
        ensure_private(path, default + "\n")
    for file in ["risk_history", "lessons", "decisions"]:
        ensure_private(ROOT / f"memory/{file}.jsonl")


def snapshot(quotes, book=None, profile=None, **kwargs):
    initialize()
    if book is None:
        book = holdings()
    if profile is None:
        profile = read("memory/investment_profile.json")
    marks = {s: q["price"] for s, q in quotes.items() if verified(q)}
    result = summary(book, marks)
    result.update(
        as_of=now().isoformat(),
        profile=profile,
        watchlist=read("config/watchlist.json"),
        quotes=quotes,
        realized_fifo=realized(),
        status="WAIT FOR DATA",
    )
    if book and not result["missing"]:
        result["analysis"] = scenario(
            book, marks, profile["cash"] if profile["cash"] is not None else 0, **kwargs
        )
        result["basis"] = (
            "securities only" if profile["cash"] is None else "including cash"
        )
        if all(
            profile.get(k) is not None
            for k in ("budget", "cash", "horizon", "risk_tolerance")
        ):
            result["status"] = "Requires specialist review"
    return result
