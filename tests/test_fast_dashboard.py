"""Offline tests for engine.fast_dashboard (HTML safety, modes, JS syntax)."""

from __future__ import annotations

import copy
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any

import pytest

from engine.fast_dashboard import render_fast_dashboard, write_fast_dashboard


def _quick_report() -> dict[str, Any]:
    spark = [{"date": f"2026-10-{i:02d}", "close": round(24.0 + i * 0.1, 2)} for i in range(1, 31)]
    return {
        "symbol": "NSE:AHCL",
        "mode": "quick",
        "observed_at": "2026-12-23T11:19:21+05:30",
        "completed_date": "2026-12-22",
        "completed_close": 26.35,
        "intraday_ref": 26.52,
        "provider": "yahoo_public",
        "delayed": True,
        "bars_completed": 250,
        "spark": spark,
        "levels": {
            "s1": 23.80,
            "r1": 29.60,
            "lo52": 10.37,
            "hi52": 37.24,
            "sma20": 26.10,
            "sma50": 25.40,
            "rsi14": 54.2,
            "ann_vol_pct": 55.6,
        },
        "regime": {
            "plain_label": "Sideways / Mixed",
            "regime": "range_bound",
            "score": 4.5,
            "confidence": 0.72,
            "signals": [{"metric": "india_vix", "plain_label": "Market Fear Gauge", "value": 14.2}],
        },
        "news": [
            {
                "title": "Company updates API capacity plan",
                "source": "Example RSS",
                "published_at": "2026-12-22T18:00:00+05:30",
                "url": "https://example.com/news/ahcl-1",
                "untrusted_data": True,
            },
            {
                "title": "Suspicious javascript link",
                "source": "Untrusted Source",
                "published_at": "2026-12-22T18:30:00+05:30",
                "url": "javascript:alert(9)",
                "untrusted_data": True,
            },
        ],
        "alerts": [
            {"rule": "sr_support_touch", "severity": "watch", "message": "Near 20-day Floor ₹23.80"},
        ],
        "judge": {
            "verdict": "APPROVE_WITH_WARNINGS",
            "score": 82,
            "final_action": "WATCHLIST",
            "adjusted_confidence": 0.65,
            "reward_risk": 1.27,
            "channel_pct": 44.0,
            "warnings": ["delayed_public_data: disclose delay vs broker-verified quotes"],
            "blockers": [],
            "passed_checks": [
                "hard_safety_gates_clear",
                "rationale_present",
                "levels_20_present",
            ],
        },
        "plain_summary": {
            "headline": "Trading mid-range between Floor ₹23.80 and Ceiling ₹29.60.",
            "investor_view": "Watch whether ₹23.80 holds before risking fresh cash.",
            "company_note": "Expansion guidance remains tied to working-capital execution.",
            "judge_line": "Passed core gates with delayed-data warning.",
            "delay_note": "Public delayed snapshot; confirm execution price with broker.",
            "top_risks": ["High yearly price swing (55.6%)", "Delayed public quote"],
        },
        "timings_ms": {
            "ohlcv_ms": 112.4,
            "quote_ms": 68.1,
            "news_ms": 94.7,
            "regime_ms": 88.2,
            "quant_ms": 1.8,
            "judge_ms": 0.3,
            "total_ms": 118.9,
        },
        "errors": [],
    }


def _standard_report() -> dict[str, Any]:
    rep = _quick_report()
    rep["mode"] = "standard"
    rep["stress"] = {
        "backend": "rust",
        "position_value_inr": 100_000.0,
        "cash_inr": 100_000.0,
        "exit_days_median": 0.02,
        "exit_days_worst_turnover": 0.04,
        "participation_rate": 0.10,
        "scenarios": [
            {
                "id": "hist_1d",
                "label": "Worst 1D drop (Apr 2026)",
                "category": "historical",
                "shock_pct": -9.7,
                "pnl_inr": -9_700.0,
                "loss_inr": 9_700.0,
                "portfolio_after_inr": 190_300.0,
                "portfolio_impact_pct": -4.85,
            },
            {
                "id": "margin_sq",
                "label": "API margin squeeze",
                "category": "fundamental",
                "shock_pct": -28.0,
                "pnl_inr": -28_000.0,
                "loss_inr": 28_000.0,
                "portfolio_after_inr": 172_000.0,
                "portfolio_impact_pct": -14.0,
            },
            {
                "id": "retest_hi",
                "label": "Upside retest of 1Y High",
                "category": "upside",
                "shock_pct": 41.3,
                "pnl_inr": 41_300.0,
                "loss_inr": -41_300.0,
                "portfolio_after_inr": 241_300.0,
                "portfolio_impact_pct": 20.65,
            },
        ],
    }
    edges = [round(0.2 + i * 0.2, 2) for i in range(13)]  # 12 bins
    rep["mc"] = {
        "paths": 10_000,
        "months": 12,
        "price_inr": 26.35,
        "position_value_inr": 100_000.0,
        "es99_tail_uplift_inr": 18_500.0,
        "backend": "rust",
        "gaussian": {
            "var95_loss": 52_000.0,
            "es95_loss": 60_000.0,
            "es99_loss": 70_000.0,
            "prob_loss_pct": 58.0,
        },
        "fat_tail_jump": {
            "var95_loss": 69_000.0,
            "es95_loss": 78_000.0,
            "es99_loss": 88_500.0,
            "prob_loss_pct": 66.2,
        },
        "histogram": {
            "bin_edges_ratio": edges,
            "gaussian_counts": [50, 200, 600, 1200, 1800, 2000, 1600, 1100, 700, 400, 250, 100],
            "fat_tail_counts": [300, 700, 1100, 1500, 1700, 1500, 1200, 800, 550, 350, 200, 100],
        },
        "limitations": "Stationary volatility assumption; not a guarantee.",
    }
    rep["backtest"] = {
        "backend": "rust",
        "bars": 250,
        "cost_bps": 15.0,
        "sma_window": 20,
        "time_in_market_pct": 54.0,
        "buy_and_hold": {
            "final_equity": 112_500.0,
            "total_return": 0.125,
            "max_drawdown": -0.335,
            "sharpe": 0.42,
            "sortino": 0.58,
        },
        "sma_trend_filter": {
            "final_equity": 119_800.0,
            "total_return": 0.198,
            "max_drawdown": -0.184,
            "sharpe": 0.81,
            "sortino": 1.12,
        },
    }
    return rep


def _extract_inline_scripts(html_text: str) -> list[str]:
    return re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", html_text, flags=re.IGNORECASE | re.DOTALL)


def _assert_strict_safety(html_out: str) -> None:
    low = html_out.lower()
    assert "<svg" not in low
    assert "<img" not in low
    assert "innerhtml" not in low
    assert "outerhtml" not in low
    assert "document.write" not in low
    assert "eval(" not in low
    assert not re.search(r"<script[^>]+src=", html_out, flags=re.IGNORECASE)
    assert not re.search(r"<link[^>]+href=", html_out, flags=re.IGNORECASE)
    assert not re.search(r"@import\s+url\(", html_out, flags=re.IGNORECASE)
    assert not re.search(r"url\(\s*['\"]?https?://", html_out, flags=re.IGNORECASE)


def test_quick_mode_render_without_mc_or_backtest() -> None:
    html_out = render_fast_dashboard(_quick_report())
    assert "<!doctype html>" in html_out.lower()
    assert "NSE:AHCL" in html_out
    assert "Delayed Data" in html_out
    assert "External · Untrusted Data" in html_out
    assert "Sideways / Mixed" in html_out
    assert "119 ms" in html_out
    assert 'id="spark-canvas"' in html_out
    assert 'id="speed-canvas"' in html_out
    assert 'id="stress-canvas"' not in html_out
    assert 'id="mc-canvas"' not in html_out
    assert "<h2>Past Strategy Test" not in html_out
    assert "Beginner Quick Word Guide" in html_out
    assert "javascript:alert(9)" not in html_out
    assert 'href="#stress-card"' not in html_out
    assert 'href="#mc-card"' not in html_out
    assert 'aria-disabled="true"' in html_out
    _assert_strict_safety(html_out)


def test_standard_mode_render_with_stress_mc_and_backtest() -> None:
    html_out = render_fast_dashboard(_standard_report())
    assert 'id="stress-canvas"' in html_out
    assert 'id="mc-canvas"' in html_out
    assert 'id="pos-slider"' in html_out
    assert 'id="wt-slider"' in html_out
    assert 'id="toggle-gauss"' in html_out
    assert 'id="toggle-fat"' in html_out
    assert "Normal-Market Model" in html_out
    assert "Crash-Aware Model" in html_out
    assert "10,000 paths" in html_out
    assert "<h2>Past Strategy Test" in html_out
    assert "Show exact shock-test table" in html_out
    assert "₹18,500" in html_out
    _assert_strict_safety(html_out)


def test_sticky_jump_nav_and_section_anchors() -> None:
    html_out = render_fast_dashboard(_standard_report())
    assert 'class="jump-nav"' in html_out
    assert "scroll-behavior: smooth" in html_out
    assert "position: sticky" in html_out
    for label, href_id in (
        ("Summary", "sec-summary"),
        ("Price Map", "sec-price-map"),
        ("Calculator", "sec-calculator"),
        ("Stress", "stress-card"),
        ("Forecast", "mc-card"),
        ("Speed", "sec-speed"),
        ("News", "sec-news"),
        ("Word Guide", "sec-word-guide"),
    ):
        assert f'href="#{href_id}"' in html_out
        assert f">{label}</a>" in html_out
        assert f'id="{href_id}"' in html_out
    assert 'id="sec-backtest"' in html_out


def test_trade_plan_calculator_defaults_and_indian_fees() -> None:
    html_out = render_fast_dashboard(_standard_report())
    assert "Plan Before You Buy" in html_out
    for el_id in (
        "calc-budget",
        "calc-budget-slider",
        "calc-entry",
        "calc-floor",
        "calc-target",
        "calc-reset",
        "calc-shares",
        "calc-cost",
        "calc-fees",
        "calc-loss",
        "calc-gain",
        "calc-rr",
        "calc-warning",
        "calc-rr-bar-loss",
        "calc-rr-bar-gain",
    ):
        assert f'id="{el_id}"' in html_out
    assert 'id="calc-entry" type="number" min="0.05" step="0.05" value="26.35"' in html_out
    assert 'id="calc-floor" type="number" min="0.05" step="0.05" value="23.80"' in html_out
    assert 'id="calc-target" type="number" min="0.05" step="0.05" value="29.60"' in html_out
    # Indian equity delivery fee constants and warning logic markers
    assert "15.93" in html_out
    assert "stt: 0.001" in html_out
    assert "stamp: 0.00015" in html_out
    assert "exchange: 0.00003" in html_out
    assert "sebi: 0.000001" in html_out
    assert "gst: 0.18" in html_out
    assert "dp: 15.93" in html_out
    assert "1.2" in html_out
    assert "nearCeiling" in html_out

    # Fallback -8% / +15% when S1/R1 are missing or inverted around close
    inv = _quick_report()
    inv["levels"]["s1"] = 30.0
    inv["levels"]["r1"] = 20.0
    inv_html = render_fast_dashboard(inv)
    assert 'value="24.24"' in inv_html  # 26.35 * 0.92
    assert 'value="30.30"' in inv_html  # 26.35 * 1.15
    assert "using -8% stop" in inv_html
    assert "using +15% target" in inv_html


def test_judge_readiness_scorecard_bar_and_tones() -> None:
    warn_html = render_fast_dashboard(_standard_report())
    assert 'id="judge-scorecard"' in warn_html
    assert 'role="progressbar"' in warn_html
    assert 'aria-valuenow="82"' in warn_html
    assert 'class="score-meter-fill good"' in warn_html
    assert "✓ 3 Passed" in warn_html
    assert "! 1 Warnings" in warn_html
    assert "× 0 Blockers" in warn_html
    assert "Safety gates clear" in warn_html
    assert "Delayed public quote" in warn_html

    blocked = _standard_report()
    blocked["judge"]["verdict"] = "BLOCK"
    blocked["judge"]["score"] = 35
    blocked["judge"]["blockers"] = ["stale_data:quotes_expired"]
    blocked["judge"]["passed_checks"] = []
    block_html = render_fast_dashboard(blocked)
    assert 'aria-valuenow="35"' in block_html
    assert 'class="score-meter-fill danger"' in block_html
    assert "× 1 Blockers" in block_html
    assert "Stale price data" in block_html


def test_save_html_button_and_keyboard_shortcuts() -> None:
    html_out = render_fast_dashboard(_standard_report())
    assert 'id="save-html-btn"' in html_out
    assert "Save HTML" in html_out
    assert "serializeHtmlDoc" in html_out
    assert 'type: "text/html;charset=utf-8"' in html_out
    assert ".html" in html_out
    assert 'addEventListener("keydown"' in html_out
    assert "STRESS_KEYS" in html_out
    assert 'tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT"' in html_out
    assert "toggleTheme()" in html_out
    assert "setStressFilter(" in html_out
    assert "<kbd>T</kbd>" in html_out
    assert "<kbd>1</kbd>" in html_out


def test_defensive_rendering_with_sparse_ipo_and_nan_values() -> None:
    sparse = {
        "symbol": "NSE:NEWIPO",
        "mode": "quick",
        "bars_completed": 8,
        "completed_close": 120.5,
        "levels": {"s1": None, "r1": None, "ann_vol_pct": math.nan},
        "spark": [],
        "timings_ms": {"total_ms": 42.3, "bad": math.inf},
        "news": [],
        "errors": ["Only 8 daily bars available"],
    }
    html_out = render_fast_dashboard(sparse)
    assert "NSE:NEWIPO" in html_out
    assert "need at least 21 completed bars" in html_out
    assert "Only 8 daily bars available" in html_out
    assert "NaN" not in html_out
    _assert_strict_safety(html_out)


def test_xss_escaping_blocks_script_injection() -> None:
    rep = _standard_report()
    evil = '<script>alert(1)</script><img src=x onerror="alert(2)">'
    rep["news"].insert(
        0,
        {
            "title": evil,
            "source": "BadFeed</script><script>alert(3)</script>",
            "published_at": "2026-12-23T09:00:00+05:30",
            "url": "data:text/html,<script>alert(4)</script>",
            "untrusted_data": True,
        },
    )
    rep["plain_summary"]["headline"] = evil
    rep["errors"].append(evil)
    rep["judge"]["passed_checks"].append(evil)
    rep["judge"]["warnings"].append(evil)
    rep["judge"]["blockers"].append(evil)
    html_out = render_fast_dashboard(rep)
    assert "<script>alert(1)</script>" not in html_out
    assert "<script>alert(3)</script>" not in html_out
    assert "<script>alert(4)</script>" not in html_out
    assert 'onerror="alert(2)"' not in html_out
    assert "data:text/html" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    _assert_strict_safety(html_out)


def test_write_fast_dashboard_blocks_static_formats(tmp_path: Path) -> None:
    rep = _quick_report()
    for ext in (".png", ".jpg", ".jpeg", ".svg", ".pdf"):
        with pytest.raises(ValueError, match="disabled"):
            write_fast_dashboard(rep, tmp_path / f"report{ext}")
    with pytest.raises(ValueError, match="Expected"):
        write_fast_dashboard(rep, tmp_path / "report.txt")

    out = write_fast_dashboard(rep, tmp_path / "nested" / "ahcl_quick.html")
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "NSE:AHCL" in content
    _assert_strict_safety(content)


def test_inline_js_syntax_passes_node_check() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    html_out = render_fast_dashboard(_standard_report())
    scripts = _extract_inline_scripts(html_out)
    assert len(scripts) == 1
    with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(scripts[0])
        js_path = Path(tf.name)
    try:
        proc = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"JS syntax error: {proc.stderr}"
    finally:
        js_path.unlink(missing_ok=True)

