"""Single-stock & portfolio stress testing and fat-tail Monte Carlo engine.

Uses ATLAS-AI's zero-dependency Rust kernels (`stress_shocks`, `tail_metrics`,
`backtest`, `technical_metrics`) when `ATLAS_RUST=1` with deterministic pure-Python
fallbacks. Research only — never places orders or assumes personal holdings.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .native_stats import (
    backtest as native_backtest,
    stress_shocks as native_stress_shocks,
    tail_metrics as native_tail_metrics,
)

# Public delayed market reference snapshot for NSE:AHCL (Anlon Healthcare Ltd).
# Clearly labeled as a dated snapshot — NOT a live broker-verified quote.
AHCL_SNAPSHOT_META: dict[str, Any] = {
    "symbol": "NSE:AHCL",
    "bse_code": "544497",
    "issuer": "Anlon Healthcare Ltd",
    "sector": "Pharmaceuticals - API / Bulk Drugs",
    "as_of_completed": "2026-12-22",
    "observed_at": "2026-12-23T11:19:21+05:30",
    "provider": "yahoo_public",
    "delayed": True,
    "completed_close_inr": 26.35,
    "intraday_ref_inr": 26.52,
    "prior_20bar_low": 23.80,
    "prior_20bar_high": 29.60,
    "low_52w": 10.37,
    "high_52w": 37.24,
    "ann_vol": 0.5559,
    "nifty_ann_vol": 0.1493,
    "beta_vs_nifty": 0.356,
    "corr_vs_nifty": 0.096,
    "max_hist_dd": -0.3353,
    "worst_1d_return": -0.0970,
    "worst_20d_return": -0.3100,
    "avg_20d_turnover_inr": 76_400_000.0,
    "median_20d_turnover_inr": 56_600_000.0,
    "min_20d_turnover_inr": 24_600_000.0,
    "fy26_total_income_cr": 172.22,
    "fy26_pat_cr": 29.09,
    "fy27_guided_rev_low_cr": 380.0,
    "fy27_guided_rev_high_cr": 400.0,
    "debt_sep26_cr": 72.0,
    "equity_sep26_cr": 257.0,
    "promoter_pct": 52.68,
    "promoter_pledge_pct": 0.0,
    "fii_pct": 0.99,
    "dii_pct": 0.30,
    "mf_pct": 0.0,
    "split_bonus_factor": 10.0,  # 1:1 bonus + 1:5 split (record date 24 Apr 2026)
}

DEFAULT_AHCL_SHOCKS: list[dict[str, Any]] = [
    {"id": "historical_worst_1d", "label": "Worst 1D drop (Apr 2026)", "shock": -0.0970, "category": "historical"},
    {"id": "two_lower_circuits", "label": "2× consecutive −10% circuits", "shock": -0.1900, "category": "technical"},
    {"id": "support_20d_break", "label": "20D Support ₹23.80 break + slip", "shock": -0.1500, "category": "technical"},
    {"id": "dilution_warrants", "label": "₹250 cr warrants / swap overhang", "shock": -0.1800, "category": "fundamental"},
    {"id": "api_margin_squeeze", "label": "API margin −400 bps + P/E de-rate", "shock": -0.2800, "category": "fundamental"},
    {"id": "historical_worst_20d", "label": "Worst 20D drawdown (Sep–Oct 2026)", "shock": -0.3100, "category": "historical"},
    {"id": "historical_max_dd", "label": "52W peak-to-trough DD (−33.5%)", "shock": -0.3353, "category": "historical"},
    {"id": "wc_ocf_shock", "label": "Working-cap / negative OCF spike", "shock": -0.3500, "category": "fundamental"},
    {"id": "smallcap_crash_50", "label": "Severe small-cap crash (−50%)", "shock": -0.5000, "category": "tail"},
    {"id": "retest_52w_high", "label": "Upside retest of 52W High ₹37.24", "shock": 0.4133, "category": "upside"},
]


def _python_tail(losses: np.ndarray, confidence: float = 0.95) -> tuple[float, float]:
    data = np.asarray(losses, dtype=np.float64)
    if data.size == 0:
        raise ValueError("Expected non-empty losses array")
    mass = data.size * (1.0 - confidence)
    count = int(np.ceil(mass))
    worst = np.partition(data, data.size - count)[-count:]
    es = (worst.sum() - (count - mass) * worst.min()) / mass
    return float(np.quantile(data, confidence)), float(es)


def _compute_tail(losses: np.ndarray, confidence: float, backend: str) -> tuple[float, float, str]:
    if backend in ("auto", "rust"):
        res = native_tail_metrics(losses, confidence=confidence, backend=backend)
        if res is not None:
            return res[0], res[1], "rust"
    v, e = _python_tail(losses, confidence)
    return v, e, "python"


def stock_stress_matrix(
    symbol: str,
    position_value: float,
    *,
    cash: float = 0.0,
    shocks: list[dict[str, Any]] | None = None,
    median_daily_turnover_inr: float | None = None,
    min_daily_turnover_inr: float | None = None,
    participation_rate: float = 0.10,
    backend: str = "auto",
) -> dict[str, Any]:
    """Evaluate single-stock shock scenarios + liquidity exit days (cash held flat)."""
    pos = float(position_value)
    cash_v = float(cash)
    if pos < 0 or cash_v < 0 or (pos + cash_v) <= 0:
        raise ValueError("position_value and cash must be non-negative with positive total")
    if not 0.0 < participation_rate <= 1.0:
        raise ValueError("participation_rate must be in (0, 1]")

    specs = shocks if shocks is not None else DEFAULT_AHCL_SHOCKS
    shock_matrix = [[float(s["shock"])] for s in specs]
    total = pos + cash_v
    used_backend = "python"
    rows: list[dict[str, Any]] = []

    native = None
    if backend in ("auto", "rust"):
        native = native_stress_shocks([pos], shock_matrix, cash=cash_v, backend=backend)
    if native is not None:
        used_backend = "rust"
        for spec, n_row in zip(specs, native, strict=True):
            loss = float(n_row["loss"])
            rows.append(
                {
                    "id": spec["id"],
                    "label": spec["label"],
                    "category": spec.get("category", "stress"),
                    "shock_pct": round(float(spec["shock"]) * 100.0, 2),
                    "pnl_inr": round(-loss, 2),
                    "loss_inr": round(loss, 2),
                    "portfolio_after_inr": round(total - loss, 2),
                    "portfolio_impact_pct": round((-loss / total) * 100.0, 2),
                }
            )
    else:
        for spec in specs:
            shk = float(spec["shock"])
            loss = -pos * shk
            rows.append(
                {
                    "id": spec["id"],
                    "label": spec["label"],
                    "category": spec.get("category", "stress"),
                    "shock_pct": round(shk * 100.0, 2),
                    "pnl_inr": round(-loss, 2),
                    "loss_inr": round(loss, 2),
                    "portfolio_after_inr": round(total - loss, 2),
                    "portfolio_impact_pct": round((-loss / total) * 100.0, 2),
                }
            )

    exit_median_days = (
        round(pos / (median_daily_turnover_inr * participation_rate), 4)
        if median_daily_turnover_inr and median_daily_turnover_inr > 0
        else None
    )
    exit_stress_days = (
        round(pos / (min_daily_turnover_inr * participation_rate), 4)
        if min_daily_turnover_inr and min_daily_turnover_inr > 0
        else None
    )

    worst_row = max(rows, key=lambda r: r["loss_inr"])
    return {
        "symbol": symbol,
        "backend": used_backend,
        "position_value_inr": round(pos, 2),
        "cash_inr": round(cash_v, 2),
        "total_portfolio_inr": round(total, 2),
        "weight_pct": round((pos / total) * 100.0, 2),
        "participation_rate": participation_rate,
        "exit_days_median": exit_median_days,
        "exit_days_worst_turnover": exit_stress_days,
        "worst_case_id": worst_row["id"],
        "worst_case_loss_inr": worst_row["loss_inr"],
        "scenarios": rows,
    }


def fat_tail_monte_carlo(
    price: float,
    ann_vol: float,
    *,
    position_value: float = 100_000.0,
    drift_ann: float = 0.0,
    months: int = 12,
    paths: int = 10_000,
    seed: int = 42,
    student_df: float = 4.0,
    jump_prob_year: float = 1.5,
    jump_mean: float = -0.10,
    jump_std: float = 0.05,
    backend: str = "auto",
) -> dict[str, Any]:
    """Compare standard Gaussian GBM vs Student-t fat-tail + negative jump-diffusion.

    `jump_prob_year` is the expected count of adverse gap events per year (Poisson).
    Both regimes use matched total time horizon and common base RNG seeding.
    """
    if price <= 0 or position_value <= 0 or ann_vol <= 0:
        raise ValueError("price, position_value, and ann_vol must be positive")
    if months not in (1, 3, 6, 12, 36, 60) or paths < 100:
        raise ValueError("months must be in {1,3,6,12,36,60} and paths >= 100")
    if student_df <= 2.0:
        raise ValueError("student_df must be > 2.0 for finite variance")

    t_yr = months / 12.0
    mu_t = (drift_ann - 0.5 * ann_vol * ann_vol) * t_yr
    sig_t = ann_vol * math.sqrt(t_yr)

    rng_g = np.random.default_rng(seed)
    z_g = rng_g.standard_normal(paths)
    term_g = position_value * np.exp(np.clip(mu_t + sig_t * z_g, -8.0, 8.0))

    # Student-t scaled to match unit variance: sqrt((df - 2) / df), plus Poisson negative jumps
    rng_f = np.random.default_rng(seed + 101)
    t_raw = rng_f.standard_t(student_df, size=paths)
    z_t = t_raw * math.sqrt((student_df - 2.0) / student_df)
    n_jumps = rng_f.poisson(max(0.0, jump_prob_year * t_yr), size=paths)
    jump_log = n_jumps * jump_mean + np.sqrt(n_jumps) * jump_std * rng_f.standard_normal(paths)
    term_f = position_value * np.exp(np.clip(mu_t + sig_t * z_t + jump_log, -8.0, 8.0))

    def _summarize(term: np.ndarray) -> dict[str, Any]:
        losses = position_value - term
        var95, es95, b95 = _compute_tail(losses, 0.95, backend)
        var99, es99, _ = _compute_tail(losses, 0.99, backend)
        p5, p25, med, p75, p95 = np.percentile(term, [5, 25, 50, 75, 95]).tolist()
        return {
            "backend": b95,
            "p5": round(p5, 2),
            "p25": round(p25, 2),
            "median": round(med, 2),
            "p75": round(p75, 2),
            "p95": round(p95, 2),
            "mean": round(float(term.mean()), 2),
            "var95_loss": round(var95, 2),
            "es95_loss": round(es95, 2),
            "var99_loss": round(var99, 2),
            "es99_loss": round(es99, 2),
            "prob_loss_pct": round(float(np.mean(term < position_value)) * 100.0, 2),
            "prob_dd_20_pct": round(float(np.mean(term <= position_value * 0.80)) * 100.0, 2),
            "prob_dd_35_pct": round(float(np.mean(term <= position_value * 0.65)) * 100.0, 2),
            "prob_gain_25_pct": round(float(np.mean(term >= position_value * 1.25)) * 100.0, 2),
            "implied_p5_price": round(price * (p5 / position_value), 2),
            "implied_median_price": round(price * (med / position_value), 2),
            "implied_p95_price": round(price * (p95 / position_value), 2),
        }

    gauss = _summarize(term_g)
    fat = _summarize(term_f)
    # 24 histogram bins over clipped INR ratio [0.2x, 2.6x] for visual rendering
    ratios_g = np.clip(term_g / position_value, 0.2, 2.6)
    ratios_f = np.clip(term_f / position_value, 0.2, 2.6)
    edges = np.linspace(0.2, 2.6, 25)
    hg, _ = np.histogram(ratios_g, bins=edges)
    hf, _ = np.histogram(ratios_f, bins=edges)

    return {
        "price_inr": round(price, 2),
        "position_value_inr": round(position_value, 2),
        "ann_vol_pct": round(ann_vol * 100.0, 2),
        "drift_ann_pct": round(drift_ann * 100.0, 2),
        "months": months,
        "paths": paths,
        "seed": seed,
        "backend": fat["backend"],
        "student_df": student_df,
        "jump_prob_year": jump_prob_year,
        "jump_mean_pct": round(jump_mean * 100.0, 2),
        "gaussian": gauss,
        "fat_tail_jump": fat,
        "es99_tail_uplift_inr": round(fat["es99_loss"] - gauss["es99_loss"], 2),
        "histogram": {
            "bin_edges_ratio": [round(float(x), 3) for x in edges.tolist()],
            "gaussian_counts": [int(x) for x in hg.tolist()],
            "fat_tail_counts": [int(x) for x in hf.tolist()],
        },
        "limitations": (
            "Model assumes stationary annualized volatility; fat-tail regime uses Student-t(df) "
            "plus Poisson negative jumps. Not a guarantee of future returns."
        ),
    }


def dilution_stress(
    current_shares_cr: float,
    current_pat_cr: float,
    current_price: float,
    *,
    swap_new_shares_cr: float = 0.0,
    warrant_proceeds_cr: float = 0.0,
    warrant_issue_price: float | None = None,
    pe_multiples: tuple[float, ...] = (20.0, 25.0, 30.0, 39.0),
) -> dict[str, Any]:
    """Model EPS dilution & share-price impact from share-swap M&A and convertible warrants."""
    if current_shares_cr <= 0 or current_price <= 0:
        raise ValueError("current_shares_cr and current_price must be positive")
    w_price = warrant_issue_price if (warrant_issue_price and warrant_issue_price > 0) else current_price
    warrant_shares_cr = warrant_proceeds_cr / w_price if warrant_proceeds_cr > 0 else 0.0
    total_new_cr = max(0.0, swap_new_shares_cr) + max(0.0, warrant_shares_cr)
    post_shares_cr = current_shares_cr + total_new_cr

    eps_before = current_pat_cr / current_shares_cr
    eps_after_static = current_pat_cr / post_shares_cr
    dilution_pct = ((total_new_cr / post_shares_cr) * 100.0) if post_shares_cr > 0 else 0.0

    # Break-even PAT required just to keep EPS unchanged post-dilution
    breakeven_pat_cr = eps_before * post_shares_cr
    incremental_pat_needed_cr = breakeven_pat_cr - current_pat_cr

    pe_grid = [
        {
            "pe": float(pe),
            "price_before_inr": round(eps_before * float(pe), 2),
            "price_after_static_eps_inr": round(eps_after_static * float(pe), 2),
        }
        for pe in pe_multiples
    ]
    return {
        "current_shares_cr": round(current_shares_cr, 3),
        "swap_new_shares_cr": round(swap_new_shares_cr, 3),
        "warrant_new_shares_cr": round(warrant_shares_cr, 3),
        "post_shares_cr": round(post_shares_cr, 3),
        "dilution_pct": round(dilution_pct, 2),
        "eps_before_inr": round(eps_before, 4),
        "eps_after_static_inr": round(eps_after_static, 4),
        "breakeven_pat_cr": round(breakeven_pat_cr, 2),
        "incremental_pat_needed_cr": round(incremental_pat_needed_cr, 2),
        "pe_grid": pe_grid,
    }


def margin_pe_matrix(
    revenues_cr: list[float],
    ebitda_margins: list[float],
    shares_cr: float,
    pe_multiples: list[float],
    *,
    pat_of_ebitda: float = 0.56,
) -> dict[str, Any]:
    """Compute implied share price grid across revenue × EBITDA margin × P/E multiple."""
    if shares_cr <= 0 or pat_of_ebitda <= 0:
        raise ValueError("shares_cr and pat_of_ebitda must be positive")
    cells: list[dict[str, Any]] = []
    for rev in revenues_cr:
        for mg in ebitda_margins:
            pat = rev * mg * pat_of_ebitda
            eps = pat / shares_cr
            prices = {f"{pe:.0f}x": round(eps * pe, 2) for pe in pe_multiples}
            cells.append(
                {
                    "revenue_cr": round(float(rev), 1),
                    "ebitda_margin_pct": round(float(mg) * 100.0, 1),
                    "implied_pat_cr": round(pat, 2),
                    "implied_eps_inr": round(eps, 3),
                    "implied_prices_inr": prices,
                }
            )
    return {
        "shares_cr": round(shares_cr, 3),
        "pat_of_ebitda": pat_of_ebitda,
        "pe_multiples": [float(p) for p in pe_multiples],
        "cells": cells,
    }


def split_bonus_guard(raw_closes: list[float], *, drop_threshold: float = -0.45) -> dict[str, Any]:
    """Detect unadjusted corporate-action cliffs (e.g., 1:1 bonus + 1:5 split = 10× factor)."""
    flags: list[dict[str, Any]] = []
    for i in range(1, len(raw_closes)):
        prev_c = float(raw_closes[i - 1])
        cur_c = float(raw_closes[i])
        if prev_c <= 0:
            continue
        ret = (cur_c / prev_c) - 1.0
        if ret <= drop_threshold:
            flags.append(
                {
                    "bar_index": i,
                    "prev_close": round(prev_c, 2),
                    "close": round(cur_c, 2),
                    "pct_drop": round(ret * 100.0, 2),
                    "implied_factor": round(prev_c / max(cur_c, 1e-6), 2),
                    "action": "VERIFY_CORPORATE_ACTION",
                }
            )
    return {
        "flagged_count": len(flags),
        "suspect_corporate_action": len(flags) > 0,
        "flags": flags,
    }


def _python_backtest(
    returns: list[float],
    positions: list[float],
    initial_capital: float,
    cost_bps: float,
    rf_annual: float,
) -> dict[str, Any]:
    equity = float(initial_capital)
    peak = equity
    max_dd = 0.0
    prev_pos = 0.0
    cost_rate = cost_bps / 10_000.0
    rf_daily = rf_annual / 252.0
    strat_rets: list[float] = []
    for r, p in zip(returns, positions, strict=True):
        turn = abs(p - prev_pos)
        net_r = p * r - turn * cost_rate
        equity *= 1.0 + net_r
        if equity > peak:
            peak = equity
        dd = equity / peak - 1.0 if peak > 0 else 0.0
        if dd < max_dd:
            max_dd = dd
        strat_rets.append(net_r)
        prev_pos = p
    n = len(strat_rets)
    arr = np.asarray(strat_rets, dtype=np.float64)
    total_ret = equity / initial_capital - 1.0
    cagr = (equity / initial_capital) ** (252.0 / n) - 1.0 if n > 0 and equity > 0 else 0.0
    ann_vol = float(arr.std(ddof=1) * math.sqrt(252.0)) if n > 1 else 0.0
    excess = arr - rf_daily
    sharpe = float((excess.mean() / arr.std(ddof=1)) * math.sqrt(252.0)) if n > 1 and arr.std(ddof=1) > 0 else 0.0
    downside = np.minimum(excess, 0.0)
    d_std = float(np.sqrt(np.mean(downside ** 2))) if n > 0 else 0.0
    sortino = float((excess.mean() / d_std) * math.sqrt(252.0)) if d_std > 0 else 0.0
    return {
        "final_equity": round(equity, 2),
        "total_return": round(total_ret, 6),
        "cagr": round(cagr, 6),
        "ann_vol": round(ann_vol, 6),
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "max_drawdown": round(max_dd, 6),
    }


def strategy_stress_backtest(
    closes: list[float],
    *,
    initial_capital: float = 100_000.0,
    cost_bps: float = 15.0,
    rf_annual: float = 0.06,
    sma_window: int = 20,
    backend: str = "auto",
) -> dict[str, Any]:
    """Compare point-in-time Buy-and-Hold vs SMA trend filter (zero look-ahead)."""
    if len(closes) < sma_window + 5:
        raise ValueError(f"Need at least {sma_window + 5} closes for trend backtest")
    c = np.asarray(closes, dtype=np.float64)
    rets = (c[1:] / c[:-1]) - 1.0
    bh_pos = [1.0] * len(rets)
    sma_pos: list[float] = []
    for i in range(1, len(c)):
        if i < sma_window:
            sma_pos.append(0.0)
        else:
            # Strict point-in-time: uses close[i-1] vs SMA ending at i-1 to decide bar i
            win_mean = float(c[i - sma_window : i].mean())
            sma_pos.append(1.0 if c[i - 1] >= win_mean else 0.0)

    def _run(pos: list[float]) -> tuple[dict[str, Any], str]:
        if backend in ("auto", "rust"):
            res = native_backtest(
                rets.tolist(),
                pos,
                initial_capital=initial_capital,
                cost_bps=cost_bps,
                rf_annual=rf_annual,
                backend=backend,
            )
            if res is not None:
                return (
                    {k: round(float(res[k]), 6 if k in ("total_return", "cagr", "ann_vol", "max_drawdown") else 4 if k in ("sharpe", "sortino") else 2) for k in ("final_equity", "total_return", "cagr", "ann_vol", "sharpe", "sortino", "max_drawdown")},
                    "rust",
                )
        return _python_backtest(rets.tolist(), pos, initial_capital, cost_bps, rf_annual), "python"

    bh, b1 = _run(bh_pos)
    tr, _ = _run(sma_pos)
    time_in_mkt = (sum(sma_pos) / len(sma_pos)) * 100.0 if sma_pos else 0.0
    return {
        "backend": b1,
        "bars": len(closes),
        "initial_capital_inr": round(initial_capital, 2),
        "cost_bps": cost_bps,
        "sma_window": sma_window,
        "time_in_market_pct": round(time_in_mkt, 1),
        "buy_and_hold": bh,
        "sma_trend_filter": tr,
    }
