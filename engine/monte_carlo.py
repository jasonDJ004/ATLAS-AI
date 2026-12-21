"""Batched correlated terminal values under a stationary Gaussian log-return model."""

import numpy as np
from .native_stats import accelerated, functions, value_batch
from .risk_analysis import validate, history, tail, period, YEAR


def simulate(
    values, prices, cash=0, months=12, n=10000, seed=42, entry_fees=0, backend="auto"
):
    return simulate_many(
        [(values, cash, entry_fees)], prices, months, n, seed, backend
    )[0]


def simulate_many(cases, prices, months=12, n=10000, seed=42, backend="auto"):
    """Generate market paths once for up to four (exposures, cash, fees) cases."""
    if not 1 <= len(cases) <= 4:
        raise ValueError("Expected one to four cases")
    initials = [validate(v, c) + validate({}, f) for v, c, f in cases]
    kernels = functions(backend)
    if (
        months not in (1, 3, 6, 12, 36, 60)
        or not isinstance(n, int)
        or not 1 <= n <= 1000000
    ):
        raise ValueError("Invalid horizon or trial count")
    held = {k: v for values, _, _ in cases for k, v in values.items() if v}
    p = history(held, prices, include_all=True)
    allocations = np.array(
        [[v.get(k, 0) for k in p] + [cash] for v, cash, _ in cases], dtype=float
    )
    days = YEAR * months // 12
    logs = np.diff(np.log(p.values), axis=0)
    mean = logs.mean(axis=0) * days
    centered = logs - logs.mean(axis=0)
    cov = centered.T @ centered * days / (len(logs) - 1)
    eigen, basis = np.linalg.eigh(cov)
    root = basis * np.sqrt(np.maximum(eigen, 0))
    rng = np.random.default_rng(seed)
    terminals = np.empty((len(cases), n))
    batch = min(8192, max(1, 500000 // max(len(p.columns), 1)))
    with np.errstate(over="raise", invalid="raise"):
        for start in range(0, n, batch):
            dest = terminals[:, start : start + batch]
            draws = rng.standard_normal((dest.shape[1], len(p.columns)))
            # Preserve the RNG stream across all portfolio choices.
            factors = root @ draws.T
            factors += mean[:, None]
            np.exp(factors, out=factors)
            if kernels:
                dest[:] = value_batch(kernels[1], factors, allocations)
            else:
                dest[:] = allocations[:, :-1] @ factors
                dest += allocations[:, -1:]
    return [
        _report(t, i, backend, p, n, months, seed) for t, i in zip(terminals, initials)
    ]


def _report(terminal, initial, backend, p, n, months, seed):
    stats = accelerated(terminal, initial, backend)
    return dict(
        **period(p),
        backend="rust" if stats is not None else "python",
        n=n,
        initial=initial,
        months=months,
        seed=seed,
        model="Buy and hold, iid Gaussian daily log returns with historical drift and covariance. Cash earns zero. Regime changes and fat tails omitted.",
        **(stats if stats is not None else python_stats(terminal, initial)),
    )


def python_stats(terminal, initial):
    p5, p25, median, p75, p95 = np.percentile(terminal, [5, 25, 50, 75, 95]).tolist()
    return dict(
        p5=p5,
        p25=p25,
        median=median,
        p75=p75,
        p95=p95,
        mean=float(terminal.mean()),
        probability_loss=float(np.mean(terminal < initial)),
        probability_gain10=(
            float(np.mean(terminal >= initial * 1.1)) if initial else None
        ),
        probability_gain20=(
            float(np.mean(terminal >= initial * 1.2)) if initial else None
        ),
        es95=tail(initial - terminal)[1],
    )
