"""Point-in-time replay and walk-forward evaluation of Indian daily closes."""

from datetime import date
import numpy as np
import pandas as pd

from .data_provider import now

COLUMNS = ["stock", "sector", "market"]
# Indian market sessions, not assumed publication timestamps or causal labels.
EVENTS = {
    "2004-05-17": "Post-election sell-off",
    "2008-09-15": "Lehman Brothers bankruptcy filing",
    "2009-05-18": "Post-election rally",
    "2016-11-09": "First session after demonetisation announcement",
    "2019-09-20": "Indian corporate tax cut announcement",
    "2020-03-12": "First session after WHO pandemic declaration",
    "2020-03-23": "COVID-19 sell-off",
    "2022-02-24": "Russia invades Ukraine",
    "2024-06-04": "Indian general election results",
}
MIN_TRAIN = 252
MATCHES = 30


def prepare(frame, as_of=None):
    """Preserve the union calendar and clip before computing any feature."""
    cutoff = date.fromisoformat(as_of) if as_of is not None else now().date()
    if cutoff > now().date() or list(frame.columns) != COLUMNS:
        raise ValueError("Expected stock, sector, market and a historical cutoff")
    p = frame.copy()
    p.index = pd.to_datetime(p.index, format="%Y-%m-%d", errors="raise")
    if (
        p.index.hasnans
        or p.index.tz is not None
        or not p.index.is_unique
        or not p.index.is_monotonic_increasing
        or not p.index.equals(p.index.normalize())
    ):
        raise ValueError("Use unique ascending session dates")
    p = p.loc[: cutoff.isoformat()].astype(float)
    if len(p) < 2 or np.isinf(p.values).any() or (p <= 0).any().any():
        raise ValueError("Need positive price history through the requested cutoff")
    p = p.loc[p.index[-1] - pd.DateOffset(years=25) :]
    if len(p) < 2 or len(p) > 9200:
        raise ValueError("Expected daily prices")
    return p, cutoff


def _daily(p):
    r = p.pct_change(fill_method=None)
    r.loc[p.index.to_series().diff().dt.days > 5] = np.nan
    return r


def _returns(row):
    return {k: float(v) if np.isfinite(v) else None for k, v in row.items()}


def _select(features, valid, t, h):
    # At close t the last available training label is the one ending at t.
    train = np.flatnonzero(valid[: max(0, t - h + 1)])
    if len(train) < MIN_TRAIN or not np.isfinite(features[t]).all():
        return None
    x = features[train]
    scale = x.std(axis=0)
    distances = np.square((x - features[t]) / np.where(scale > 1e-10, scale, 1)).sum(
        axis=1
    )
    chosen = []
    for pos in np.argsort(distances, kind="stable"):
        i = int(train[pos])
        if all(abs(i - j) >= h for j in chosen):
            chosen.append(i)
            if len(chosen) == MATCHES:
                return chosen
    return None


def _bands(y):
    low, mid, high = np.quantile(y, [0.1, 0.5, 0.9])
    return dict(
        p10=float(low),
        median=float(mid),
        p90=float(high),
        up_frequency=float(np.mean(y > 0)),
    )


def _validation(x, y, valid, h, dates):
    # Score before learning each new outcome. Test intervals cannot overlap.
    tests = []
    boundary = len(y)
    for t in np.flatnonzero(valid)[::-1]:
        if t + h > boundary:
            continue
        idx = _select(x, valid, t, h)
        if idx is None:
            continue
        baseline = y[: t - h + 1, 0][valid[: t - h + 1]]
        actual = y[t, 0]
        sample = y[idx, 0]
        pred = _bands(sample)
        tests.append(
            [
                abs(pred["median"] - actual),
                abs(actual),
                (pred["up_frequency"] - float(actual > 0)) ** 2,
                (np.mean(baseline > 0) - float(actual > 0)) ** 2,
                pred["p10"] <= actual <= pred["p90"],
            ]
        )
        if len(tests) == 1:
            last = dates[t + h].date().isoformat()
        boundary = t
        if len(tests) == 60:
            break
    if not tests:
        return {"tests": 0, "status": "INSUFFICIENT HISTORY"}
    mae, flat, brier, base, coverage = map(float, np.mean(tests, axis=0))
    return dict(
        tests=len(tests),
        first_origin=dates[boundary].date().isoformat(),
        last_outcome=last,
        median_mae=mae,
        no_change_mae=flat,
        up_brier=brier,
        historical_up_brier=base,
        interval_coverage=coverage,
        status=(
            "INSUFFICIENT HISTORY"
            if len(tests) < 20
            else (
                "LOWER TEST ERRORS"
                if mae < flat and brier < base
                else "NO DEMONSTRATED EDGE"
            )
        ),
    )


def _analogs(r, forward, h):
    # One-day shocks, five-day momentum, and 20-session volatility for all three.
    x = np.column_stack(
        [r, np.expm1(np.log1p(r).rolling(5).sum()), r.rolling(20).std()]
    )
    y = forward.to_numpy()
    valid = np.isfinite(x).all(axis=1) & np.isfinite(y).all(axis=1)
    idx = _select(x, valid, len(y) - 1, h)
    if idx is None:
        return dict(
            status="WAIT FOR DATA",
            eligible_windows=int(valid.sum()),
            reason="Need 20 recent complete returns, 252 past windows and 30 non-overlapping matches.",
        )
    matches = y[idx]
    return dict(
        status="HISTORICAL SCENARIOS",
        eligible_windows=int(valid.sum()),
        sample_size=len(idx),
        matched_dates=[r.index[i].date().isoformat() for i in idx],
        outcomes={c: _bands(matches[:, i]) for i, c in enumerate(COLUMNS)},
        beat_sector_frequency=float(np.mean(matches[:, 0] > matches[:, 1])),
        beat_market_frequency=float(np.mean(matches[:, 0] > matches[:, 2])),
        walk_forward=_validation(x, y, valid, h, r.index),
    )


def study(frame, horizon=5, as_of=None):
    if type(horizon) is not int or horizon not in (1, 5, 20):
        raise ValueError("Use 1, 5 or 20 sessions")
    p, cutoff = prepare(frame, as_of)
    r = _daily(p)
    # A missing intermediate close invalidates that series' whole forward window.
    forward = np.expm1(np.log1p(r).rolling(horizon).sum().shift(-horizon))
    coverage = {}
    for k in COLUMNS:
        present = p[k].dropna()
        coverage[k] = dict(
            first=str(present.index[0].date()) if len(present) else None,
            last=str(present.index[-1].date()) if len(present) else None,
            observations=len(present),
            missing=len(p) - len(present),
        )
    events = {}

    def add(day, label):
        key = day.date().isoformat()
        if key not in events:
            events[key] = dict(
                day=key,
                labels=[],
                reaction=_returns(r.loc[day]),
                following=_returns(forward.loc[day]),
            )
        events[key]["labels"].append(label)

    for key, label in EVENTS.items():
        if key in p.index:
            add(pd.Timestamp(key), label)
    for k in COLUMNS:
        for day in r[k][r[k] > 0].nlargest(3).index:
            add(day, k + " surge")
        for day in r[k][r[k] < 0].nsmallest(3).index:
            add(day, k + " fall")
    summary = {}
    for k in COLUMNS:
        for direction, mask in [("up", r[k] >= 0.02), ("down", r[k] <= -0.02)]:
            sample = r.loc[mask].dropna()
            # Include earlier stock/market episodes even before sector data starts.
            subsequent = forward.loc[mask, "stock"].dropna()
            summary[k + "_" + direction] = dict(
                sessions=len(sample),
                median_reaction=_returns(sample.median()),
                following_stock_samples=len(subsequent),
                following_stock=_bands(subsequent) if len(subsequent) >= 10 else None,
            )
    last = p.index[-1].date()
    warnings = [
        "Daily historical associations only. Fixed sector mapping, adjusted stock prices and index levels may have different dividend treatment. No intraday forecast."
    ]
    if (cutoff - last).days > 3:
        warnings.append(
            "Stored data ends over three calendar days before the requested date."
        )
    if (p.index.to_series().diff().dt.days > 5).any():
        warnings.append("Gaps over five calendar days excluded from return windows.")
    if p.isna().any().any():
        warnings.append("Incomplete coverage. Missing sessions are not imputed.")
    return dict(
        as_of=str(cutoff),
        last_session=str(last),
        lookback_years=25,
        horizon_sessions=horizon,
        units="decimal returns",
        coverage=coverage,
        common_sessions=int(p.notna().all(axis=1).sum()),
        warnings=warnings,
        shocks_2pct=summary,
        events=[events[k] for k in sorted(events)],
        analogs=_analogs(r, forward, horizon),
    )
