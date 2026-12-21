"""Run with python -m engine.benchmark after building native/."""

from statistics import median
from time import perf_counter
import numpy as np
import pandas as pd
from .monte_carlo import simulate, python_stats
from .native_stats import accelerated
from .stream import QuoteMonitor
from .data_provider import now
from datetime import timedelta


def benchmark(n=1_000_000, repeats=5):
    rng = np.random.default_rng(17)
    terminal = rng.lognormal(9, 0.2, size=n)
    prices = pd.DataFrame(
        np.exp(rng.normal(0, 0.01, (504, 3)).cumsum(0)), columns=list("ABC")
    )
    values = dict(A=3000, B=2000, C=5000)
    for task in ("summary", "full simulation"):
        times = {}
        for mode in ("python", "rust"):
            trials = []
            for _ in range(repeats + 1):
                data = terminal.copy()
                start = perf_counter()
                if task == "full simulation":
                    simulate(values, prices, n=n, backend=mode)
                elif mode == "rust":
                    accelerated(data, 10000, mode)
                else:
                    python_stats(data, 10000)
                trials.append((perf_counter() - start) * 1000)
            times[mode] = median(trials[1:])
        print(
            f"{task} ({n:,} paths): Python {times['python']:.2f} ms, "
            f"Rust {times['rust']:.2f} ms, {times['python']/times['rust']:.2f}x"
        )


def benchmark_stream(count=100_000):
    book = {str(i): dict(quantity=1, average=100) for i in range(50)}
    monitor = QuoteMonitor(book)
    base = now() - timedelta(seconds=120)

    def ticks():
        for i in range(count):
            yield str(i % 50), dict(
                price=100 + i % 13,
                source="synthetic",
                verified=True,
                timestamp=(base + timedelta(microseconds=i)).isoformat(),
            )

    start = perf_counter()
    accepted = sum(1 for _ in monitor.consume(ticks()))
    print(f"Local synthetic marks: {accepted/(perf_counter()-start):,.0f} updates/s")


if __name__ == "__main__":
    benchmark()
    benchmark_stream()
