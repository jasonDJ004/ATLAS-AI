"""Batched correlated terminal values under a stationary Gaussian log-return model."""

import numpy as np
from .native_stats import accelerated
from .risk_analysis import validate, history, tail, period, YEAR


def simulate(
    values, prices, cash=0, months=12, n=10000, seed=42, entry_fees=0, backend="auto"
):
    initial = validate(values, cash) + validate({}, entry_fees)
    if (
        months not in (1, 3, 6, 12, 36, 60)
        or not isinstance(n, int)
        or not 1 <= n <= 1000000
    ):
        raise ValueError("Invalid horizon or trial count")
    p = history(values, prices, include_all=True)
    amounts = np.array([values.get(k, 0.0) for k in p])
    days = YEAR * months // 12
    logs = np.diff(np.log(p.values), axis=0)
    mean = logs.mean(axis=0) * days
    centered = logs - logs.mean(axis=0)
    cov = centered.T @ centered * days / (len(logs) - 1)
    eigen, basis = np.linalg.eigh(cov)
    root = basis * np.sqrt(np.maximum(eigen, 0))
    rng = np.random.default_rng(seed)
    terminal = np.empty(n)
    batch = min(8192, max(1, 500000 // max(len(amounts), 1)))
    with np.errstate(over="raise", invalid="raise"):
        for start in range(0, n, batch):
            dest = terminal[start : start + batch]
            shocks = rng.standard_normal((len(dest), len(amounts))) @ root.T
            dest[:] = np.exp(shocks + mean) @ amounts + cash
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
