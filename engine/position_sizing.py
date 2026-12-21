from .portfolio import number
from .transaction_costs import charges


def affordable(budget, price, rates=None):
    budget = number(budget)
    price = number(price)
    if not price:
        raise ValueError("Missing price")
    lo, hi = 0, int(budget / price) + 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if mid * price + charges(mid, price, rates) <= budget:
            lo = mid
        else:
            hi = mid
    return lo
