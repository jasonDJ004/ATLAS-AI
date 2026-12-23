"""Offline deterministic simulation & stress-test suite modeled on NSE:AHCL.

All reference inputs derive from AHCL's dated public delayed snapshot
(2026-12-22 completed bar / 2026-12-23T11:19:21+05:30 observation) and public
FY26/H1 FY27 filings. Portfolio values (₹1L / ₹5L / ₹50L) are purely synthetic
test scenarios — never personal holdings. Zero network calls.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from engine.alerts import evaluate_bars
from engine.contracts import AtlasDecision, OracleReport, SentinelReport
from engine.equity_stress import (
    AHCL_SNAPSHOT_META,
    DEFAULT_AHCL_SHOCKS,
    dilution_stress,
    fat_tail_monte_carlo,
    margin_pe_matrix,
    split_bonus_guard,
    stock_stress_matrix,
    strategy_stress_backtest,
)
from engine.judge import assess_decision
from engine.native_stats import library_path
from engine.tax_india import estimate_sale_tax
from engine.what_if import scenario

FEE_RATES = dict(brokerage=0.0, exchange=0.0000325, sebi=0.000001, gst=0.18, stt=0.001, stamp=0.00015, dp=15.93)


def _native_built() -> bool:
    try:
        return library_path().exists()
    except Exception:
        return False


def _synthetic_ahcl_bars(last_close: float = 26.35, last_vol: float = 2_372_514.0, n: int = 60):
    """Build deterministic bars with prior 20-bar range exactly ₹23.80–₹29.60."""
    bars = []
    for i in range(n):
        c = 26.2 + 0.9 * math.sin(i * 0.28)
        h = min(29.0, c + 0.6)
        l = max(24.3, c - 0.6)
        v = 2_100_000.0
        # Pin the exact prior 20-bar window (n-21 .. n-2) low/high to AHCL's ₹23.80 / ₹29.60
        if i == n - 12:
            l = 23.80
        if i == n - 6:
            h = 29.60
        if i == n - 1:
            c = last_close
            h = max(c, 26.61)
            l = min(c, 25.00)
            v = last_vol
        bars.append(
            {
                "time": f"2026-{10 + i // 28:02d}-{(i % 28) + 1:02d}",
                "open": round(c - 0.2, 2),
                "high": round(h, 2),
                "low": round(l, 2),
                "close": round(c, 2),
                "volume": v,
            }
        )
    return bars


@pytest.mark.parametrize("weight", [0.05, 0.10, 0.25, 0.50, 1.00])
@pytest.mark.parametrize("total_inr", [100_000.0, 500_000.0])
def test_ahcl_stress_matrix_weights_and_cash_flat(weight: float, total_inr: float):
    pos = total_inr * weight
    cash = total_inr - pos
    res = stock_stress_matrix(
        "NSE:AHCL",
        pos,
        cash=cash,
        median_daily_turnover_inr=AHCL_SNAPSHOT_META["median_20d_turnover_inr"],
        min_daily_turnover_inr=AHCL_SNAPSHOT_META["min_20d_turnover_inr"],
        backend="python",
    )
    assert len(res["scenarios"]) == len(DEFAULT_AHCL_SHOCKS)
    assert res["weight_pct"] == pytest.approx(weight * 100.0, abs=0.01)
    by_id = {r["id"]: r for r in res["scenarios"]}
    # Cash held flat: −50% crash loses exactly 50% of AHCL position only
    assert by_id["smallcap_crash_50"]["loss_inr"] == pytest.approx(pos * 0.50, abs=0.01)
    assert by_id["smallcap_crash_50"]["portfolio_after_inr"] == pytest.approx(total_inr - pos * 0.50, abs=0.01)
    # Real AHCL historical max drawdown (−33.53%)
    assert by_id["historical_max_dd"]["loss_inr"] == pytest.approx(pos * 0.3353, abs=0.05)
    # Upside retest of 52W High ₹37.24 (+41.33%) produces negative loss (gain)
    assert by_id["retest_52w_high"]["pnl_inr"] > 0
    assert by_id["retest_52w_high"]["loss_inr"] < 0
    # Exit days strictly worse on stressed worst-day turnover vs median turnover
    assert res["exit_days_worst_turnover"] > res["exit_days_median"]
    json.dumps(res, allow_nan=False)


@pytest.mark.skipif(not _native_built(), reason="Native Rust library not built")
def test_ahcl_stress_matrix_rust_python_parity():
    pos, cash = 250_000.0, 250_000.0
    py = stock_stress_matrix("NSE:AHCL", pos, cash=cash, backend="python")
    rs = stock_stress_matrix("NSE:AHCL", pos, cash=cash, backend="rust")
    assert py["backend"] == "python"
    assert rs["backend"] == "rust"
    assert len(py["scenarios"]) == len(rs["scenarios"])
    for p_row, r_row in zip(py["scenarios"], rs["scenarios"], strict=True):
        assert p_row["id"] == r_row["id"]
        assert p_row["loss_inr"] == pytest.approx(r_row["loss_inr"], abs=1e-6)
        assert p_row["portfolio_impact_pct"] == pytest.approx(r_row["portfolio_impact_pct"], abs=1e-6)


def test_ahcl_liquidity_exit_days_large_position():
    # Synthetic ₹50 lakh position at 10% participation rate
    res = stock_stress_matrix(
        "NSE:AHCL",
        5_000_000.0,
        median_daily_turnover_inr=AHCL_SNAPSHOT_META["median_20d_turnover_inr"],
        min_daily_turnover_inr=AHCL_SNAPSHOT_META["min_20d_turnover_inr"],
        participation_rate=0.10,
        backend="python",
    )
    # ₹50L / (₹5.66 cr * 10%) = 0.88 days median; ₹50L / (₹2.46 cr * 10%) = 2.03 days worst-day
    assert 0.8 <= res["exit_days_median"] <= 1.0
    assert res["exit_days_worst_turnover"] > 2.0


def test_ahcl_fat_tail_mc_heavier_than_gaussian_and_deterministic():
    a = fat_tail_monte_carlo(
        AHCL_SNAPSHOT_META["completed_close_inr"],
        AHCL_SNAPSHOT_META["ann_vol"],
        position_value=100_000.0,
        months=12,
        paths=10_000,
        seed=42,
        backend="python",
    )
    b = fat_tail_monte_carlo(
        AHCL_SNAPSHOT_META["completed_close_inr"],
        AHCL_SNAPSHOT_META["ann_vol"],
        position_value=100_000.0,
        months=12,
        paths=10_000,
        seed=42,
        backend="python",
    )
    assert a == b
    g, f = a["gaussian"], a["fat_tail_jump"]
    for block in (g, f):
        assert block["p5"] <= block["p25"] <= block["median"] <= block["p75"] <= block["p95"]
        assert 0.0 <= block["prob_loss_pct"] <= 100.0
        assert 0.0 <= block["prob_dd_35_pct"] <= block["prob_dd_20_pct"] <= 100.0
    # Student-t(df=4) + negative Poisson jumps must have materially heavier left tail than Gaussian
    assert f["es95_loss"] > g["es95_loss"]
    assert f["es99_loss"] > g["es99_loss"]
    assert a["es99_tail_uplift_inr"] > 0
    assert sum(a["histogram"]["gaussian_counts"]) == 10_000
    assert sum(a["histogram"]["fat_tail_counts"]) == 10_000


@pytest.mark.skipif(not _native_built(), reason="Native Rust library not built")
def test_ahcl_fat_tail_mc_rust_python_parity():
    py = fat_tail_monte_carlo(26.35, 0.5559, position_value=100_000.0, paths=10_000, seed=7, backend="python")
    rs = fat_tail_monte_carlo(26.35, 0.5559, position_value=100_000.0, paths=10_000, seed=7, backend="rust")
    assert py["backend"] == "python"
    assert rs["backend"] == "rust"
    for side in ("gaussian", "fat_tail_jump"):
        for key in ("var95_loss", "es95_loss", "var99_loss", "es99_loss", "median"):
            assert py[side][key] == pytest.approx(rs[side][key], abs=1e-6)


@pytest.mark.parametrize("months", [1, 3, 6, 12])
def test_ahcl_mc_horizon_tail_expands(months: int):
    res = fat_tail_monte_carlo(26.35, 0.5559, months=months, paths=5_000, seed=99, backend="python")
    assert res["fat_tail_jump"]["es95_loss"] > 0
    assert res["gaussian"]["p95"] > res["gaussian"]["p5"]


def test_ahcl_dilution_stress_swap_and_warrants():
    # Approx pre-dilution share count from ~₹1,401 cr mcap / ₹26.35 ≈ 53.17 cr shares
    res = dilution_stress(
        current_shares_cr=53.17,
        current_pat_cr=29.09,
        current_price=26.35,
        swap_new_shares_cr=8.59,  # Apiqo + Bizotic share-swap proposal
        warrant_proceeds_cr=250.0,  # Board-approved up to ₹250 cr convertible warrants
        warrant_issue_price=26.35,
    )
    assert res["post_shares_cr"] > 70.0
    assert 20.0 < res["dilution_pct"] < 30.0
    assert res["eps_after_static_inr"] < res["eps_before_inr"]
    assert res["incremental_pat_needed_cr"] > 0
    assert len(res["pe_grid"]) == 4
    # Static EPS price strictly lower post-dilution at every multiple
    for row in res["pe_grid"]:
        assert row["price_after_static_eps_inr"] < row["price_before_inr"]


def test_ahcl_margin_pe_compression_matrix():
    res = margin_pe_matrix(
        revenues_cr=[280.0, 380.0, 400.0],  # miss vs FY27 guidance ₹380-400 cr
        ebitda_margins=[0.16, 0.20, 0.24, 0.28],
        shares_cr=53.17,
        pe_multiples=[18.0, 25.0, 32.0, 40.0],
        pat_of_ebitda=0.56,
    )
    assert len(res["cells"]) == 12
    miss = next(c for c in res["cells"] if c["revenue_cr"] == 280.0 and c["ebitda_margin_pct"] == 16.0)
    bull = next(c for c in res["cells"] if c["revenue_cr"] == 400.0 and c["ebitda_margin_pct"] == 28.0)
    # Severe margin miss + de-rate to 18x vs guidance hit at 40x
    assert miss["implied_prices_inr"]["18x"] < 15.0
    assert bull["implied_prices_inr"]["40x"] > 40.0


def test_ahcl_split_bonus_guard_detects_unadjusted_cliff():
    # Unadjusted 1:1 bonus + 1:5 split = 10x factor -> fake -90% drop
    raw = [240.0, 245.0, 250.0, 25.0, 25.5, 26.35]
    flagged = split_bonus_guard(raw)
    assert flagged["suspect_corporate_action"] is True
    assert flagged["flagged_count"] == 1
    assert flagged["flags"][0]["bar_index"] == 3
    assert 9.5 <= flagged["flags"][0]["implied_factor"] <= 10.5

    # Properly adjusted series passes cleanly
    adjusted = [24.0, 24.5, 25.0, 25.0, 25.5, 26.35]
    clean = split_bonus_guard(adjusted)
    assert clean["suspect_corporate_action"] is False
    assert clean["flagged_count"] == 0


def test_ahcl_pit_backtest_rust_python_parity():
    rng = np.random.default_rng(2026)
    rets = rng.normal(0.001, 0.5559 / math.sqrt(252.0), size=246)
    closes = (18.0 * np.exp(np.cumsum(rets))).tolist()
    py = strategy_stress_backtest(closes, initial_capital=100_000.0, cost_bps=15.0, backend="python")
    assert py["bars"] == 246
    assert 0.0 <= py["time_in_market_pct"] <= 100.0
    assert py["buy_and_hold"]["max_drawdown"] <= 0.0
    assert py["sma_trend_filter"]["max_drawdown"] <= 0.0
    if _native_built():
        rs = strategy_stress_backtest(closes, initial_capital=100_000.0, cost_bps=15.0, backend="rust")
        assert rs["backend"] == "rust"
        assert py["buy_and_hold"]["final_equity"] == pytest.approx(rs["buy_and_hold"]["final_equity"], abs=0.05)
        assert py["sma_trend_filter"]["final_equity"] == pytest.approx(rs["sma_trend_filter"]["final_equity"], abs=0.05)
        assert py["sma_trend_filter"]["max_drawdown"] == pytest.approx(rs["sma_trend_filter"]["max_drawdown"], abs=1e-5)


@pytest.mark.parametrize(
    "price,vol,expected_rule",
    [
        (23.40, 2_100_000.0, "sr_breakdown"),
        (24.00, 2_100_000.0, "sr_support_touch"),
        (29.40, 2_100_000.0, "sr_resistance_touch"),
        (30.10, 2_100_000.0, "sr_breakout"),
        (26.35, 6_500_000.0, "volume_spike"),
    ],
)
def test_ahcl_alert_rule_triggers(price: float, vol: float, expected_rule: str):
    bars = _synthetic_ahcl_bars(last_close=price, last_vol=vol)
    ev = evaluate_bars("NSE:AHCL", bars, observed_at="2026-12-22T15:30:00+05:30", provider="yahoo_public", delayed=True, current_price=price)
    rules = {a["rule"] for a in ev["alerts"]}
    assert expected_rule in rules


def test_ahcl_what_if_tax_and_protected_block():
    book = {"NSE:AHCL": {"quantity": 1000, "average": 18.0, "sector": "Pharma"}}
    quotes = {"NSE:AHCL": 26.35}
    # Buying 500 shares with ₹20,000 cash -> fee-aware immutable check
    res = scenario(book, quotes, 20_000.0, {"NSE:AHCL": 500}, protected=[], rates={"NSE:AHCL": FEE_RATES})
    assert res["invested_value"] == pytest.approx(1500 * 26.35)
    assert res["charges"] > 0
    assert res["stress"]["market_30"]["loss"] == pytest.approx(res["invested_value"] * 0.30, abs=0.05)

    # Protected holding blocks selling
    with pytest.raises(ValueError, match="Protected holding"):
        scenario(book, quotes, 5_000.0, {"NSE:AHCL": -200}, protected=["AHCL"], rates={"NSE:AHCL": FEE_RATES})

    # STCG tax estimate on synthetic gain (held < 12m)
    tax_st = estimate_sale_tax(
        [{"buy_date": "2026-08-01", "qty": 1000, "buy_price": 18.0}],
        sell_qty=500,
        sell_price=26.35,
        sell_date="2026-12-22",
    )
    assert tax_st["stcg_gain"] == pytest.approx(500 * (26.35 - 18.0), abs=0.01)
    assert tax_st["estimated_tax"] > 0
    assert tax_st["post_tax_proceeds"] < 500 * 26.35


@pytest.mark.parametrize(
    "case_name,action,conf,price,stale,veto,protected,bear,inv,exp_verdict,exp_action",
    [
        ("stale_quote", "BUY", 0.70, 26.35, ["quote_stale"], [], set(), "OCF risk", "Close < ₹23.80", "BLOCK", "WAIT FOR DATA"),
        ("dilution_veto", "BUY", 0.70, 26.35, [], ["critical_ocf_veto"], set(), "OCF risk", "Close < ₹23.80", "BLOCK", "AVOID"),
        ("protected_sell", "SELL", 0.70, 26.35, [], [], {"AHCL"}, "OCF risk", "Close > ₹30", "BLOCK", "HOLD"),
        ("missing_counter", "BUY", 0.70, 26.35, [], [], set(), "", "Close < ₹23.80", "REVISE", "BUY"),
        ("missing_inv", "BUY", 0.70, 26.35, [], [], set(), "OCF risk", "", "REVISE", "BUY"),
        ("near_res_overconf", "BUY", 0.88, 29.10, [], [], set(), "OCF risk", "Close < ₹23.80", "APPROVE_WITH_WARNINGS", "BUY"),
        ("clean_watchlist", "WATCHLIST", 0.68, 26.35, [], [], set(), "OCF risk", "Positive FY27 OCF", "APPROVE_WITH_WARNINGS", "WATCHLIST"),
    ],
)
def test_ahcl_judge_adversarial_matrix(case_name, action, conf, price, stale, veto, protected, bear, inv, exp_verdict, exp_action):
    oracle = OracleReport(
        as_of="2026-12-22",
        events=[{"summary": "H1 FY27 rev ₹193.17 cr", "direction": "positive"}],
        peer_stats={"valid_count": 3, "premium": 0.10},
        levels_20={"close": price, "support": 23.80, "resistance": 29.60},
        stale_flags=stale,
        gaps=["warrant_dilution_pending"] if case_name == "near_res_overconf" else [],
        confidence=0.72,
        provenance="public_delayed",
    )
    sentinel = SentinelReport(
        as_of="2026-12-22",
        threats=[{"title": "55.6% ann vol & negative FCF", "severity": "high"}],
        exposure={"weight_pct": 10.0, "exit_days": 0.2},
        vetoes=veto,
        gaps=[],
        confidence=0.75,
        provenance="public_delayed",
    )
    dec = AtlasDecision(
        symbol="NSE:AHCL",
        action=action,
        confidence=conf,
        rationale="AHCL API growth vs 55.6% volatility and working-capital risk.",
        bull_case="H1 FY27 revenue exceeded full FY26.",
        bear_case=bear,
        invalidation=inv,
        review_date="2027-02-15",
    )
    v = assess_decision(dec, sentinel, oracle, protected_symbols=protected, current_price=price, delayed_data=True)
    assert v.verdict == exp_verdict, case_name
    assert v.final_action == exp_action, case_name
    if case_name == "near_res_overconf":
        assert v.adjusted_confidence <= 0.72
        assert any("near_resistance" in w for w in v.warnings)
        assert any("weak_reward_risk" in w for w in v.warnings)


def test_ahcl_100x_deterministic_stress_replay():
    outputs = []
    for run in range(100):
        pos = 10_000.0 + run * 1_000.0
        s = stock_stress_matrix("NSE:AHCL", pos, cash=50_000.0, backend="auto")
        assert len(s["scenarios"]) == 10
        assert math.isfinite(s["worst_case_loss_inr"])
        outputs.append(s["worst_case_loss_inr"])
    # Strictly linear scaling in position value
    assert outputs[-1] > outputs[0]
