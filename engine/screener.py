"""Rank a supplied NSE/BSE universe using documented research grades."""

import ctypes
from functools import lru_cache
from math import isfinite
import re

import numpy as np

from .data_provider import settings, verified
from .native_stats import library_path


@lru_cache(maxsize=1)
def _kernel():
    function = ctypes.CDLL(str(library_path())).atlas_screen_v1
    matrix = np.ctypeslib.ndpointer(
        np.float64, ndim=2, flags=("C_CONTIGUOUS", "ALIGNED")
    )
    vector = np.ctypeslib.ndpointer(
        np.float64, ndim=1, flags=("C_CONTIGUOUS", "ALIGNED")
    )
    scores = np.ctypeslib.ndpointer(
        np.float64, ndim=1, flags=("C_CONTIGUOUS", "ALIGNED", "WRITEABLE")
    )
    order = np.ctypeslib.ndpointer(
        np.uintp, ndim=1, flags=("C_CONTIGUOUS", "ALIGNED", "WRITEABLE")
    )
    function.argtypes = (
        matrix,
        vector,
        scores,
        order,
        ctypes.c_size_t,
        ctypes.c_size_t,
    )
    function.restype = ctypes.c_int
    return function


def screen(candidates, *, limit=5, backend="auto"):
    """Rank evidence-complete candidates. Unknown risks and stale quotes are excluded."""
    if backend not in ("auto", "python", "rust") or type(limit) is not int or limit < 1:
        raise ValueError("Choose a valid backend and positive shortlist size")
    weights = settings["opportunity"]
    total = sum(weights.values())
    if (
        not weights
        or len(weights) > 64
        or not isfinite(total)
        or total <= 0
        or any(not isfinite(value) or value < 0 for value in weights.values())
    ):
        raise ValueError("Invalid opportunity weights")

    accepted, grades, excluded, seen = [], [], [], set()
    for candidate in candidates:
        symbol = candidate["symbol"]
        if (
            not re.fullmatch(r"(?:NSE|BSE):[A-Z0-9][A-Z0-9.& _-]{0,24}", symbol)
            or symbol in seen
        ):
            raise ValueError(f"Invalid or duplicate symbol {symbol}")
        seen.add(symbol)
        factors = [candidate["components"].get(key) for key in weights]
        quote = candidate.get("quote")
        if candidate.get("critical") is True:
            reason = "Critical risk"
        elif (
            candidate.get("critical") is not False
            or candidate.get("complete") is not True
        ):
            reason = "Incomplete research or risk review"
        elif not verified(quote):
            reason = "Missing, stale or unverified quote"
        elif any(
            type(value) not in (int, float) or not 0 <= value <= 100
            for value in factors
        ):
            reason = "Missing or invalid factor grades"
        else:
            accepted.append(
                dict(
                    symbol=symbol,
                    price=quote["price"],
                    timestamp=quote["timestamp"],
                    source=quote["source"],
                    components=dict(zip(weights, factors)),
                )
            )
            grades.append(factors)
            continue
        excluded.append(dict(symbol=symbol, reason=reason))

    if not accepted:
        return dict(backend=None, shortlist=[], excluded=excluded, eligible=0)
    if len(accepted) > 100_000:
        raise ValueError("At most 100,000 eligible candidates per screen")
    grades = np.asarray(grades, dtype=np.float64)
    weights = np.asarray(list(weights.values()), dtype=np.float64)
    kernel = None
    if backend != "python":
        try:
            kernel = _kernel()
        except (OSError, AttributeError) as error:
            if backend == "rust":
                raise RuntimeError(
                    "Rebuild the Rust library with python -m engine.build_native"
                ) from error
    if kernel is None:
        scores = grades @ (weights / total)
        order = np.argsort(-scores, kind="stable")
    else:
        scores = np.empty(len(grades))
        order = np.empty(len(grades), dtype=np.uintp)
        if kernel(grades, weights, scores, order, *grades.shape):
            raise ValueError("Rust rejected screening inputs")
    shortlist = [
        dict(accepted[i], score=round(float(scores[i]), 2)) for i in order[:limit]
    ]
    return dict(
        backend="rust" if kernel else "python",
        shortlist=shortlist,
        excluded=excluded,
        eligible=len(accepted),
    )
