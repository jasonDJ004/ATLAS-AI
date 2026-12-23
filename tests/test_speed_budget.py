"""Deterministic offline speed-budget & Rust/Python parity regression tests.

Bounds are generous enough to stay green on loaded CI VMs while catching ~10x
regressions across ATLAS-AI's hot quant, judge, alert, RAG, and adjustment paths.
Zero network calls, zero private workspace reads.
"""

from __future__ import annotations

from datetime import date, timedelta
from time import perf_counter
from typing import Any

import numpy as np
import pandas as pd
import pytest

from engine import (
    alerts,
    corporate_actions,
    equity_stress,
    filings_rag,
    judge,
    native_stats,
)
from engine.contracts import AtlasDecision, OracleReport, SentinelReport
from engine.technical_analysis import technical


def _rust_available() -> bool:
    try:
        native_stats.library_path()
        return native_stats.technical_metrics([10.0, 11.0, 12.0], backend="rust") is not None
    except (OSError, RuntimeError, ValueError):
        return False


def _make_ohlcv(n: int = 500, seed: int = 42) -> tuple[list[float], list[float], list[float], list[dict[str, Any]], pd.DataFrame]:
    rng = np.random.default_rng(seed)
    closes_arr = 100.0 * np.exp(np.cumsum(rng.normal(0.0005, 0.015, n)))
    highs_arr = closes_arr * rng.uniform(1.002, 1.018, n)
    lows_arr = closes_arr * rng.uniform(0.982, 0.998, n)
    opens_arr = np.r_[closes_arr[0], closes_arr[:-1]]
    vols_arr = rng.integers(50_000, 500_000, n).astype(np.float64)

    # Strictly ascending calendar dates ending before today for deterministic offline bars.
    start = date(2024, 6, 1)
    dates = [start + timedelta(days=i) for i in range(n)]
    bars = [
        {
            "time": d.isoformat(),
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
            "volume": float(v),
        }
        for d, o, h, l, c, v in zip(dates, opens_arr, highs_arr, lows_arr, closes_arr, vols_arr, strict=True)
    ]
    df = pd.DataFrame(
        {
            "open": opens_arr,
            "high": highs_arr,
            "low": lows_arr,
            "close": closes_arr,
            "volume": vols_arr,
        },
        index=pd.to_datetime([d.isoformat() for d in dates]),
    )
    return closes_arr.tolist(), highs_arr.tolist(), lows_arr.tolist(), bars, df


def _elapsed_ms(fn) -> tuple[Any, float]:
    t0 = perf_counter()
    res = fn()
    return res, (perf_counter() - t0) * 1000.0


def test_technical_metrics_500_bars_rust_speed_budget() -> None:
    if not _rust_available():
        pytest.skip("Rust native library not built")
    closes, highs, lows, _, _ = _make_ohlcv(500)
    # Warm up CDLL/page cache once before timing.
    native_stats.technical_metrics(closes, highs, lows, backend="rust")

    res, ms = _elapsed_ms(
        lambda: native_stats.technical_metrics(closes, highs, lows, backend="rust")
    )
    assert res is not None
    assert res["support"] is not None and res["resistance"] is not None
    assert ms < 50.0, f"technical_metrics(500, rust) took {ms:.2f} ms (budget < 50 ms)"


def test_stock_stress_matrix_10_shocks_speed_budget() -> None:
    res, ms = _elapsed_ms(
        lambda: equity_stress.stock_stress_matrix(
            "NSE:TEST",
            100_000.0,
            cash=50_000.0,
            median_daily_turnover_inr=50_000_000.0,
            min_daily_turnover_inr=20_000_000.0,
        )
    )
    assert len(res["scenarios"]) == 10
    assert ms < 20.0, f"stock_stress_matrix(10 shocks) took {ms:.2f} ms (budget < 20 ms)"


def test_fat_tail_monte_carlo_10k_paths_speed_budget() -> None:
    res, ms = _elapsed_ms(
        lambda: equity_stress.fat_tail_monte_carlo(
            100.0,
            0.35,
            position_value=100_000.0,
            months=12,
            paths=10_000,
            seed=42,
        )
    )
    assert res["paths"] == 10_000
    assert res["fat_tail_jump"]["es99_loss"] >= res["gaussian"]["es99_loss"]
    assert ms < 250.0, f"fat_tail_monte_carlo(10k) took {ms:.2f} ms (budget < 250 ms)"


def test_strategy_stress_backtest_252_bars_speed_budget() -> None:
    closes, _, _, _, _ = _make_ohlcv(252)
    res, ms = _elapsed_ms(
        lambda: equity_stress.strategy_stress_backtest(closes, sma_window=20)
    )
    assert res["bars"] == 252
    assert "buy_and_hold" in res and "sma_trend_filter" in res
    assert ms < 30.0, f"strategy_stress_backtest(252) took {ms:.2f} ms (budget < 30 ms)"


def test_judge_assess_decision_speed_budget() -> None:
    sentinel = SentinelReport(
        as_of="2026-12-23",
        threats=[{"id": "t1", "severity": "low", "summary": "Normal cyclical risk"}],
        exposure={"top1_weight": 0.10},
        confidence=0.80,
    )
    oracle = OracleReport(
        as_of="2026-12-23",
        levels_20={"support": 90.0, "resistance": 120.0, "close": 100.0},
        peer_stats={"valid_count": 3},
        confidence=0.80,
        provenance="public_delayed",
    )
    decision = AtlasDecision(
        symbol="NSE:TEST",
        action="BUY",
        confidence=0.70,
        rationale="Solid cash conversion and manageable leverage at fair multiple.",
        bull_case="Margin expansion and steady demand.",
        bear_case="Raw material volatility and multiple compression.",
        invalidation="Daily close below ₹90.",
        review_date="2027-03-31",
    )
    verdict, ms = _elapsed_ms(
        lambda: judge.assess_decision(
            decision,
            sentinel,
            oracle,
            current_price=100.0,
            delayed_data=True,
        )
    )
    assert verdict.verdict in judge.VERDICTS
    assert ms < 10.0, f"judge.assess_decision took {ms:.2f} ms (budget < 10 ms)"


def test_alerts_evaluate_bars_60_bars_speed_budget() -> None:
    _, _, _, bars, _ = _make_ohlcv(60)
    res, ms = _elapsed_ms(
        lambda: alerts.evaluate_bars(
            "NSE:TEST",
            bars,
            observed_at="2026-12-23T15:30:00+05:30",
            provider="synthetic",
            delayed=True,
        )
    )
    assert res["support_20"] is not None and res["resistance_20"] is not None
    assert ms < 20.0, f"alerts.evaluate_bars(60) took {ms:.2f} ms (budget < 20 ms)"


def test_filings_rag_ingest_10_chunks_and_fts5_search_speed_budget(tmp_path) -> None:
    db_path = tmp_path / "filings_speed.sqlite3"
    # 10 headed sections sized cleanly below max_chars=1200 -> exactly 10 chunks.
    doc_text = "\n\n".join(
        f"## Section {i}\n"
        f"Management guidance revenue target ₹{100 + i} Cr with strong operating cash flow "
        f"and zero convertible warrants. " + ("disclosure " * 40)
        for i in range(10)
    )
    with filings_rag.FilingIndex(db_path) as idx:
        def _ingest_and_search() -> tuple[dict[str, Any], list[dict[str, Any]]]:
            ingested = idx.ingest_document(
                "NSE:TEST",
                "fy26_q2_update",
                "FY26 Q2 Update",
                doc_text,
                doc_date="2026-11-14",
                doc_type="filing",
            )
            hits = idx.search("operating cash flow guidance", symbol="NSE:TEST", limit=5)
            return ingested, hits

        (ingested, hits), ms = _elapsed_ms(_ingest_and_search)

    assert ingested["chunks_indexed"] == 10
    assert len(hits) >= 1
    assert ms < 250.0, f"FilingIndex ingest(10)+search took {ms:.2f} ms (budget < 250 ms)"


def test_corporate_actions_adjust_ohlcv_500_bars_speed_budget() -> None:
    _, _, _, bars, _ = _make_ohlcv(500)
    actions = [
        corporate_actions.CorporateAction("NSE:TEST", "2025-03-15", "bonus", 1, 1),
        corporate_actions.CorporateAction("NSE:TEST", "2025-06-20", "split", 5, 1),
    ]
    res, ms = _elapsed_ms(
        lambda: corporate_actions.adjust_ohlcv_bars(bars, actions, symbol="NSE:TEST")
    )
    assert len(res) == 500
    assert ms < 30.0, f"adjust_ohlcv_bars(500) took {ms:.2f} ms (budget < 30 ms)"


def test_technical_metrics_rust_python_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    if not _rust_available():
        pytest.skip("Rust native library not built")
    closes, highs, lows, _, df = _make_ohlcv(500, seed=123)

    rs = native_stats.technical_metrics(closes, highs, lows, backend="rust")
    monkeypatch.setenv("ATLAS_RUST", "0")
    py = technical(df)

    assert rs is not None
    keys = (
        "sma20",
        "sma50",
        "sma200",
        "rsi14",
        "macd",
        "signal",
        "histogram",
        "lower",
        "upper",
        "atr14",
        "support",
        "resistance",
    )
    for k in keys:
        assert py[k] is not None and rs[k] is not None, f"missing {k}"
        assert rs[k] == pytest.approx(py[k], rel=1e-9, abs=1e-9), f"mismatch on {k}: rs={rs[k]} py={py[k]}"

    arr = np.asarray(closes, dtype=np.float64)
    peaks = np.maximum.accumulate(arr)
    py_max_dd = float(np.min(arr / peaks - 1.0))
    assert rs["max_drawdown"] == pytest.approx(py_max_dd, rel=1e-12, abs=1e-12)


def test_stock_stress_matrix_rust_python_parity() -> None:
    if not _rust_available():
        pytest.skip("Rust native library not built")
    kwargs = dict(
        cash=50_000.0,
        median_daily_turnover_inr=56_600_000.0,
        min_daily_turnover_inr=24_600_000.0,
        participation_rate=0.10,
    )
    rs = equity_stress.stock_stress_matrix("NSE:TEST", 100_000.0, backend="rust", **kwargs)
    py = equity_stress.stock_stress_matrix("NSE:TEST", 100_000.0, backend="python", **kwargs)

    assert rs["backend"] == "rust"
    assert py["backend"] == "python"
    assert rs["worst_case_id"] == py["worst_case_id"]
    assert rs["worst_case_loss_inr"] == pytest.approx(py["worst_case_loss_inr"], abs=1e-6)
    assert rs["exit_days_median"] == py["exit_days_median"]
    assert rs["exit_days_worst_turnover"] == py["exit_days_worst_turnover"]
    assert len(rs["scenarios"]) == len(py["scenarios"]) == 10
    for r_row, p_row in zip(rs["scenarios"], py["scenarios"], strict=True):
        assert r_row["id"] == p_row["id"]
        for field in ("shock_pct", "pnl_inr", "loss_inr", "portfolio_after_inr", "portfolio_impact_pct"):
            assert r_row[field] == pytest.approx(p_row[field], abs=1e-6)
