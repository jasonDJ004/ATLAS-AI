"""Tests for engine.beginner_guide plain-English learn-while-reading layer."""

from __future__ import annotations

import ast
from datetime import date, timedelta
import json
import math
from pathlib import Path
import sys
from typing import Any

import pytest

from engine.beginner_guide import (
    GLOSSARY,
    VALID_CATEGORIES,
    beginner_readiness_check,
    explain_metric,
    translate_label,
    walkthrough_steps,
)
from engine.fast_cache import FastTTLCache
from engine.fast_pipeline import analyze_fast

REQUIRED_GLOSSARY_KEYS = (
    "support",
    "resistance",
    "vwap",
    "fibonacci",
    "reward_risk",
    "rsi14",
    "macd",
    "bollinger_bands",
    "sma",
    "ema",
    "volatility",
    "max_drawdown",
    "var95",
    "es95",
    "es99",
    "gaussian_gbm",
    "student_t_jump",
    "sharpe",
    "sortino",
    "beta",
    "hhi",
    "adv_exit_days",
    "pe_ratio",
    "ps_ratio",
    "ev_ebitda",
    "dcf",
    "reverse_dcf",
    "piotroski_f",
    "altman_z",
    "beneish_m",
    "ocf",
    "fcf",
    "ebitda_margin",
    "dilution",
    "warrants",
    "bonus_split",
    "stcg",
    "ltcg",
    "sip",
    "regime",
    "backtest",
)

REQUIRED_ENTRY_FIELDS = (
    "term",
    "plain_label",
    "one_line_meaning",
    "example_inr",
    "why_it_matters",
    "category",
)


def _make_bars(n: int, start_price: float = 100.0) -> list[dict[str, Any]]:
    end = date.today() - timedelta(days=1)
    bars: list[dict[str, Any]] = []
    px = start_price
    cur = end - timedelta(days=n * 2)
    while len(bars) < n:
        if cur.weekday() < 5:
            px = round(px * (1.0 + (0.004 if len(bars) % 3 else -0.002)), 2)
            bars.append(
                {
                    "time": cur.isoformat(),
                    "open": round(px * 0.99, 2),
                    "high": round(px * 1.02, 2),
                    "low": round(px * 0.98, 2),
                    "close": px,
                    "volume": 250_000.0,
                }
            )
        cur += timedelta(days=1)
    return bars


def test_glossary_size_required_keys_and_pure_stdlib() -> None:
    assert len(GLOSSARY) >= 36
    for req_key in REQUIRED_GLOSSARY_KEYS:
        assert req_key in GLOSSARY, f"Missing required glossary key: {req_key}"

    for key, entry in GLOSSARY.items():
        assert set(entry.keys()) == set(REQUIRED_ENTRY_FIELDS), f"Unexpected fields on {key}"
        for field_name in REQUIRED_ENTRY_FIELDS:
            val = entry[field_name]
            assert isinstance(val, str) and val.strip(), f"Empty {field_name} on {key}"
        assert entry["category"] in VALID_CATEGORIES, f"Bad category on {key}: {entry['category']}"
        combined = " ".join(entry.values()).lower()
        assert "guaranteed profit" not in combined
        assert "guaranteed return" not in combined

    # Arithmetic sanity on Indian-equity examples
    assert "₹10.00" in GLOSSARY["dilution"]["example_inr"]
    assert "₹9.09" in GLOSSARY["dilution"]["example_inr"]
    assert "20%" in GLOSSARY["stcg"]["one_line_meaning"]
    assert "12.5%" in GLOSSARY["ltcg"]["one_line_meaning"]
    assert "₹1,25,000" in GLOSSARY["ltcg"]["one_line_meaning"]

    # Pure stdlib import check via AST
    src_path = Path(__file__).resolve().parents[1] / "engine" / "beginner_guide.py"
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    stdlib = sys.stdlib_module_names
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root in stdlib, f"Non-stdlib import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module is not None
            root = node.module.split(".")[0]
            assert root in stdlib, f"Non-stdlib import: {node.module}"


@pytest.mark.parametrize(
    ("query", "expected_key"),
    [
        ("S1", "support"),
        ("s1", "support"),
        ("R1", "resistance"),
        ("Price Ceiling", "resistance"),
        ("MaxDD", "max_drawdown"),
        ("max drawdown", "max_drawdown"),
        ("P/E", "pe_ratio"),
        ("p/e ratio", "pe_ratio"),
        ("ES 95%", "es95"),
        ("es_95", "es95"),
        ("ES 99%", "es99"),
        ("VaR 95%", "var95"),
        ("VWAP", "vwap"),
        ("vwap", "vwap"),
        ("EBITDA margin", "ebitda_margin"),
        ("EBITDA", "ebitda_margin"),
        ("RSI(14)", "rsi14"),
        ("r:r", "reward_risk"),
        ("Gaussian GBM", "gaussian_gbm"),
        ("Student-t + Jump-Diffusion", "student_t_jump"),
        ("F-Score", "piotroski_f"),
        ("Z-Score", "altman_z"),
        ("M-Score", "beneish_m"),
        ("OCF", "ocf"),
        ("FCF", "fcf"),
        ("ADV", "adv_exit_days"),
        ("PIT backtest", "backtest"),
        ("Bonus/Split", "bonus_split"),
        ("stcg", "stcg"),
        ("LTCG", "ltcg"),
        ("SIP", "sip"),
        ("Market Mood", "regime"),
    ],
)
def test_translate_label_aliases_case_insensitive(query: str, expected_key: str) -> None:
    res = translate_label(query)
    assert res == GLOSSARY[expected_key]
    # Returned dict must be a copy so mutation never corrupts GLOSSARY
    res["plain_label"] = "MUTATED"
    assert GLOSSARY[expected_key]["plain_label"] != "MUTATED"


def test_translate_label_safe_fallback() -> None:
    unknown = translate_label("  CustomRatioX-99  ")
    assert unknown["term"] == "CustomRatioX-99"
    assert unknown["plain_label"] == "CustomRatioX-99"
    assert unknown["category"] == "general"
    assert set(unknown.keys()) == set(REQUIRED_ENTRY_FIELDS)

    blank = translate_label("   ")
    assert blank["term"] == "Unknown Term"
    assert set(blank.keys()) == set(REQUIRED_ENTRY_FIELDS)

    none_res = translate_label(None)  # type: ignore[arg-type]
    assert none_res["term"] == "Unknown Term"
    json.dumps([unknown, blank, none_res], allow_nan=False)


@pytest.mark.parametrize(
    ("metric", "value", "expected_status"),
    [
        # rsi14
        ("rsi14", 24.5, "caution"),
        ("rsi14", 30.0, "neutral"),
        ("rsi14", 55.0, "neutral"),
        ("rsi14", 70.0, "neutral"),
        ("rsi14", 76.2, "caution"),
        ("rsi14", 120.0, "caution"),
        # ann_vol_pct
        ("ann_vol_pct", -1.0, "caution"),
        ("ann_vol_pct", 14.5, "good"),
        ("ann_vol_pct", 25.0, "neutral"),
        ("ann_vol_pct", 45.0, "caution"),
        # max_drawdown_pct (negative & positive magnitude accepted)
        ("max_drawdown_pct", -10.0, "good"),
        ("max_drawdown_pct", -22.5, "neutral"),
        ("max_drawdown_pct", -33.5, "caution"),
        ("max_drawdown_pct", 50.0, "caution"),
        ("max_drawdown_pct", -100.0, "caution"),
        # reward_risk
        ("reward_risk", 0.8, "caution"),
        ("reward_risk", 1.2, "neutral"),
        ("reward_risk", 2.0, "good"),
        ("reward_risk", 3.1, "good"),
        # channel_pct
        ("channel_pct", -5.0, "caution"),
        ("channel_pct", 10.0, "neutral"),
        ("channel_pct", 50.0, "good"),
        ("channel_pct", 85.0, "caution"),
        ("channel_pct", 105.0, "caution"),
        # pe_ratio
        ("pe_ratio", -12.0, "caution"),
        ("pe_ratio", 0.0, "caution"),
        ("pe_ratio", 14.0, "good"),
        ("pe_ratio", 25.0, "neutral"),
        ("pe_ratio", 48.0, "caution"),
        # ps_ratio
        ("ps_ratio", -2.0, "caution"),
        ("ps_ratio", 2.5, "good"),
        ("ps_ratio", 5.0, "neutral"),
        ("ps_ratio", 12.0, "caution"),
        # exit_days
        ("exit_days", -0.5, "caution"),
        ("exit_days", 0.4, "good"),
        ("exit_days", 5.0, "neutral"),
        ("exit_days", 14.0, "caution"),
        # piotroski_f
        ("piotroski_f", 2.0, "caution"),
        ("piotroski_f", 5.0, "neutral"),
        ("piotroski_f", 8.0, "good"),
        ("piotroski_f", 11.0, "caution"),
        # altman_z
        ("altman_z", 1.5, "caution"),
        ("altman_z", 2.4, "neutral"),
        ("altman_z", 3.5, "good"),
        # beneish_m
        ("beneish_m", -2.8, "good"),
        ("beneish_m", -2.0, "neutral"),
        ("beneish_m", -1.5, "caution"),
        # dilution_pct
        ("dilution_pct", -1.0, "good"),
        ("dilution_pct", 0.0, "good"),
        ("dilution_pct", 2.0, "neutral"),
        ("dilution_pct", 6.5, "caution"),
        # debt_equity
        ("debt_equity", -0.3, "caution"),
        ("debt_equity", 0.25, "good"),
        ("debt_equity", 1.0, "neutral"),
        ("debt_equity", 2.4, "caution"),
        # promoter_pledge_pct
        ("promoter_pledge_pct", 0.0, "good"),
        ("promoter_pledge_pct", 5.5, "neutral"),
        ("promoter_pledge_pct", 25.0, "caution"),
        ("promoter_pledge_pct", 110.0, "caution"),
        # aliases
        ("P/E", 16.0, "good"),
        ("maxdd", -40.0, "caution"),
        ("rr", 2.4, "good"),
        ("f_score", 7.0, "good"),
        ("z_score", 1.2, "caution"),
        ("m_score", -1.2, "caution"),
        ("pledge_pct", 0.0, "good"),
    ],
)
def test_explain_metric_boundaries(metric: str, value: float, expected_status: str) -> None:
    res = explain_metric(metric, value)
    assert set(res.keys()) == {"plain_label", "tech_term", "value", "status", "meaning", "action_tip"}
    assert res["status"] == expected_status
    assert res["value"] == round(value, 2)
    assert res["meaning"]
    assert res["action_tip"]
    json.dumps(res, allow_nan=False)


def test_explain_metric_missing_nan_inf_and_recovery_math() -> None:
    for bad in (None, float("nan"), float("inf"), float("-inf"), "bad", True, False):
        res = explain_metric("rsi14", bad)  # type: ignore[arg-type]
        assert res["status"] == "missing"
        assert res["value"] is None
        assert res["meaning"]
        assert res["action_tip"]
        json.dumps(res, allow_nan=False)

    dd = explain_metric("max_drawdown_pct", -50.0)
    assert "+100.0%" in dd["meaning"]

    unknown = explain_metric("custom_signal", 12.345)
    assert unknown["status"] == "neutral"
    assert unknown["value"] == 12.35


def test_walkthrough_steps_full_report_and_fast_pipeline_integration() -> None:
    sample_report: dict[str, Any] = {
        "symbol": "NSE:AHCL",
        "mode": "standard",
        "observed_at": "2026-12-23T11:19:21+05:30",
        "completed_date": "2026-12-22",
        "completed_close": 26.35,
        "intraday_ref": 26.52,
        "provider": "yahoo_public",
        "delayed": True,
        "verified": False,
        "stale": False,
        "bars_completed": 240,
        "levels": {
            "s1": 23.80,
            "r1": 29.60,
            "rsi14": 54.2,
            "max_drawdown_pct": -33.5,
            "ann_vol_pct": 55.6,
            "sufficient_bars": True,
            "bars_used": 240,
        },
        "regime": {"regime": "risk_off", "plain_label": "Cautious / Risk-Off", "score": 32, "missing_inputs": []},
        "stress": {"worst_case_id": "smallcap_crash_50", "worst_case_loss_inr": 50000.0, "exit_days_median": 0.18},
        "mc": {"fat_tail_jump": {"es95_loss": 49500.0, "es99_loss": 68400.0}},
        "filings": {"indexed_documents": 0, "matched_categories": []},
        "corporate_action_guard": {"suspect_corporate_action": True, "flagged_count": 1},
        "judge": {
            "verdict": "APPROVE_WITH_WARNINGS",
            "score": 82,
            "final_action": "WATCHLIST",
            "adjusted_confidence": 0.58,
            "reward_risk": 1.27,
            "channel_pct": 44.0,
            "blockers": [],
            "warnings": ["delayed_public_data"],
        },
        "errors": [],
    }
    steps = walkthrough_steps(sample_report)
    assert len(steps) == 5
    assert [s["step"] for s in steps] == ["1", "2", "3", "4", "5"]
    for s in steps:
        assert set(s.keys()) == {"step", "title", "headline", "detail", "watch_for", "status"}
        assert all(isinstance(v, str) and v.strip() for v in s.values())

    joined = " ".join(s["headline"] + " " + s["detail"] for s in steps)
    assert "₹26.35" in steps[0]["headline"]
    assert "₹26.52" in steps[0]["detail"]
    assert "delayed" in steps[0]["detail"].lower()
    assert "Cautious / Risk-Off" in steps[1]["headline"]
    assert "₹23.80" in steps[2]["headline"] and "₹29.60" in steps[2]["headline"]
    assert "1.27×" in steps[2]["detail"]
    assert "split/bonus" in steps[2]["detail"].lower()
    assert "−33.5%" in steps[3]["headline"]
    assert "+50.4%" in steps[3]["headline"]
    assert "₹50,000" in steps[3]["detail"]
    assert "₹68,400" in steps[3]["detail"]
    assert "no local nse/bse filings" in steps[3]["detail"].lower()
    assert "APPROVE_WITH_WARNINGS" in steps[4]["headline"]
    assert "never guaranteed" in steps[4]["detail"].lower()
    assert "₹" in joined
    json.dumps(steps, allow_nan=False)

    # Integration with real analyze_fast output (mocked offline providers)
    bars = _make_bars(40, 250.0)
    rep = analyze_fast(
        "NSE:DEMO",
        mode="quick",
        cache=FastTTLCache(),
        include_news=False,
        include_regime=False,
        include_filings=False,
        fetcher_overrides={
            "ohlcv": lambda s: {"bars": bars, "provider": "mock_public", "delayed": True, "verified": False},
            "quote": lambda s: {
                "price": bars[-1]["close"],
                "observed_at": f"{bars[-1]['time']}T15:30:00+05:30",
                "provider": "mock_public",
                "delayed": True,
                "verified": False,
            },
            "provider_status": lambda: {"providers": [], "configured_count": 0},
        },
    )
    live_steps = walkthrough_steps(rep)
    assert len(live_steps) == 5
    assert f"₹{rep['completed_close']:,.2f}" in live_steps[0]["headline"]
    assert f"₹{rep['levels']['s1']:,.2f}" in live_steps[2]["headline"]
    assert f"₹{rep['levels']['r1']:,.2f}" in live_steps[2]["headline"]


def test_walkthrough_steps_sparse_ipo_and_empty_report() -> None:
    ipo_report: dict[str, Any] = {
        "symbol": "NSE:NEWIPO",
        "completed_date": "2026-12-22",
        "completed_close": 142.80,
        "provider": "yahoo_public",
        "delayed": True,
        "verified": False,
        "stale": False,
        "bars_completed": 7,
        "levels": {
            "s1": None,
            "r1": None,
            "sufficient_bars": False,
            "bars_used": 7,
            "max_drawdown_pct": None,
            "ann_vol_pct": None,
        },
        "regime": None,
        "stress": None,
        "mc": None,
        "filings": {"indexed_documents": 0},
        "judge": {"verdict": "REVISE", "score": 60, "final_action": "WAIT FOR DATA", "adjusted_confidence": 0.35},
    }
    steps = walkthrough_steps(ipo_report)
    assert len(steps) == 5
    assert "₹142.80" in steps[0]["headline"]
    assert "delayed" in steps[0]["detail"].lower()
    assert steps[1]["status"] == "missing"
    assert steps[2]["status"] == "missing"
    assert "7 completed daily bar(s)" in steps[2]["headline"]
    assert "withheld" in steps[2]["headline"].lower()
    assert "₹" not in steps[2]["headline"]  # zero invented floor/ceiling prices
    assert steps[3]["status"] == "missing"
    assert "₹" not in steps[3]["headline"]  # zero invented rupee losses
    assert "WAIT FOR DATA" in steps[4]["headline"]

    # Completely empty / None input never crashes
    for empty in ({}, None):
        empty_steps = walkthrough_steps(empty)  # type: ignore[arg-type]
        assert len(empty_steps) == 5
        assert [s["step"] for s in empty_steps] == ["1", "2", "3", "4", "5"]


def test_beginner_readiness_check_scoring_html_and_word_boundaries() -> None:
    bare_text = (
        "ES 95% is ₹46,000, MaxDD is -33.5%, Gaussian GBM looks calm, PIT backtest wins, "
        "EBITDA is 18%, OCF is negative, ADV is thin, VWAP is ₹26, Sharpe is 0.4, DCF says ₹30."
    )
    bare_res = beginner_readiness_check(bare_text)
    assert bare_res["score"] == 0
    assert bare_res["covered_terms"] == []
    assert len(bare_res["bare_jargon"]) == 10
    assert len(bare_res["suggestions"]) == 10
    assert all("Pair '" in s for s in bare_res["suggestions"])

    paired_text = (
        "Worst-Case Avg Loss (ES 95%) is ₹46,000, Biggest Past Drop (MaxDD) is −33.5%, "
        "Normal-Market Model (Gaussian GBM) looks calm, Past Strategy Test (PIT backtest) uses fees, "
        "Operating Profit % (EBITDA) is 18%, Real Cash Earned (OCF) is negative, "
        "Days to Sell Safely (ADV) is thin, Average Traded Price (VWAP) is ₹26, "
        "Return per Risk (Sharpe) is 0.4, Future Cash Value Estimate (DCF) says ₹30."
    )
    paired_res = beginner_readiness_check(paired_text)
    assert paired_res["score"] == 100
    assert bare_res["score"] < paired_res["score"]
    assert paired_res["bare_jargon"] == []
    assert len(paired_res["covered_terms"]) == 10
    assert paired_res["suggestions"] == []

    # Acronym expansion alone is not enough to count as plain English
    expansion_only = "Operating Cash Flow (OCF), Discounted Cash Flow (DCF), Short-Term Capital Gains (STCG)."
    exp_res = beginner_readiness_check(expansion_only)
    assert exp_res["score"] == 0
    assert set(exp_res["bare_jargon"]) == {"OCF", "DCF", "STCG"}

    # HTML: ignore <script> JS names, accept title="..." tooltip explanations
    html_snippet = """
    <script>const sharpe = 1.2; const vwap = 99; const ebitda = 15;</script>
    <style>.adv { color: red; }</style>
    <span title="Worst-Case Avg Loss (Worst 5%)">ES 95%: ₹42,000</span>
    <div>MaxDD: −20%</div>
    """
    html_res = beginner_readiness_check(html_snippet)
    assert html_res["score"] == 50
    assert html_res["covered_terms"] == ["ES 95%"]
    assert html_res["bare_jargon"] == ["MaxDD"]
    assert len(html_res["suggestions"]) == 1

    # Word boundary safety and jargon-free text
    safe_text = "My advice for advanced beginners: check the type/error message carefully."
    safe_res = beginner_readiness_check(safe_text)
    assert safe_res == {"score": 100, "covered_terms": [], "bare_jargon": [], "suggestions": []}
    assert beginner_readiness_check("")["score"] == 100
    json.dumps([bare_res, paired_res, exp_res, html_res, safe_res], allow_nan=False)
