"""Long-only risk measures. Inputs in rupees and adjusted closes in chronological order."""

from math import isfinite, sqrt
import os
import numpy as np
import pandas as pd

YEAR = 252


def validate(values, cash=0):
    if not all(isfinite(v) and v >= 0 for v in [*values.values(), cash]):
        raise ValueError("Expected finite non-negative exposures and cash")
    return sum(values.values()) + cash


def history(values, prices, include_all=False):
    if (
        not isinstance(prices, pd.DataFrame)
        or not prices.columns.is_unique
        or not prices.index.is_unique
        or not prices.index.is_monotonic_increasing
    ):
        raise ValueError("Provide sorted, unique, aligned daily adjusted prices")
    held = {k for k, v in values.items() if v > 0}
    if "NIFTY" in held or not held.issubset(prices.columns):
        raise ValueError("Missing adjusted history or reserved benchmark symbol")
    names = sorted(set(prices.columns) - {"NIFTY"} if include_all else held)
    p = prices[names].astype(float)
    if len(p) < 3 or not np.isfinite(p.values).all() or (p <= 0).any().any():
        raise ValueError(
            "Need complete, strictly positive adjusted prices for at least 3 sessions"
        )
    return p


def tail(losses, confidence=0.95):
    """Loss quantile and mean over the worst probability mass, including fractional boundary."""
    data = np.asarray(losses, dtype=np.float64)
    if os.getenv("ATLAS_RUST") == "1" and data.size >= 64:
        from .native_stats import tail_metrics

        native = tail_metrics(data, confidence=confidence, backend="auto")
        if native is not None:
            return native
    mass = len(data) * (1 - confidence)
    count = int(np.ceil(mass))
    worst = np.partition(data, len(data) - count)[-count:]
    es = (worst.sum() - (count - mass) * worst.min()) / mass
    return float(np.quantile(data, confidence)), float(es)


def period(p):
    return dict(
        start=str(p.index[0]),
        end=str(p.index[-1]),
        observations=len(p) - 1,
        history_warning="Short history, low confidence" if len(p) <= YEAR else None,
    )


def risk(values, prices, cash=0, annual_rf=0):
    """Constant current weight proxy, not realized portfolio history."""
    total = validate(values, cash)
    p = history(values, prices)
    if not p.shape[1]:
        return dict(
            volatility=0.0,
            es95=0.0,
            var95=0.0,
            es99=0.0,
            var99=0.0,
            max_drawdown=0.0,
            beta=None,
            sharpe=None,
            sortino=None,
            correlation={},
            contribution={},
        )
    w = pd.Series(values, dtype=float).reindex(p.columns) / total
    r = p.pct_change(fill_method=None).iloc[1:]
    ret = r @ w
    sigma = float(ret.std())
    wealth = np.r_[1.0, np.cumprod(1 + ret)]
    excess = ret - ((1 + annual_rf) ** (1 / YEAR) - 1)
    downside = sqrt((excess.clip(upper=0) ** 2).mean())
    beta = None
    if "NIFTY" in prices:
        b = prices["NIFTY"].astype(float)
        if np.isfinite(b).all() and (b > 0).all():
            br = b.pct_change(fill_method=None).iloc[1:]
            if br.var() > 1e-24:
                beta = float(ret.cov(br) / br.var())
    fractions = (w * (r.cov() @ w) / sigma**2).to_dict() if sigma > 1e-12 else {}
    corr = r.corr()
    var95, es95 = tail(-ret * total)
    var99, es99 = tail(-ret * total, 0.99)
    return dict(
        **period(p),
        volatility=sigma * sqrt(YEAR),
        daily_volatility=sigma,
        beta=beta,
        max_drawdown=float((wealth / np.maximum.accumulate(wealth) - 1).min()),
        sharpe=float(excess.mean() * sqrt(YEAR) / sigma) if sigma > 1e-12 else None,
        sortino=(
            float(excess.mean() * sqrt(YEAR) / downside) if downside > 1e-12 else None
        ),
        var95=var95,
        es95=es95,
        var99=var99,
        es99=es99,
        correlation=corr.astype(object).where(corr.notna(), None).to_dict(),
        contribution=fractions,
        annual_rf=annual_rf
    )


def liquidity(values, daily_turnover, participation=0.1):
    """Trading days to exit under a constant fraction of normal INR turnover."""
    validate(values)
    if not 0 < participation <= 1:
        raise ValueError("Invalid participation rate")
    return {
        k: (
            v / (daily_turnover[k] * participation)
            if daily_turnover.get(k)
            and isfinite(daily_turnover[k])
            and daily_turnover[k] > 0
            else None
        )
        for k, v in values.items()
    }


def score(components, weights):
    """Return a weighted risk heuristic and weighted evidence coverage."""
    if (
        not weights
        or any(not isfinite(w) or w < 0 for w in weights.values())
        or sum(weights.values()) <= 0
    ):
        raise ValueError("Invalid weights")
    present = {k: components[k] for k in weights if components.get(k) is not None}
    if any(not isfinite(v) or not 0 <= v <= 100 for v in present.values()):
        raise ValueError("Components must be in [0, 100] or None")
    coverage = sum(weights[k] for k in present) / sum(weights.values())
    value = (
        round(
            sum(w * present.get(k, 50) for k, w in weights.items())
            / sum(weights.values()),
            2,
        )
        if coverage
        else None
    )
    level = next(
        (
            label
            for cap, label in [
                (20, "Low"),
                (40, "Moderate"),
                (60, "Elevated"),
                (80, "High"),
                (100, "Very High"),
            ]
            if value is not None and value <= cap
        ),
        None,
    )
    return dict(
        score=value,
        confidence=coverage,
        category=level,
        missing=sorted(set(weights) - set(present)),
    )
