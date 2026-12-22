import os
from .data_provider import settings
from .portfolio import number
from .transaction_costs import charges


def affordable(budget, price, rates=None):
    budget = number(budget)
    price = number(price)
    if not price:
        raise ValueError("Missing price")
    if os.getenv("ATLAS_RUST") == "1":
        from .native_stats import position_size

        r = settings["fees"] if rates is None else rates
        native = position_size(budget, price, r, backend="auto")
        if native is not None:
            return native["affordable_qty"]
    lo, hi = 0, int(budget / price) + 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if mid * price + charges(mid, price, rates) <= budget:
            lo = mid
        else:
            hi = mid
    return lo
