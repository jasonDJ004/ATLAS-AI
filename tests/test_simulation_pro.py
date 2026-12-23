"""Tests for institutional simulation functions added to engine.equity_stress.

All inputs are synthetic/public and deterministic — zero network calls, zero private state.
"""

from __future__ import annotations

import json
import math

import pytest

from engine.equity_stress import (
    horizon_risk_cone,
    recovery_table,
    replay_regime_shocks,
    sip_vs_lumpsum_sim,
)
from engine.native_stats import library_path


def _native_built() -> bool:
    try:
        return library_path().exists()
    except Exception:
        return False


def test_replay_regime_shocks_baseline_and_cash_flat() -> None:
    pos, cash = 200_000.0, 100_000.0
    total = pos + cash
    res = replay_regime_shocks(
        "NSE:NIFTYBEES",
        pos,
        beta=1.0,
        ann_vol=0.16,
        cash=cash,
        backend="python",
    )
    assert res["backend"] == "python"
    assert res["scale_factor"] == pytest.approx(1.0, abs=1e-9)
    assert len(res["regimes"]) == 4

    by_id = {r["id"]: r for r in res["regimes"]}
    assert by_id["covid_sharp_crash"]["shock_pct"] == pytest.approx(-38.0, abs=1e-6)
    assert by_id["rate_hike_grind_2022"]["shock_pct"] == pytest.approx(-16.0, abs=1e-6)
    assert by_id["smallcap_liquidity_freeze"]["shock_pct"] == pytest.approx(-37.5, abs=1e-6)
    assert by_id["bull_momentum_rally"]["shock_pct"] == pytest.approx(30.0, abs=1e-6)

    # Cash held flat: portfolio loses exactly 38% of equity slice only.
    covid = by_id["covid_sharp_crash"]
    assert covid["loss_inr"] == pytest.approx(pos * 0.38, abs=0.01)
    assert covid["pnl_inr"] == pytest.approx(-pos * 0.38, abs=0.01)
    assert covid["portfolio_after_inr"] == pytest.approx(total - pos * 0.38, abs=0.01)
    assert covid["portfolio_impact_pct"] == pytest.approx((-pos * 0.38 / total) * 100.0, abs=0.01)

    # Bull rally produces positive pnl and negative loss.
    bull = by_id["bull_momentum_rally"]
    assert bull["pnl_inr"] == pytest.approx(pos * 0.30, abs=0.01)
    assert bull["loss_inr"] == pytest.approx(-pos * 0.30, abs=0.01)

    # Zero equity position: cash-only portfolio is completely flat across all regimes.
    cash_only = replay_regime_shocks("NSE:CASH", 0.0, cash=cash, backend="python")
    for row in cash_only["regimes"]:
        assert row["loss_inr"] == 0.0
        assert row["portfolio_after_inr"] == pytest.approx(cash, abs=1e-6)

    for row in res["regimes"]:
        assert row["plain_label"] and row["tech_label"] and row["why"]
    json.dumps(res, allow_nan=False)


def test_replay_regime_shocks_beta_vol_sensitivity_and_clip_guard() -> None:
    low_beta = replay_regime_shocks("NSE:LOW", 100_000.0, beta=0.5, ann_vol=0.16, backend="python")
    high_beta = replay_regime_shocks("NSE:HIGH", 100_000.0, beta=1.5, ann_vol=0.16, backend="python")
    assert high_beta["worst_case_loss_inr"] > low_beta["worst_case_loss_inr"]

    low_vol = replay_regime_shocks("NSE:LV", 100_000.0, beta=1.0, ann_vol=0.16, backend="python")
    high_vol = replay_regime_shocks("NSE:HV", 100_000.0, beta=1.0, ann_vol=0.40, backend="python")
    assert high_vol["worst_case_loss_inr"] > low_vol["worst_case_loss_inr"]

    # Extreme beta + vol must clip downside shock at -95% (never impossible < -95% losses).
    extreme = replay_regime_shocks("NSE:EXT", 100_000.0, beta=4.0, ann_vol=1.20, backend="python")
    for row in extreme["regimes"]:
        assert row["shock_pct"] >= -95.0
        assert row["loss_inr"] <= 95_000.0
        assert row["portfolio_after_inr"] >= 5_000.0
    by_id = {r["id"]: r for r in extreme["regimes"]}
    assert by_id["covid_sharp_crash"]["shock_pct"] == -95.0
    assert by_id["covid_sharp_crash"]["clipped"] is True

    with pytest.raises(ValueError):
        replay_regime_shocks("NSE:BAD", -1.0, cash=0.0)
    with pytest.raises(ValueError):
        replay_regime_shocks("NSE:BAD", 1000.0, ann_vol=-0.1)


@pytest.mark.skipif(not _native_built(), reason="Native Rust library not built")
def test_replay_regime_shocks_rust_python_parity() -> None:
    kwargs = dict(beta=0.356, ann_vol=0.5559, cash=75_000.0)
    py = replay_regime_shocks("NSE:AHCL", 125_000.0, backend="python", **kwargs)
    rs = replay_regime_shocks("NSE:AHCL", 125_000.0, backend="rust", **kwargs)
    assert py["backend"] == "python"
    assert rs["backend"] == "rust"
    assert py["worst_case_id"] == rs["worst_case_id"]
    assert py["worst_case_loss_inr"] == pytest.approx(rs["worst_case_loss_inr"], abs=1e-6)
    for p_row, r_row in zip(py["regimes"], rs["regimes"], strict=True):
        assert p_row["id"] == r_row["id"]
        for key in ("shock_pct", "pnl_inr", "loss_inr", "portfolio_after_inr", "portfolio_impact_pct"):
            assert p_row[key] == pytest.approx(r_row[key], abs=1e-6)

    # Cash-only check through Rust kernel as well.
    py0 = replay_regime_shocks("NSE:CASH", 0.0, cash=50_000.0, backend="python")
    rs0 = replay_regime_shocks("NSE:CASH", 0.0, cash=50_000.0, backend="rust")
    assert rs0["backend"] == "rust"
    for p_row, r_row in zip(py0["regimes"], rs0["regimes"], strict=True):
        assert p_row["loss_inr"] == pytest.approx(r_row["loss_inr"], abs=1e-6)


def test_sip_vs_lumpsum_determinism_and_single_slice_fairness() -> None:
    a = sip_vs_lumpsum_sim(
        100.0, 0.30, 120_000.0, drift_ann=0.08, months=12, sip_installments=6, paths=5_000, seed=42, backend="python"
    )
    b = sip_vs_lumpsum_sim(
        100.0, 0.30, 120_000.0, drift_ann=0.08, months=12, sip_installments=6, paths=5_000, seed=42, backend="python"
    )
    assert a == b
    assert a["backend"] == "python"
    assert a["plain_takeaway"] and a["lump_sum"]["plain_note"] and a["sip"]["plain_note"]
    assert 0.0 <= a["sip_win_rate_pct"] <= 100.0
    for side in ("lump_sum", "sip"):
        blk = a[side]
        assert blk["p5"] <= blk["median"] <= blk["p95"]
        assert blk["avg_max_dd_pct"] <= 0.0
        assert 0.0 <= blk["prob_loss_pct"] <= 100.0
    json.dumps(a, allow_nan=False)

    # Identical-path fairness: sip_installments=1 must match lump_sum exactly on every metric.
    eq = sip_vs_lumpsum_sim(
        100.0, 0.35, 120_000.0, drift_ann=0.05, months=12, sip_installments=1, paths=2_000, seed=11, backend="python"
    )
    for key in ("median", "p5", "p95", "es95_loss", "avg_max_dd_pct", "prob_loss_pct"):
        assert eq["lump_sum"][key] == pytest.approx(eq["sip"][key], abs=1e-6)
    assert eq["sip_win_rate_pct"] == 0.0
    assert eq["tie_rate_pct"] == 100.0


def test_sip_vs_lumpsum_zero_vol_exact_analytical() -> None:
    budget = 120_000.0
    drift = 0.12
    months = 12
    installments = 6
    res = sip_vs_lumpsum_sim(
        50.0,
        0.0,
        budget,
        drift_ann=drift,
        months=months,
        sip_installments=installments,
        paths=200,
        seed=42,
        backend="python",
    )
    expected_ls = budget * math.exp(drift * (months / 12.0))
    expected_sip = (budget / installments) * sum(
        math.exp(drift * ((months - k) / 12.0)) for k in range(installments)
    )
    assert res["lump_sum"]["median"] == pytest.approx(expected_ls, abs=0.02)
    assert res["lump_sum"]["p5"] == pytest.approx(expected_ls, abs=0.02)
    assert res["lump_sum"]["p95"] == pytest.approx(expected_ls, abs=0.02)
    assert res["sip"]["median"] == pytest.approx(expected_sip, abs=0.02)
    assert res["sip"]["p5"] == pytest.approx(expected_sip, abs=0.02)
    assert res["sip"]["p95"] == pytest.approx(expected_sip, abs=0.02)
    assert res["lump_sum"]["median"] > res["sip"]["median"]
    assert res["lump_sum"]["prob_loss_pct"] == 0.0
    assert res["sip"]["prob_loss_pct"] == 0.0
    assert res["lump_sum"]["avg_max_dd_pct"] == 0.0
    assert res["sip"]["avg_max_dd_pct"] == 0.0

    # Zero-vol negative drift: uninvested flat cash makes SIP beat Lump Sum 100% of paths.
    neg = sip_vs_lumpsum_sim(
        50.0, 0.0, budget, drift_ann=-0.12, months=12, sip_installments=6, paths=200, seed=42, backend="python"
    )
    assert neg["sip"]["median"] > neg["lump_sum"]["median"]
    assert neg["sip_win_rate_pct"] == 100.0
    assert neg["lump_sum"]["prob_loss_pct"] == 100.0

    # Zero-vol zero drift: exact tie at initial budget.
    flat = sip_vs_lumpsum_sim(
        50.0, 0.0, budget, drift_ann=0.0, months=12, sip_installments=6, paths=200, seed=42, backend="python"
    )
    assert flat["lump_sum"]["median"] == pytest.approx(budget, abs=1e-6)
    assert flat["sip"]["median"] == pytest.approx(budget, abs=1e-6)
    assert flat["lump_sum"]["prob_loss_pct"] == 0.0
    assert flat["sip"]["prob_loss_pct"] == 0.0


def test_sip_lower_drawdown_in_high_vol_nonpositive_drift() -> None:
    for drift in (0.0, -0.10):
        res = sip_vs_lumpsum_sim(
            26.35,
            0.55,
            100_000.0,
            drift_ann=drift,
            months=12,
            sip_installments=6,
            paths=10_000,
            seed=42,
            backend="python",
        )
        # Smaller drawdown magnitude (closer to 0% since avg_max_dd_pct is negative).
        assert abs(res["sip"]["avg_max_dd_pct"]) < abs(res["lump_sum"]["avg_max_dd_pct"])
        assert res["sip"]["es95_loss"] < res["lump_sum"]["es95_loss"]


@pytest.mark.skipif(not _native_built(), reason="Native Rust library not built")
def test_sip_vs_lumpsum_rust_python_parity() -> None:
    kwargs = dict(drift_ann=0.08, months=12, sip_installments=6, paths=10_000, seed=99)
    py = sip_vs_lumpsum_sim(100.0, 0.40, 100_000.0, backend="python", **kwargs)
    rs = sip_vs_lumpsum_sim(100.0, 0.40, 100_000.0, backend="rust", **kwargs)
    assert py["backend"] == "python"
    assert rs["backend"] == "rust"
    assert py["sip_win_rate_pct"] == pytest.approx(rs["sip_win_rate_pct"], abs=1e-6)
    for side in ("lump_sum", "sip"):
        for key in ("median", "p5", "p95", "es95_loss", "avg_max_dd_pct", "prob_loss_pct"):
            assert py[side][key] == pytest.approx(rs[side][key], abs=1e-6)


def test_horizon_risk_cone_monotonic_expansion() -> None:
    res = horizon_risk_cone(
        26.35,
        0.5559,
        position_value=100_000.0,
        drift_ann=0.0,
        horizons_months=(1, 3, 6, 12),
        paths=10_000,
        seed=42,
        backend="auto",
    )
    hs = res["horizons"]
    assert [h["months"] for h in hs] == [1, 3, 6, 12]
    for i in range(1, len(hs)):
        assert hs[i]["es95_loss"] > hs[i - 1]["es95_loss"]
        assert (hs[i]["p95"] - hs[i]["p5"]) > (hs[i - 1]["p95"] - hs[i - 1]["p5"])
    for h in hs:
        assert h["p5"] <= h["p25"] <= h["median"] <= h["p75"] <= h["p95"]
        assert h["implied_p5_price"] < h["implied_p95_price"]
        assert h["plain_label"]
    json.dumps(res, allow_nan=False)

    if _native_built():
        py = horizon_risk_cone(26.35, 0.35, paths=2_000, seed=7, backend="python")
        rs = horizon_risk_cone(26.35, 0.35, paths=2_000, seed=7, backend="rust")
        assert py["backend"] == "python"
        assert rs["backend"] == "rust"
        for hp, hr in zip(py["horizons"], rs["horizons"], strict=True):
            assert hp["es95_loss"] == pytest.approx(hr["es95_loss"], abs=1e-6)

    with pytest.raises(ValueError):
        horizon_risk_cone(100.0, 0.25, horizons_months=())
    with pytest.raises(ValueError):
        horizon_risk_cone(100.0, 0.25, horizons_months=(2,))


def test_recovery_table_exact_identities_and_json() -> None:
    res = recovery_table((-10.0, -20.0, -33.5, -50.0, -70.0), position_value=100_000.0)
    by_dd = {r["drawdown_pct"]: r for r in res["rows"]}
    assert by_dd[-10.0]["needed_gain_pct"] == pytest.approx(11.11, abs=1e-2)
    assert by_dd[-20.0]["needed_gain_pct"] == pytest.approx(25.0, abs=1e-6)
    assert by_dd[-33.5]["needed_gain_pct"] == pytest.approx(50.38, abs=1e-2)
    assert by_dd[-50.0]["needed_gain_pct"] == pytest.approx(100.0, abs=1e-6)
    assert by_dd[-70.0]["needed_gain_pct"] == pytest.approx(233.33, abs=1e-2)

    assert by_dd[-50.0]["remaining_value_inr"] == pytest.approx(50_000.0, abs=1e-6)
    assert by_dd[-50.0]["gain_needed_inr"] == pytest.approx(50_000.0, abs=1e-6)
    assert "−50%" in by_dd[-50.0]["plain_lesson"]
    assert "+100%" in by_dd[-50.0]["plain_lesson"]
    json.dumps(res, allow_nan=False)

    # 0% edge case
    zero = recovery_table((0.0,), position_value=50_000.0)
    assert zero["rows"][0]["needed_gain_pct"] == 0.0
    assert zero["rows"][0]["remaining_value_inr"] == 50_000.0

    with pytest.raises(ValueError):
        recovery_table((-100.0,))
    with pytest.raises(ValueError):
        recovery_table((10.0,))
    with pytest.raises(ValueError):
        recovery_table((-20.0,), position_value=0.0)
