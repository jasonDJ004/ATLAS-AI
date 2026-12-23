"""Offline unit tests for engine.research_pipeline (zero live network)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from engine import research_pipeline as rp

IST = timezone(timedelta(hours=5, minutes=30))


def _fresh_obs_iso(hours_ago: float = 2.0) -> str:
    return (datetime.now(timezone.utc).astimezone(IST) - timedelta(hours=hours_ago)).isoformat()


def _make_bars(count: int = 80, *, base: float = 100.0, flat: bool = False) -> list[dict[str, Any]]:
    today = datetime.now(timezone.utc).astimezone(IST).date()
    start = today - timedelta(days=count)
    bars: list[dict[str, Any]] = []
    px = base
    for i in range(count):
        day = start + timedelta(days=i)
        if not flat:
            px = max(5.0, px + (0.6 if i % 3 else -0.45))
        bars.append(
            {
                "time": day.isoformat(),
                "open": round(px - 0.4, 2),
                "high": round(px + 1.2, 2),
                "low": round(max(1.0, px - 1.2), 2),
                "close": round(px, 2),
                "volume": 400_000 + (i % 5) * 40_000,
            }
        )
    return bars


def _make_overrides(
    *,
    bars: list[dict[str, Any]] | None = None,
    quote_price: float = 112.5,
    inject_nan: bool = False,
) -> dict[str, Any]:
    bar_rows = bars if bars is not None else _make_bars(80)
    obs = _fresh_obs_iso(2.0)

    def _ohlcv(sym: str) -> dict[str, Any]:
        return {
            "provider": "mock_ohlcv",
            "bars": bar_rows,
            "current_price": bar_rows[-1]["close"] if bar_rows else None,
            "observed_at": obs,
            "verified": False,
            "delayed": True,
            "cached": False,
            "errors": [],
        }

    def _quote(sym: str) -> dict[str, Any]:
        return {
            "provider": "mock_quote",
            "price": float("nan") if inject_nan else quote_price,
            "observed_at": obs,
            "verified": False,
            "delayed": True,
            "stale": False,
            "errors": [],
        }

    def _news(sym: str) -> dict[str, Any]:
        return {
            "symbol": sym,
            "provider": "mock_news",
            "untrusted_data": True,
            "articles": [],
            "errors": [],
        }

    def _regime() -> dict[str, Any]:
        return {
            "regime": "neutral",
            "plain_label": "Mixed / Cautious",
            "score": 50,
            "missing_inputs": [],
            "components": {},
        }

    def _filings(sym: str) -> dict[str, Any]:
        return {
            "symbol": sym,
            "indexed_documents": 0,
            "matched_categories": [],
            "signals": {},
        }

    return {
        "ohlcv": _ohlcv,
        "quote": _quote,
        "news": _news,
        "regime": _regime,
        "filings": _filings,
    }


def test_quick_mode_skips_heavy_simulations() -> None:
    dossier = rp.run_stock_research(
        "NSE:ACME",
        mode="quick",
        use_cache=False,
        fetcher_overrides=_make_overrides(),
    )
    assert dossier["symbol"] == "NSE:ACME"
    assert dossier["mode"] == "quick"
    assert set(dossier["simulations"].keys()) == {
        "regime_replay",
        "sip_vs_lumpsum",
        "risk_cone",
        "recovery",
    }
    assert all(v is None for v in dossier["simulations"].values())
    assert len(dossier["walkthrough"]) == 5
    assert isinstance(dossier["brief_markdown"], str) and len(dossier["brief_markdown"]) > 50
    assert "provenance" in dossier
    assert set(dossier["timings_ms"].keys()) == {"pipeline_ms", "research_ms", "total_ms"}
    json.dumps(dossier, allow_nan=False)


def test_standard_mode_populates_all_dossier_sections() -> None:
    dossier = rp.run_stock_research(
        "NSE:ACME",
        mode="standard",
        position_value=100_000.0,
        cash=50_000.0,
        use_cache=False,
        fetcher_overrides=_make_overrides(),
    )
    assert dossier["symbol"] == "NSE:ACME"
    assert dossier["mode"] == "standard"

    sims = dossier["simulations"]
    assert sims["regime_replay"] is not None
    assert sims["sip_vs_lumpsum"] is not None
    assert sims["risk_cone"] is not None
    assert sims["recovery"] is not None

    assert len(dossier["walkthrough"]) == 5
    for step in dossier["walkthrough"]:
        assert {"step", "title", "headline", "detail", "watch_for", "status"} <= set(step.keys())

    scorecard = dossier["brief"]["scorecard"]
    assert isinstance(scorecard, dict)
    assert len(scorecard) == 5

    assert isinstance(dossier["brief_markdown"], str) and "NSE:ACME" in dossier["brief_markdown"]
    assert isinstance(dossier["explained_metrics"], list)
    assert len(dossier["explained_metrics"]) >= 3
    keys = {m["key"] for m in dossier["explained_metrics"]}
    assert "ann_vol_pct" in keys
    assert "max_drawdown_pct" in keys

    json.dumps(dossier, allow_nan=False)


def test_optional_fundamentals_corp_actions_and_filings_passthrough() -> None:
    fundamentals = {
        "pe_ratio": 18.5,
        "roe_pct": 21.0,
        "debt_to_equity": 0.25,
        "revenue_growth_pct": 16.0,
    }
    corporate_actions = [
        {"kind": "split", "ex_date": "2026-04-24", "factor": 5.0, "plain_label": "1:5 Stock Split"}
    ]
    filing_signals = {
        "indexed_documents": 1,
        "matched_categories": ["dilution_warrants"],
        "signals": {
            "dilution_warrants": {
                "plain_label": "Extra Shares / Warrants",
                "technical_term": "Preferential Allotment / Warrants",
                "severity": "high",
                "count": 1,
                "citations": [
                    {
                        "title": "Board Outcome",
                        "doc_date": "2026-11-10",
                        "excerpt": "Approved issue of convertible warrants.",
                    }
                ],
            }
        },
    }

    dossier = rp.run_stock_research(
        "NSE:ACME",
        mode="quick",
        fundamentals=fundamentals,
        corporate_actions=corporate_actions,
        filing_signals=filing_signals,
        use_cache=False,
        fetcher_overrides=_make_overrides(),
    )
    brief_text = json.dumps(dossier["brief"], allow_nan=False)
    assert "Extra Shares / Warrants" in brief_text or "warrants" in brief_text.lower()
    assert "2026-04-24" in brief_text or "split" in brief_text.lower()
    assert "18.5" in brief_text or dossier["brief"]["fundamentals"]["pe_ratio"] == 18.5


def test_sparse_ipo_omits_levels_and_sims_when_vol_unavailable() -> None:
    # Single completed bar => no prior 20-bar S/R and no volatility => sims must stay None
    single_bar = _make_bars(1, base=250.0)
    dossier = rp.run_stock_research(
        "NSE:NEWIPO",
        mode="standard",
        use_cache=False,
        fetcher_overrides=_make_overrides(bars=single_bar, quote_price=250.0),
    )
    assert dossier["report"]["levels"]["sufficient_bars"] is False
    assert dossier["report"]["levels"]["s1"] is None
    assert dossier["report"]["levels"]["r1"] is None
    assert dossier["report"]["levels"]["ann_vol_pct"] is None
    assert all(v is None for v in dossier["simulations"].values())
    json.dumps(dossier, allow_nan=False)

    # 10 bars with flat closes => <21 bars (no S/R) and zero vol (no sims)
    flat_bars = _make_bars(10, base=100.0, flat=True)
    dossier_flat = rp.run_stock_research(
        "NSE:FLATIPO",
        mode="standard",
        use_cache=False,
        fetcher_overrides=_make_overrides(bars=flat_bars, quote_price=100.0),
    )
    assert dossier_flat["report"]["levels"]["sufficient_bars"] is False
    assert dossier_flat["report"]["levels"]["s1"] is None
    assert dossier_flat["report"]["levels"]["r1"] is None
    assert all(v is None for v in dossier_flat["simulations"].values())
    json.dumps(dossier_flat, allow_nan=False)


def test_strict_json_sanitizes_nan_and_inf() -> None:
    dossier = rp.run_stock_research(
        "NSE:ACME",
        mode="quick",
        use_cache=False,
        fetcher_overrides=_make_overrides(inject_nan=True),
    )
    encoded = json.dumps(dossier, allow_nan=False)
    assert "NaN" not in encoded
    assert "Infinity" not in encoded


@pytest.mark.parametrize("bad_ext", [".png", ".pdf", ".svg", ".jpg", ".jpeg"])
def test_cli_rejects_static_exports(bad_ext: str, tmp_path: Path) -> None:
    out_file = tmp_path / f"report{bad_ext}"
    with pytest.raises(ValueError, match="disallowed"):
        rp.main(["NSE:ACME", "--html", str(out_file)])


def test_cli_writes_md_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    md_file = tmp_path / "memo.md"
    fake_dossier = rp.run_stock_research(
        "NSE:ACME",
        mode="quick",
        use_cache=False,
        fetcher_overrides=_make_overrides(),
    )
    with patch.object(rp, "run_stock_research", return_value=fake_dossier):
        rc = rp.main(["NSE:ACME", "--mode", "quick", "--md", str(md_file), "--json"])
    assert rc == 0
    assert md_file.exists()
    assert "NSE:ACME" in md_file.read_text(encoding="utf-8")
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["symbol"] == "NSE:ACME"
    assert parsed["mode"] == "quick"


def test_invalid_mode_raises() -> None:
    with pytest.raises(ValueError, match="Invalid mode"):
        rp.run_stock_research("NSE:ACME", mode="ultra", fetcher_overrides=_make_overrides())
