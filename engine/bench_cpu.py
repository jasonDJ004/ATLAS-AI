"""Compare process CPU time and elapsed time on the same synthetic portfolio."""

from statistics import median
from time import perf_counter, process_time

import numpy as np
import pandas as pd

from .monte_carlo import simulate
from .what_if import compare


def measure(work, repeats=5):
    work()
    cpu, wall = [], []
    for _ in range(repeats):
        start, clock = perf_counter(), process_time()
        work()
        cpu.append(1000 * (process_time() - clock))
        wall.append(1000 * (perf_counter() - start))
    return f"CPU {median(cpu):.1f} ms | elapsed {median(wall):.1f} ms"


def benchmark(n=1_000_000, backend="rust"):
    rng = np.random.default_rng(17)
    prices = pd.DataFrame(
        np.exp(rng.normal(0, 0.01, (504, 3)).cumsum(0)), columns=list("ABC")
    )
    values = dict(A=3000, B=2000, C=5000)
    book = {"A": dict(quantity=30, average=95, sector="IT")}
    quotes = dict(A=100, B=50, C=25)

    def single():
        return simulate(values, prices, n=n, backend=backend)

    def comparison():
        return compare(
            book,
            quotes,
            2500,
            "B",
            "C",
            2000,
            protected=[],
            prices=prices,
            n=n,
            backend=backend,
        )

    print(backend, n, "paths")
    print("Single", measure(single))
    print("WHAT-IF", measure(comparison))


if __name__ == "__main__":
    benchmark()
