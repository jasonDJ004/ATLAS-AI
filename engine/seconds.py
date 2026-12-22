"""Short, supervised one-second research sessions. Never learn from daily bars here."""

import argparse
import asyncio
from collections import deque
from datetime import datetime, time, timedelta
import json
import os

from .data_provider import IST, now, verified
from .market_router import normalize_symbol

DIRECTIONS = ("down", "flat", "up")


def _direction(price, previous):
    return 1 + int(price > previous) - int(price < previous)


def _prob(counts):
    total = sum(counts) + 3
    return [(v + 1) / total for v in counts]


def _brier(prob, outcome):
    return sum((p - int(i == outcome)) ** 2 for i, p in enumerate(prob))


class SecondMonitor:
    """Forecast the next exchange-stamped sample, then score it before updating."""

    def __init__(self, symbol):
        self.symbol = ":".join(normalize_symbol(symbol))
        self.reset()

    def reset(self):
        self.last = None
        self.previous_move = None
        self.pending = None
        self.transitions = deque()
        self.counts = [[0] * 3 for _ in DIRECTIONS]
        self.totals = [0] * 3
        self.scores = deque(maxlen=600)

    def _wait(self, reason):
        return dict(symbol=self.symbol, status="WAIT FOR DATA", reason=reason)

    def snapshot(self):
        """Call on silence too. Expired probabilities are never returned."""
        if (
            not self.last
            or not self.pending
            or now() >= self.last[0] + timedelta(seconds=1)
        ):
            return self._wait("Missing, expired or insufficient samples")
        stamp, price, _ = self.last
        errors = {}
        if self.scores:
            errors = dict(
                zip(
                    ("conditional", "recent_frequency", "always_flat"),
                    [sum(x) / len(x) for x in zip(*self.scores)],
                )
            )
        better = len(self.scores) >= 60 and errors["conditional"] < min(
            errors["recent_frequency"], errors["always_flat"]
        )
        return dict(
            symbol=self.symbol,
            price=price,
            observed=stamp.isoformat(),
            expires=(stamp + timedelta(seconds=1)).isoformat(),
            source=self.last[2],
            status="LOWER RECENT ERRORS" if better else "NO DEMONSTRATED EDGE",
            next_second_probabilities=dict(zip(DIRECTIONS, self.pending[0])),
            matched=sum(self.counts[self.previous_move]),
            scored=len(self.scores),
            brier=errors,
        )

    def update(self, quote):
        if not verified(quote):
            self.pending = None
            return self._wait("Invalid or stale quote")
        stamp = datetime.fromisoformat(quote["timestamp"]).astimezone(IST)
        price = quote["price"]
        if (
            stamp.weekday() >= 5
            or not time(9, 15) <= stamp.time() < time(15, 30)
            or not 0 <= (now() - stamp).total_seconds() < 1
        ):
            self.pending = None
            return self._wait("Outside regular hours or expired sample")
        if self.last and stamp <= self.last[0]:
            return self._wait("Duplicate or out-of-order observation")
        if self.last and (
            stamp.date() != self.last[0].date() or quote["source"] != self.last[2]
        ):
            self.reset()
        old = self.last
        self.last = (stamp, price, quote["source"])
        if old is None or stamp - old[0] != timedelta(seconds=1):
            self.previous_move = self.pending = None
            return self._wait("Need consecutive one-second observations")
        move = _direction(price, old[1])
        if self.pending:
            self.scores.append(tuple(_brier(p, move) for p in self.pending))
        self.pending = None
        if self.previous_move is not None:
            before = self.previous_move
            self.transitions.append((before, move))
            self.counts[before][move] += 1
            self.totals[move] += 1
            if len(self.transitions) > 1800:
                i, j = self.transitions.popleft()
                self.counts[i][j] -= 1
                self.totals[j] -= 1
        self.previous_move = move
        if sum(self.counts[move]) >= 30:
            self.pending = (_prob(self.counts[move]), _prob(self.totals), [0, 1, 0])
        return self.snapshot()


async def monitor(symbol, account, seconds):
    """Bounded desktop Kite Connect sampler, at most one request per second."""
    import httpx
    from .broker_mcp import kite_connect, normalize

    if type(seconds) is not int or not 1 <= seconds <= 1800:
        raise ValueError("Choose 1–1800 seconds")
    config = json.loads(os.environ.get("ATLAS_ACCOUNTS", "{}")).get(account, {})
    if not config.get("api_key") or not config.get("access_token"):
        raise ValueError("Configure an authorized direct Kite Connect account")
    model = SecondMonitor(symbol)
    instruments = [model.symbol]
    loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(timeout=0.95) as session:
        for i in range(seconds):
            started = loop.time()
            if now().weekday() >= 5 or not time(9, 15) <= now().time() < time(15, 30):
                yield model._wait("Outside regular weekday session")
                return
            try:
                data = await asyncio.wait_for(
                    kite_connect(
                        config, "quotes", {"instruments": instruments}, session=session
                    ),
                    timeout=0.95,
                )
                q = normalize(data, instruments, account)["quotes"].get(model.symbol)
            except Exception:
                yield model._wait("Broker unavailable or timed out. Sampling stopped.")
                return
            yield model.update(q)
            if i + 1 < seconds:
                await asyncio.sleep(max(0, started + 1 - loop.time()))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbol")
    parser.add_argument("--account", required=True)
    parser.add_argument("--seconds", type=int, default=300)
    args = parser.parse_args()
    async for result in monitor(args.symbol, args.account, args.seconds):
        print(json.dumps(result, allow_nan=False), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
