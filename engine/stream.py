"""Incremental INR marks for an authorized, single-consumer quote stream."""

from datetime import datetime
from decimal import Decimal
import heapq

from .data_provider import IST, fresh, verified
from .portfolio import shares, number


class QuoteMonitor:
    """One immutable position snapshot. Recreate after trades or corporate actions."""

    def __init__(self, book, cash=None):
        self.qty = {s: shares(row["quantity"]) for s, row in book.items()}
        self.cost = sum(
            Decimal(str(number(row["average"]))) * self.qty[s]
            for s, row in book.items()
        )
        self.cash = None if cash is None else Decimal(str(number(cash)))
        self.value = Decimal(0)
        self.latest = {}
        self.times = []

    def update(self, symbol, quote):
        if symbol not in self.qty or not verified(quote):
            raise ValueError("Unknown holding or invalid quote")
        stamp = datetime.fromisoformat(quote["timestamp"]).astimezone(IST)
        prior = self.latest.get(symbol)
        if prior and stamp <= prior[0]:
            return False
        price = Decimal(str(quote["price"]))
        self.value += self.qty[symbol] * (price - (prior[1] if prior else 0))
        self.latest[symbol] = (stamp, price, quote["source"])
        heapq.heappush(self.times, (stamp, symbol))
        if len(self.times) > 2 * len(self.qty):
            self.times = [(v[0], s) for s, v in self.latest.items()]
            heapq.heapify(self.times)
        return True

    def snapshot(self):
        while self.times and self.latest[self.times[0][1]][0] != self.times[0][0]:
            heapq.heappop(self.times)
        oldest = self.times[0][0].isoformat() if self.times else None
        if len(self.latest) != len(self.qty) or not fresh(oldest):
            return {
                "status": "WAIT FOR DATA",
                "missing_or_stale": [
                    s
                    for s in self.qty
                    if s not in self.latest or not fresh(self.latest[s][0].isoformat())
                ],
            }
        return dict(
            status="VALUATION ONLY",
            oldest_quote=oldest,
            holdings_inr=float(self.value),
            unrealized_inr=float(self.value - self.cost),
            total_inr=None if self.cash is None else float(self.value + self.cash),
        )

    def consume(self, ticks):
        """Yield compact marks only for accepted ticks. Never store stream history."""
        for symbol, quote in ticks:
            if self.update(symbol, quote):
                yield self.snapshot()
