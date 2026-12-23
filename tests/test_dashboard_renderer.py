"""Offline tests for engine.dashboard_renderer."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from engine import beginner_guide, equity_stress, research_brief
from engine.dashboard_renderer import render_research_dashboard, write_research_dashboard


def _make_standard_dossier(*, xss: bool = False) -> dict[str, Any]:
    evil = '<script>alert(1)</script><img src=x onerror=alert(2)>'
    symbol = f"NSE:TEST{evil}" if xss else "NSE:TEST"
    report: dict[str, Any] = {
        "symbol": symbol,
        "mode": "standard",
        "as_of_ist": "2026-12-23 15:30 IST",
        "completed_date": "2026-12-23",
        "provider": "synthetic_test",
        "completed_close": 412.50,
        "live_ref_price": 415.20,
        "bars_count": 250,
        "regime": {"label": "Bull Calm", "score": 68},
        "quant": {
            "rsi14": 54.2,
            "ann_vol_pct": 28.0,
            "max_drawdown_pct": -18.4,
            "reward_risk": 1.0,
            "exit_days": 1.2,
        },
        "judge": {
            "verdict": "APPROVE_WITH_WARNINGS",
            "score": 72,
            "action": "WATCHLIST",
            "confidence": 0.65,
            "warnings": [evil if xss else "Earnings in 14 days"],
            "blockers": [],
        },
        "news": [
            {
                "title": evil if xss else "Order win ₹120 Cr",
                "source": "NSE",
                "url": "javascript:alert(3)" if xss else "https://www.nseindia.com/test",
                "published": "2026-12-22",
            },
            {
                "title": "Valid Filing Link",
                "source": "BSE",
                "url": "https://www.bseindia.com/filing",
                "published": "2026-12-21",
            },
        ],
        "errors": [],
    }
    brief = research_brief.build_research_brief(report)
    # Populate watch_levels with a full price ruler so ruler rendering is tested.
    brief["watch_levels"] = {
        "completed_close_inr": 412.50,
        "intraday_ref_inr": 415.20,
        "s1_floor_inr": 380.00,
        "r1_ceiling_inr": 445.00,
        "low_52w_inr": 310.00,
        "high_52w_inr": 480.00,
        "reward_risk": 1.0,
        "channel_pct": 50.0,
        "position": "inside",
        "position_plain": "Trading inside the 20-day range",
        "bars_completed": 250,
        "sufficient_bars": True,
        "invalidation_rule": "Re-check thesis if daily close drops below ₹380.00.",
        "next_review_date": "2027-01-20",
        "plain_note": "Prior 20 completed bars exclude the latest bar.",
    }
    # Force one scored factor alongside missing ones to verify both branches.
    brief["scorecard"]["price_trend"] = {
        "label": "Price Trend & Position",
        "tech_term": "20D Channel, SMA & RSI(14)",
        "score": 66.0,
        "status": "neutral",
        "plain_reason": "Mid-range inside prior 20-day Floor/Ceiling.",
        "evidence": ["RSI(14) 54.2"],
    }
    walkthrough = beginner_guide.walkthrough_steps(report)
    explained = [
        beginner_guide.explain_metric("rsi14", 54.2),
        beginner_guide.explain_metric("ann_vol_pct", 28.0),
        beginner_guide.explain_metric("exit_days", None),
    ]
    sims = {
        "regime_replay": equity_stress.replay_regime_shocks(
            "NSE:TEST", 100000.0, beta=1.0, ann_vol=0.28, cash=50000.0
        ),
        "sip_vs_lumpsum": equity_stress.sip_vs_lumpsum_sim(
            412.5, 0.28, 100000.0, drift_ann=0.0, months=12, sip_installments=6, paths=400, seed=42
        ),
        "risk_cone": equity_stress.horizon_risk_cone(
            412.5, 0.28, position_value=100000.0, drift_ann=0.0, paths=400, seed=42
        ),
        "recovery": equity_stress.recovery_table(position_value=100000.0),
    }
    return {
        "symbol": symbol,
        "mode": "standard",
        "report": report,
        "brief": brief,
        "walkthrough": walkthrough,
        "explained_metrics": explained,
        "simulations": sims,
        "provenance": brief["provenance"],
        "timings_ms": {"pipeline_ms": 120.5, "research_ms": 34.2, "total_ms": 154.7},
        "errors": [],
    }


def _assert_safe_and_pure(html_out: str) -> None:
    lower = html_out.lower()
    assert "<svg" not in lower
    assert "<img" not in lower
    assert "innerhtml" not in lower
    assert "outerhtml" not in lower
    assert "document.write" not in lower
    assert "eval(" not in lower
    # Zero external CDN or remote asset tags.
    assert not re.search(r"<script[^>]+src=", lower)
    assert not re.search(r"<link[^>]+href=", lower)
    assert "cdn." not in lower


def test_render_standard_dossier_full_sections() -> None:
    dossier = _make_standard_dossier()
    out = render_research_dashboard(dossier)
    _assert_safe_and_pure(out)

    assert "<!doctype html>" in out.lower()
    assert "NSE:TEST" in out
    assert "₹412.50" in out
    assert "₹415.20" in out
    assert "155 ms" in out
    assert "Theme: Dark" in out
    assert "Save HTML" in out
    assert "Decision Headline &amp; Readiness Check" in out
    assert "What Matters Most to You (Investor View)" in out
    assert "What the Company Is Trying to Do (Business View)" in out
    assert "5-Factor Company Health Scorecard" in out
    assert "Data needed — not guessed" in out
    assert "66/100" in out
    assert "Read This Stock in 60 Seconds" in out
    assert "Explained Key Numbers" in out
    assert "Price-Moving Catalysts" in out
    assert "Watch Levels &amp; Price Ruler" in out
    assert "Floor S1" in out and "Ceiling R1" in out
    assert "canvas-regime" in out
    assert "canvas-cone" in out
    assert "Monthly Slices (SIP) vs All-At-Once (Lump Sum)" in out
    assert "Why Big Drops Hurt (Recovery Math)" in out
    assert "−70.0%" in out
    assert "External · Untrusted Data" in out
    assert 'rel="noopener noreferrer nofollow"' in out


def test_render_quick_dossier_without_simulations() -> None:
    dossier = {
        "symbol": "NSE:QUICK",
        "mode": "quick",
        "report": {"symbol": "NSE:QUICK", "completed_close": 250.0, "news": []},
        "brief": {},
        "walkthrough": [],
        "explained_metrics": [],
        "simulations": None,
        "timings_ms": {"total_ms": 42.0},
        "errors": [],
    }
    out = render_research_dashboard(dossier)
    _assert_safe_and_pure(out)
    assert "NSE:QUICK" in out
    assert "QUICK · 42 ms" in out
    assert "₹250.00" in out
    assert "Skipped in Quick Mode" in out
    assert "Data needed — not guessed" in out


def test_sparse_missing_fundamentals_rendered_honestly() -> None:
    dossier = _make_standard_dossier()
    dossier["brief"]["scorecard"] = {
        "growth_sales": {"score": None, "status": "missing", "plain_reason": "Not supplied."},
        "cash_safety": {"score": None, "status": "missing", "plain_reason": "Not supplied."},
        "fair_price": {"score": None, "status": "missing", "plain_reason": "Not supplied."},
        "price_trend": {"score": None, "status": "missing", "plain_reason": "<21 bars."},
        "risk_stability": {"score": None, "status": "missing", "plain_reason": "No volatility."},
    }
    out = render_research_dashboard(dossier)
    assert out.count("Data needed — not guessed") == 5


def test_xss_escaping_and_unsafe_links_blocked() -> None:
    dossier = _make_standard_dossier(xss=True)
    out = render_research_dashboard(dossier)
    _assert_safe_and_pure(out)
    assert "<script>alert(1)</script>" not in out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out
    assert "javascript:alert(3)" not in out
    assert "https://www.bseindia.com/filing" in out


@pytest.mark.parametrize("bad_ext", [".png", ".jpg", ".jpeg", ".svg", ".pdf", ".txt"])
def test_write_research_dashboard_blocks_non_html(tmp_path: Path, bad_ext: str) -> None:
    dossier = _make_standard_dossier()
    with pytest.raises(ValueError):
        write_research_dashboard(dossier, tmp_path / f"report{bad_ext}")


def test_write_research_dashboard_writes_html(tmp_path: Path) -> None:
    dossier = _make_standard_dossier()
    target = write_research_dashboard(dossier, tmp_path / "nested" / "dossier.html")
    assert target.exists()
    content = target.read_text(encoding="utf-8")
    _assert_safe_and_pure(content)
    assert "NSE:TEST" in content


def test_inline_js_syntax_valid_with_node(tmp_path: Path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    dossier = _make_standard_dossier()
    out = render_research_dashboard(dossier)
    scripts = re.findall(r"<script>(.*?)</script>", out, flags=re.S)
    assert len(scripts) == 1
    js_path = tmp_path / "inline.js"
    js_path.write_text(scripts[0], encoding="utf-8")
    proc = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_end_to_end_with_research_pipeline() -> None:
    from engine.research_pipeline import run_stock_research

    bars = [
        {
            "date": f"2026-01-{i + 1:02d}",
            "open": 100.0 + i * 0.5,
            "high": 102.0 + i * 0.5,
            "low": 99.0 + i * 0.5,
            "close": 101.0 + i * 0.5,
            "volume": 100000,
        }
        for i in range(30)
    ]
    dossier = run_stock_research(
        "NSE:DEMOEQ",
        mode="standard",
        fetcher_overrides={
            "quote": lambda _sym: {
                "price": 115.5,
                "previous_close": 115.0,
                "as_of": "2026-01-30 15:30:00",
                "provider": "mock",
                "delayed": True,
                "verified": False,
            },
            "history": lambda _sym, _days=252: bars,
            "news": lambda _sym: [],
            "regime": lambda: {"label": "Neutral", "score": 50},
        },
        use_cache=False,
    )
    out = render_research_dashboard(dossier)
    _assert_safe_and_pure(out)
    assert "NSE:DEMOEQ" in out
