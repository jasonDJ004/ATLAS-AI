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


BASELINE_INDEX_VOL = 0.16
_MAX_DOWNSIDE_SHOCK = -0.95
_MAX_UPSIDE_SHOCK = 5.0

REGIME_SHOCK_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "covid_sharp_crash",
        "plain_label": "Sudden Market Panic (COVID-like −38% Nifty)",
        "tech_label": "Index Shock −38% · Beta/Vol Scaled",
        "market_shock": -0.38,
        "panic_multiplier": 1.0,
        "why": (
            "In a fast global panic, investors rush to cash and sell stocks together — "
            "even healthy businesses drop sharply while cash stays flat."
        ),
    },
    {
        "id": "rate_hike_grind_2022",
        "plain_label": "Rising Interest Rates Grind (−16% Nifty)",
        "tech_label": "Index Shock −16% · Beta/Vol Scaled",
        "market_shock": -0.16,
        "panic_multiplier": 1.0,
        "why": (
            "Higher interest rates make safe deposits pay more and squeeze the profit multiple "
            "buyers are willing to pay for stocks over several months."
        ),
    },
    {
        "id": "smallcap_liquidity_freeze",
        "plain_label": "Small-Stock Selling Freeze (−25% index, 1.5× panic)",
        "tech_label": "Index Shock −25% × 1.5 Liquidity Stress",
        "market_shock": -0.25,
        "panic_multiplier": 1.5,
        "why": (
            "When buyers step back in smaller or shakier stocks, sellers have to accept steep "
            "discounts to exit quickly — often 1.5× worse than the broad index."
        ),
    },
    {
        "id": "bull_momentum_rally",
        "plain_label": "Strong Bull Rally (+30% Nifty)",
        "tech_label": "Index Shock +30% · Beta/Vol Scaled",
        "market_shock": 0.30,
        "panic_multiplier": 1.0,
        "why": (
            "Strong earnings, falling fear, and steady inflows lift prices broadly — "
            "though keeping some cash means that slice earns nothing during the rally."
        ),
    },
)


def _round_finite(value: float, digits: int = 2) -> float:
    if not math.isfinite(value):
        raise ValueError(f"Non-finite numeric value encountered: {value}")
    return round(float(value), digits)


def _horizon_plain_label(months: int) -> str:
    if months >= 12 and months % 12 == 0:
        years = months // 12
        return f"{years} Year" if years == 1 else f"{years} Years"
    return f"{months} Month" if months == 1 else f"{months} Months"


def replay_regime_shocks(
    symbol: str,
    position_value: float,
    *,
    beta: float = 1.0,
    ann_vol: float = 0.25,
    cash: float = 0.0,
    backend: str = "auto",
) -> dict[str, Any]:
    """Replay 4 Indian market regime shocks scaled by beta and volatility (cash held flat).

    Scale factor blends systematic sensitivity (`beta`) with relative yearly price swing
    (`ann_vol / 0.16`, baseline Nifty volatility 16%) so low-beta but high-volatility stocks
    still reflect realistic crash stress. Downside shocks are clipped at −95%.
    """
    pos = float(position_value)
    cash_v = float(cash)
    beta_v = float(beta)
    vol_v = float(ann_vol)
    if not all(math.isfinite(x) for x in (pos, cash_v, beta_v, vol_v)):
        raise ValueError("position_value, cash, beta, and ann_vol must be finite")
    if pos < 0.0 or cash_v < 0.0 or (pos + cash_v) <= 0.0:
        raise ValueError("position_value and cash must be non-negative with positive total")
    if vol_v < 0.0:
        raise ValueError("ann_vol must be non-negative")

    total = pos + cash_v
    vol_ratio = vol_v / BASELINE_INDEX_VOL
    # 50/50 blend matches 1.0x at Nifty-like (beta=1.0, ann_vol=16%) while keeping both inputs active.
    scale = 0.5 * beta_v + 0.5 * vol_ratio

    scaled_shocks: list[float] = []
    clipped_flags: list[bool] = []
    for spec in REGIME_SHOCK_SPECS:
        raw_shock = float(spec["market_shock"]) * float(spec["panic_multiplier"]) * scale
        clipped_shock = max(_MAX_DOWNSIDE_SHOCK, min(_MAX_UPSIDE_SHOCK, raw_shock))
        scaled_shocks.append(clipped_shock)
        clipped_flags.append(clipped_shock != raw_shock)

    shock_matrix = [[s] for s in scaled_shocks]
    used_backend = "python"
    native = None
    if backend in ("auto", "rust"):
        native = native_stress_shocks([pos], shock_matrix, cash=cash_v, backend=backend)

    regimes: list[dict[str, Any]] = []
    if native is not None:
        used_backend = "rust"
        losses = [float(row["loss"]) for row in native]
    else:
        losses = [-pos * s for s in scaled_shocks]

    for spec, shk, loss, was_clipped in zip(
        REGIME_SHOCK_SPECS, scaled_shocks, losses, clipped_flags, strict=True
    ):
        regimes.append(
            {
                "id": spec["id"],
                "plain_label": spec["plain_label"],
                "tech_label": spec["tech_label"],
                "why": spec["why"],
                "market_shock_pct": _round_finite(float(spec["market_shock"]) * 100.0, 2),
                "panic_multiplier": float(spec["panic_multiplier"]),
                "shock_pct": _round_finite(shk * 100.0, 2),
                "pnl_inr": _round_finite(-loss, 2),
                "loss_inr": _round_finite(loss, 2),
                "portfolio_after_inr": _round_finite(total - loss, 2),
                "portfolio_impact_pct": _round_finite((-loss / total) * 100.0, 2),
                "clipped": was_clipped,
            }
        )

    worst = max(regimes, key=lambda r: r["loss_inr"])
    best = max(regimes, key=lambda r: r["pnl_inr"])
    return {
        "symbol": symbol,
        "backend": used_backend,
        "plain_title": "Past-Style Market Weather Replay",
        "tech_title": "Historical Regime Shock Replay (Beta & Volatility Scaled)",
        "position_value_inr": _round_finite(pos, 2),
        "cash_inr": _round_finite(cash_v, 2),
        "total_portfolio_inr": _round_finite(total, 2),
        "weight_pct": _round_finite((pos / total) * 100.0, 2),
        "beta": _round_finite(beta_v, 4),
        "ann_vol_pct": _round_finite(vol_v * 100.0, 2),
        "baseline_index_vol_pct": _round_finite(BASELINE_INDEX_VOL * 100.0, 2),
        "scale_factor": _round_finite(scale, 4),
        "worst_case_id": worst["id"],
        "worst_case_loss_inr": worst["loss_inr"],
        "regimes": regimes,
        "plain_summary": (
            f"Worst replay is {worst['plain_label']} ({worst['shock_pct']:+.2f}% on {symbol}, "
            f"₹{abs(worst['loss_inr']):,.2f} loss with cash held flat); best is "
            f"{best['plain_label']} ({'+' if best['pnl_inr'] >= 0 else '−'}₹{abs(best['pnl_inr']):,.2f})."
        ),
        "methodology": (
            "Scales each Nifty regime shock by 0.5×beta + 0.5×(ann_vol / 0.16), applies the "
            "1.5× liquidity multiplier on the small-stock freeze, clips losses at −95%, "
            "and holds cash flat. Stress replay — not a forecast."
        ),
    }


def sip_vs_lumpsum_sim(
    price: float,
    ann_vol: float,
    total_budget: float,
    *,
    drift_ann: float = 0.08,
    months: int = 12,
    sip_installments: int = 6,
    paths: int = 10_000,
    seed: int = 42,
    backend: str = "auto",
) -> dict[str, Any]:
    """Compare investing all at once (Lump Sum) vs monthly slices (SIP) on identical paths.

    Uninvested SIP cash is held flat at 0% return between monthly installments.
    All drawdown percentages are negative (e.g., −18.4 means an average 18.4% peak-to-trough drop).
    """
    price_v = float(price)
    vol_v = float(ann_vol)
    budget_v = float(total_budget)
    drift_v = float(drift_ann)
    if not all(math.isfinite(x) for x in (price_v, vol_v, budget_v, drift_v)):
        raise ValueError("price, ann_vol, total_budget, and drift_ann must be finite")
    if price_v <= 0.0 or budget_v <= 0.0 or vol_v < 0.0:
        raise ValueError("price and total_budget must be positive and ann_vol non-negative")
    if months < 1 or sip_installments < 1 or sip_installments > months:
        raise ValueError("Require 1 <= sip_installments <= months")
    if paths < 20:
        raise ValueError("paths must be >= 20")

    dt = 1.0 / 12.0
    mu_m = (drift_v - 0.5 * vol_v * vol_v) * dt
    sig_m = vol_v * math.sqrt(dt)

    rng = np.random.default_rng(seed)
    z = rng.standard_normal((paths, months))
    log_rets = np.clip(mu_m + sig_m * z, -4.0, 4.0)
    gross_rets = np.exp(log_rets)

    # Lump Sum: full budget invested at start of month 0.
    ls_vals = np.empty((paths, months + 1), dtype=np.float64)
    ls_vals[:, 0] = budget_v
    ls_vals[:, 1:] = budget_v * np.cumprod(gross_rets, axis=1)

    # SIP: equal slices invested at start of months 0..sip_installments-1; uninvested cash held flat.
    installment = budget_v / sip_installments
    sip_vals = np.empty((paths, months + 1), dtype=np.float64)
    sip_vals[:, 0] = budget_v
    sip_invested = np.zeros(paths, dtype=np.float64)
    sip_cash = budget_v
    for m in range(months):
        if m < sip_installments:
            sip_invested += installment
            sip_cash = max(0.0, budget_v - installment * (m + 1))
        sip_invested = sip_invested * gross_rets[:, m]
        sip_vals[:, m + 1] = sip_invested + sip_cash

    def _summarize_path_values(
        vals: np.ndarray, plain_label: str, tech_label: str, plain_note: str
    ) -> dict[str, Any]:
        term = vals[:, -1]
        losses = budget_v - term
        _, es95, used_backend = _compute_tail(losses, 0.95, backend)
        p5, med, p95 = np.percentile(term, [5, 50, 95]).tolist()
        peaks = np.maximum.accumulate(vals, axis=1)
        max_dd_per_path = np.min((vals / peaks) - 1.0, axis=1)
        avg_max_dd_pct = float(np.mean(max_dd_per_path)) * 100.0
        prob_loss_pct = float(np.mean(term < budget_v - 1e-9)) * 100.0
        return {
            "backend": used_backend,
            "plain_label": plain_label,
            "tech_label": tech_label,
            "median": _round_finite(med, 2),
            "p5": _round_finite(p5, 2),
            "p95": _round_finite(p95, 2),
            "es95_loss": _round_finite(es95, 2),
            "avg_max_dd_pct": _round_finite(avg_max_dd_pct, 2),
            "prob_loss_pct": _round_finite(prob_loss_pct, 2),
            "plain_note": plain_note,
        }

    ls_summary = _summarize_path_values(
        ls_vals,
        "Invest All At Once",
        "Lump Sum (t=0 full entry)",
        (
            f"Puts all ₹{budget_v:,.0f} to work on day 1 — captures more upside when markets climb, "
            "but feels the full bump if prices fall early."
        ),
    )
    sip_summary = _summarize_path_values(
        sip_vals,
        f"Invest Monthly ({sip_installments} Slices)",
        f"SIP / Staggered Entry ({sip_installments}m, cash flat)",
        (
            f"Spreads ₹{budget_v:,.0f} into {sip_installments} monthly slices of ₹{installment:,.0f} "
            "while waiting cash sits flat — cushions early drops and smooths the ride."
        ),
    )

    term_ls = ls_vals[:, -1]
    term_sip = sip_vals[:, -1]
    sip_win_rate_pct = float(np.mean(term_sip > term_ls + 1e-9)) * 100.0
    tie_rate_pct = float(np.mean(np.abs(term_sip - term_ls) <= 1e-9)) * 100.0

    dd_gap = abs(ls_summary["avg_max_dd_pct"]) - abs(sip_summary["avg_max_dd_pct"])
    med_gap = ls_summary["median"] - sip_summary["median"]
    if sip_installments == 1:
        takeaway = (
            "With 1 slice, monthly investing equals investing all at once on every simulated path."
        )
    elif med_gap >= 0:
        takeaway = (
            f"On typical paths, investing all at once finishes ₹{med_gap:,.0f} ahead, "
            f"while monthly slices win {sip_win_rate_pct:.1f}% of the time and trim the "
            f"average biggest drop by {dd_gap:.2f} percentage points."
        )
    else:
        takeaway = (
            f"On these assumptions, monthly slices finish ₹{abs(med_gap):,.0f} ahead at the median "
            f"(winning {sip_win_rate_pct:.1f}% of paths) and trim the average biggest drop by "
            f"{dd_gap:.2f} percentage points."
        )

    return {
        "price_inr": _round_finite(price_v, 2),
        "total_budget_inr": _round_finite(budget_v, 2),
        "ann_vol_pct": _round_finite(vol_v * 100.0, 2),
        "drift_ann_pct": _round_finite(drift_v * 100.0, 2),
        "months": int(months),
        "sip_installments": int(sip_installments),
        "monthly_installment_inr": _round_finite(installment, 2),
        "paths": int(paths),
        "seed": int(seed),
        "backend": sip_summary["backend"],
        "plain_title": "All At Once vs Monthly Slices (Same Market Paths)",
        "tech_title": "Lump Sum vs Staggered SIP (Correlated Monthly GBM)",
        "lump_sum": ls_summary,
        "sip": sip_summary,
        "sip_win_rate_pct": _round_finite(sip_win_rate_pct, 2),
        "tie_rate_pct": _round_finite(tie_rate_pct, 2),
        "plain_takeaway": takeaway,
        "limitations": (
            "Uninvested SIP cash assumes 0% return, zero brokerage/STT/slippage, and constant "
            "volatility. Identical random paths ensure a fair comparison, not a return guarantee."
        ),
    }


def horizon_risk_cone(
    price: float,
    ann_vol: float,
    *,
    position_value: float = 100_000.0,
    drift_ann: float = 0.0,
    horizons_months: tuple[int, ...] = (1, 3, 6, 12),
    paths: int = 10_000,
    seed: int = 42,
    backend: str = "auto",
) -> dict[str, Any]:
    """Build time-growing uncertainty bands across horizons using fat_tail_monte_carlo()."""
    if not horizons_months:
        raise ValueError("horizons_months must be non-empty")
    ordered_months = sorted(int(m) for m in horizons_months)
    if any(m not in (1, 3, 6, 12, 36, 60) for m in ordered_months):
        raise ValueError("Each horizon in horizons_months must be in {1, 3, 6, 12, 36, 60}")

    horizons: list[dict[str, Any]] = []
    used_backend = "python"
    for m in ordered_months:
        mc = fat_tail_monte_carlo(
            price,
            ann_vol,
            position_value=position_value,
            drift_ann=drift_ann,
            months=m,
            paths=paths,
            seed=seed,
            backend=backend,
        )
        used_backend = mc["backend"]
        fat = mc["fat_tail_jump"]
        gauss = mc["gaussian"]
        label = _horizon_plain_label(m)
        horizons.append(
            {
                "months": m,
                "plain_label": label,
                "tech_label": f"Crash-Aware (Student-t + Jump) · {m}M",
                "p5": fat["p5"],
                "p25": fat["p25"],
                "median": fat["median"],
                "p75": fat["p75"],
                "p95": fat["p95"],
                "es95_loss": fat["es95_loss"],
                "es99_loss": fat["es99_loss"],
                "prob_loss_pct": fat["prob_loss_pct"],
                "implied_p5_price": fat["implied_p5_price"],
                "implied_median_price": fat["implied_median_price"],
                "implied_p95_price": fat["implied_p95_price"],
                "gaussian_p5": gauss["p5"],
                "gaussian_p95": gauss["p95"],
                "gaussian_es95_loss": gauss["es95_loss"],
            }
        )

    first_h, last_h = horizons[0], horizons[-1]
    return {
        "price_inr": _round_finite(float(price), 2),
        "position_value_inr": _round_finite(float(position_value), 2),
        "ann_vol_pct": _round_finite(float(ann_vol) * 100.0, 2),
        "drift_ann_pct": _round_finite(float(drift_ann) * 100.0, 2),
        "paths": int(paths),
        "seed": int(seed),
        "backend": used_backend,
        "plain_title": "How Wide Can the Price Swing Over Time?",
        "tech_title": "Multi-Horizon Risk Cone (Student-t + Jump-Diffusion)",
        "horizons": horizons,
        "plain_takeaway": (
            f"Worst 1-in-20 average loss (ES 95%) widens from ₹{first_h['es95_loss']:,.0f} "
            f"over {first_h['plain_label']} to ₹{last_h['es95_loss']:,.0f} over "
            f"{last_h['plain_label']} — longer holding windows allow bigger swings."
        ),
        "limitations": (
            "Reuses stationary annualized volatility with Student-t(df=4) fat tails and "
            "Poisson negative jumps at each horizon. Illustrative risk cone, not a prediction."
        ),
    }


def recovery_table(
    drawdowns_pct: tuple[float, ...] = (-10.0, -20.0, -33.5, -50.0, -70.0),
    position_value: float = 100_000.0,
) -> dict[str, Any]:
    """Compute exact break-even gain required after each percentage drawdown."""
    pos = float(position_value)
    if not math.isfinite(pos) or pos <= 0.0:
        raise ValueError("position_value must be finite and positive")
    if not drawdowns_pct:
        raise ValueError("drawdowns_pct must be non-empty")

    rows: list[dict[str, Any]] = []
    for raw_dd in drawdowns_pct:
        dd = float(raw_dd)
        if not math.isfinite(dd) or dd <= -100.0 or dd > 0.0:
            raise ValueError("Each drawdown_pct must be finite and in (-100, 0]")
        frac = dd / 100.0
        needed_gain = ((1.0 / (1.0 + frac)) - 1.0) * 100.0
        remaining = pos * (1.0 + frac)
        loss = pos - remaining
        dd_r = _round_finite(dd, 2)
        gain_r = _round_finite(needed_gain, 2)
        rem_r = _round_finite(remaining, 2)
        loss_r = _round_finite(loss, 2)
        if dd == 0.0:
            lesson = "No drop — 0% gain needed to stay at break-even."
            plain_label = "0% drop → 0% needed"
        else:
            drop_txt = f"{abs(dd_r):g}"
            gain_txt = f"{gain_r:g}"
            lesson = (
                f"After a −{drop_txt}% drop, the stock must climb +{gain_txt}% just to break even "
                f"(₹{rem_r:,.2f} back to ₹{pos:,.2f})."
            )
            plain_label = f"−{drop_txt}% drop → +{gain_txt}% needed"
        rows.append(
            {
                "drawdown_pct": dd_r,
                "needed_gain_pct": gain_r,
                "remaining_value_inr": rem_r,
                "loss_inr": loss_r,
                "gain_needed_inr": loss_r,
                "plain_label": plain_label,
                "plain_lesson": lesson,
            }
        )

    return {
        "position_value_inr": _round_finite(pos, 2),
        "plain_title": "Why Big Drops Need Much Bigger Climbs to Recover",
        "tech_title": "Drawdown Recovery Asymmetry Table",
        "plain_summary": (
            "Losses shrink the base your money compounds from, so the same rupee gap "
            "requires a progressively steeper percentage rebound."
        ),
        "rows": rows,
    }

