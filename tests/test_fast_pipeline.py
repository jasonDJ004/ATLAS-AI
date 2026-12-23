"""Offline unit tests for engine.fast_pipeline (zero live network)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import time
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest

from engine import fast_pipeline as fp
from engine.fast_cache import FastTTLCache

IST = timezone(timedelta(hours=5, minutes=30))


def _make_bars(count: int = 80, *, include_today: bool = False, base: float = 100.0, cliff: bool = False) -> list[dict[str, Any]]:
    today = datetime.now(timezone.utc).astimezone(IST).date()
    # End strictly before today so all `count` bars are completed.
    start = today - timedelta(days=count)
    bars: list[dict[str, Any]] = []
    px = base
    for i in range(count):
        day = start + timedelta(days=i)
        drift = 0.35 if i % 3 else -0.25
        px = max(5.0, px + drift)
        if cliff and i == count // 2:
            px = px * 0.10  # Unadjusted 10:1 split/bonus cliff
        bars.append(
            {
                "time": day.isoformat(),
                "open": round(px - 0.5, 2),
                "high": round(px + 1.5, 2),
                "low": round(max(1.0, px - 1.5), 2),
                "close": round(px, 2),
                "volume": 500_000 + (i % 7) * 50_000,
            }
        )
    if include_today:
        bars.append(
            {
                "time": today.isoformat(),
                "open": round(px, 2),
                "high": round(px + 99.0, 2),  # Must never leak into completed S/R!
                "low": round(max(1.0, px - 50.0), 2),
                "close": round(px + 12.0, 2),
                "volume": 9_999_999,
            }
        )
    return bars


def _fresh_obs_iso(hours_ago: float = 2.0) -> str:
    return (datetime.now(timezone.utc).astimezone(IST) - timedelta(hours=hours_ago)).isoformat()


def _make_overrides(
    *,
    bars: list[dict[str, Any]] | None = None,
    quote_price: float = 112.5,
    quote_observed_at: str | None = None,
    quote_stale: bool = False,
    delay_s: float = 0.0,
    fail_keys: set[str] | None = None,
    inject_nan: bool = False,
    include_today_bar: bool = False,
    symbol_label: str = "NSE:ACME",
) -> dict[str, Any]:
    bar_rows = bars if bars is not None else _make_bars(80, include_today=include_today_bar)
    obs = quote_observed_at if quote_observed_at is not None else _fresh_obs_iso(2.0)
    fails = fail_keys or set()

    def _maybe_sleep_fail(key: str) -> None:
        if delay_s > 0:
            time.sleep(delay_s)
        if key in fails:
            raise RuntimeError(f"simulated {key} outage")

    def _ohlcv(sym: str) -> dict[str, Any]:
        _maybe_sleep_fail("ohlcv")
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
        _maybe_sleep_fail("quote")
        return {
            "provider": "mock_quote",
            "price": float("nan") if inject_nan else quote_price,
            "observed_at": obs,
            "verified": False,
            "delayed": True,
            "stale": quote_stale,
            "errors": [],
        }

    def _news(sym: str) -> dict[str, Any]:
        _maybe_sleep_fail("news")
        return {
            "symbol": sym,
            "provider": "mock_news",
            "untrusted_data": True,
            "articles": [
                {
                    "title": f"{sym} quarterly update reported",
                    "source": "MockWire",
                    "published_at": _fresh_obs_iso(6.0),
                    "url": "https://example.com/news/1",
                }
            ],
            "errors": [],
        }

    def _regime() -> dict[str, Any]:
        _maybe_sleep_fail("regime")
        return {
            "india_vix": 15.2,
            "usd_inr_chg_20d_pct": 0.4,
            "brent_chg_20d_pct": -1.5,
            "nifty_chg_20d_pct": 2.1,
            "gsec_10y_bp_chg_20d": float("nan") if inject_nan else None,
            "fii_net_20d_cr": None,
            "dii_net_20d_cr": None,
            "as_of": obs,
            "delayed": True,
            "verified": False,
            "provider": "mock_macro",
            "gaps": [],
        }

    def _filings(sym: str) -> dict[str, Any]:
        _maybe_sleep_fail("filings")
        return {
            "symbol": sym,
            "status": "no_indexed_documents",
            "indexed_documents": 0,
            "indexed_chunks": 0,
            "matched_categories": [],
            "signals": {},
            "gaps": ["No local filings indexed."],
            "injection_warnings": [],
            "plain_summary": f"No filings indexed for {symbol_label}.",
            "untrusted_data": True,
        }

    def _prov_status() -> dict[str, Any]:
        return {"providers": [{"name": "mock", "configured": True}], "configured_count": 1}

    return {
        "ohlcv": _ohlcv,
        "quote": _quote,
        "news": _news,
        "regime": _regime,
        "filings": _filings,
        "provider_status": _prov_status,
    }


def test_quick_mode_and_intraday_exclusion() -> None:
    bars = _make_bars(80, include_today=True)
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:ACME",
        mode="quick",
        cache=cache,
        fetcher_overrides=_make_overrides(bars=bars),
    )

    assert rep["symbol"] == "NSE:ACME"
    assert rep["mode"] == "quick"
    assert rep["bars_completed"] == 80
    assert rep["completed_date"] == bars[-2]["time"]
    assert rep["completed_close"] == round(bars[-2]["close"], 2)
    # Today's bar had high = px + 99.0; it must NOT enter hi52 or r1.
    assert rep["levels"]["r1"] < bars[-1]["high"] - 50.0
    assert rep["levels"]["hi52"] < bars[-1]["high"] - 50.0
    assert rep["stress"] is None
    assert rep["mc"] is None
    assert rep["backtest"] is None
    assert len(rep["news"]) == 1 and rep["news"][0]["untrusted_data"] is True
    assert rep["regime"]["regime"] in {"risk_on", "range_bound", "risk_off", "stress"}
    assert rep["judge"]["verdict"] in {"APPROVE", "APPROVE_WITH_WARNINGS", "REVISE", "BLOCK"}
    assert set(("ohlcv_ms", "quote_ms", "news_ms", "regime_ms", "filings_ms", "quant_ms", "judge_ms", "total_ms")) <= set(rep["timings_ms"])
    assert rep["errors"] == []
    assert rep["plain_summary"]["headline"]
    assert rep["plain_summary"]["delay_note"]
    assert rep["provider_status"]["configured_count"] == 1
    json.dumps(rep, allow_nan=False)


def test_standard_mode_has_10k_mc_stress_and_backtest() -> None:
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:TCS",
        mode="standard",
        position_value=150_000.0,
        cash=50_000.0,
        cache=cache,
        fetcher_overrides=_make_overrides(),
    )
    assert rep["mode"] == "standard"
    assert rep["mc"] is not None and rep["mc"]["paths"] == 10_000
    assert rep["stress"] is not None and len(rep["stress"]["scenarios"]) == 10
    # Non-AHCL symbols must not leak AHCL-specific scenario text.
    assert all("23.80" not in s["label"] and "37.24" not in s["label"] for s in rep["stress"]["scenarios"])
    assert rep["backtest"] is not None and rep["backtest"]["sma_window"] == 20
    assert rep["stress"]["position_value_inr"] == 150_000.0
    assert rep["stress"]["cash_inr"] == 50_000.0
    json.dumps(rep, allow_nan=False)


def test_deep_mode_has_100k_mc() -> None:
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:AHCL",
        mode="deep",
        cache=cache,
        fetcher_overrides=_make_overrides(bars=_make_bars(80, base=26.0), quote_price=26.5),
    )
    assert rep["mode"] == "deep"
    assert rep["mc"] is not None and rep["mc"]["paths"] == 100_000
    assert rep["stress"] is not None and len(rep["stress"]["scenarios"]) == 10
    assert rep["backtest"] is not None
    json.dumps(rep, allow_nan=False)


def test_concurrent_io_speedup() -> None:
    cache = FastTTLCache()
    sleep_s = 0.05  # 5 stages x 50ms = 250ms sequentially
    t0 = time.perf_counter()
    rep = fp.analyze_fast(
        "NSE:FAST",
        mode="quick",
        cache=cache,
        max_workers=5,
        fetcher_overrides=_make_overrides(delay_s=sleep_s),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    stage_sum = sum(rep["timings_ms"][k] for k in ("ohlcv_ms", "quote_ms", "news_ms", "regime_ms", "filings_ms"))
    assert stage_sum >= 200.0
    # Concurrent execution must be materially faster than sequential sum.
    assert elapsed_ms < stage_sum * 0.72, f"Expected concurrency speedup: wall={elapsed_ms:.1f}ms vs sum={stage_sum:.1f}ms"


def test_cache_hit_speedup_on_second_call() -> None:
    cache = FastTTLCache()
    overrides = _make_overrides(delay_s=0.06)

    cold = fp.analyze_fast("NSE:CACHE", mode="quick", cache=cache, fetcher_overrides=overrides)
    warm = fp.analyze_fast("NSE:CACHE", mode="quick", cache=cache, fetcher_overrides=overrides)

    assert all(not hit for hit in cold["cache_hits"].values())
    assert all(hit for hit in warm["cache_hits"].values())
    assert warm["cache_stats"]["hits"] >= 5
    assert warm["timings_ms"]["total_ms"] < cold["timings_ms"]["total_ms"] * 0.5


def test_graceful_degradation_when_news_regime_filings_fail() -> None:
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:RESIL",
        mode="quick",
        cache=cache,
        fetcher_overrides=_make_overrides(fail_keys={"news", "regime", "filings"}),
    )
    assert rep["completed_close"] is not None
    assert rep["levels"]["s1"] is not None
    assert rep["levels"]["r1"] is not None
    assert rep["news"] == []
    assert rep["regime"] is None
    assert rep["filings"] is None
    assert len(rep["errors"]) == 3
    assert any("news:" in e for e in rep["errors"])
    assert any("regime:" in e for e in rep["errors"])
    assert any("filings:" in e for e in rep["errors"])
    assert rep["judge"]["verdict"] in {"APPROVE_WITH_WARNINGS", "REVISE", "BLOCK"}
    json.dumps(rep, allow_nan=False)


def test_ipo_under_21_completed_bars_never_guesses_levels() -> None:
    bars = _make_bars(12, include_today=True, base=50.0)
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:NEWIPO",
        mode="quick",
        cache=cache,
        fetcher_overrides=_make_overrides(bars=bars, quote_price=55.0),
    )
    assert rep["bars_completed"] == 12
    assert rep["completed_date"] == bars[-2]["time"]
    assert rep["levels"]["sufficient_bars"] is False
    assert rep["levels"]["s1"] is None
    assert rep["levels"]["r1"] is None
    assert rep["levels"]["sma20"] is None
    assert rep["oracle"]["levels_20"] is None
    assert any(a["rule"] == "insufficient_bars" for a in rep["alerts"])
    assert any("21" in g for g in rep["oracle"]["gaps"])
    json.dumps(rep, allow_nan=False)


def test_stale_quote_blocks_and_waits_for_data() -> None:
    old_ts = _fresh_obs_iso(hours_ago=24.0 * 10)  # 10 days old
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:OLD",
        mode="quick",
        cache=cache,
        fetcher_overrides=_make_overrides(quote_observed_at=old_ts),
    )
    assert rep["stale"] is True
    assert rep["judge"]["verdict"] == "BLOCK"
    assert rep["judge"]["final_action"] == "WAIT FOR DATA"
    assert rep["oracle"]["stale_flags"]


def test_missing_quote_timestamp_triggers_block() -> None:
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:NOTIME",
        mode="quick",
        cache=cache,
        fetcher_overrides=_make_overrides(quote_observed_at=""),
    )
    assert rep["stale"] is True
    assert rep["judge"]["verdict"] == "BLOCK"
    assert rep["judge"]["final_action"] == "WAIT FOR DATA"


def test_json_serializable_without_nan_or_inf() -> None:
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:NANOK",
        mode="standard",
        cache=cache,
        fetcher_overrides=_make_overrides(inject_nan=True),
    )
    dumped = json.dumps(rep, allow_nan=False)
    parsed = json.loads(dumped)
    assert parsed["quote"]["price"] is None
    assert parsed["symbol"] == "NSE:NANOK"


def test_corporate_action_cliff_and_protected_holding() -> None:
    bars = _make_bars(80, base=200.0, cliff=True)
    cache = FastTTLCache()
    rep = fp.analyze_fast(
        "NSE:SPLIT",
        mode="quick",
        protected_symbols={"NSE:SPLIT"},
        cache=cache,
        fetcher_overrides=_make_overrides(bars=bars, quote_price=22.0),
    )
    assert rep["corporate_action_guard"]["suspect_corporate_action"] is True
    assert any(t["category"] == "corporate_action_cliff" for t in rep["sentinel"]["threats"])
    assert rep["judge"]["final_action"] == "HOLD"


def test_atlas_rust_zero_fallback_clean_and_accurate() -> None:
    bars = _make_bars(80, base=100.0)
    overrides = _make_overrides(bars=bars)

    with patch.dict(os.environ, {"ATLAS_RUST": "0"}):
        py_rep = fp.analyze_fast("NSE:PYFB", mode="standard", use_cache=False, fetcher_overrides=overrides)

    assert py_rep["backend"] == "python"
    assert py_rep["levels"]["s1"] is not None
    assert py_rep["levels"]["r1"] is not None
    assert py_rep["levels"]["sma20"] is not None
    assert py_rep["levels"]["rsi14"] is not None
    assert py_rep["mc"] is not None and py_rep["mc"]["backend"] == "python"
    assert py_rep["stress"] is not None and py_rep["stress"]["backend"] == "python"
    assert py_rep["backtest"] is not None and py_rep["backtest"]["backend"] == "python"
    # Verify prior-20-bar S/R excludes the latest completed bar.
    prior_20 = bars[-21:-1]
    assert py_rep["levels"]["s1"] == round(min(b["low"] for b in prior_20), 2)
    assert py_rep["levels"]["r1"] == round(max(b["high"] for b in prior_20), 2)
    json.dumps(py_rep, allow_nan=False)

    # Compare against Rust backend if available in this environment.
    if os.getenv("ATLAS_RUST") == "1":
        rs_rep = fp.analyze_fast("NSE:PYFB", mode="quick", use_cache=False, fetcher_overrides=overrides)
        if rs_rep["backend"] == "rust":
            for k in ("s1", "r1", "sma20", "sma50", "rsi14", "atr14", "max_drawdown_pct"):
                assert py_rep["levels"][k] == pytest.approx(rs_rep["levels"][k], abs=0.05), f"Mismatch on {k}"


@pytest.mark.parametrize("bad_ext", [".png", ".pdf", ".svg", ".jpg", ".jpeg"])
def test_cli_rejects_static_exports(bad_ext: str, tmp_path: Path) -> None:
    out = tmp_path / f"report{bad_ext}"
    with pytest.raises(ValueError, match="disallowed"):
        fp.main(["NSE:ACME", "--mode", "quick", "--html", str(out)])


def test_cli_json_and_html_export(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "report.html"
    fake_report = fp.analyze_fast(
        "NSE:CLI",
        mode="quick",
        cache=FastTTLCache(),
        fetcher_overrides=_make_overrides(),
    )
    with patch.object(fp, "analyze_fast", return_value=fake_report):
        with patch("engine.fast_dashboard.render_fast_dashboard", return_value="<!doctype html><html><body>ok</body></html>", create=True):
            rc = fp.main(["NSE:CLI", "--mode", "quick", "--json", "--html", str(out), "--no-cache", "--portfolio", "300000"])
    assert rc == 0
    assert out.exists() and "ok" in out.read_text(encoding="utf-8")
    stdout = capsys.readouterr().out
    parsed = json.loads(stdout)
    assert parsed["symbol"] == "NSE:CLI"


def test_invalid_mode_raises() -> None:
    with pytest.raises(ValueError, match="Unsupported mode"):
        fp.analyze_fast("NSE:ACME", mode="turbo", use_cache=False, fetcher_overrides=_make_overrides())


def test_concurrent_scans_share_only_source_data():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from unittest.mock import Mock

    cache = FastTTLCache()
    providers = {name: Mock(wraps=fn) for name, fn in _make_overrides(delay_s=0.05).items()}
    start = Barrier(6)

    def scan(index):
        start.wait(timeout=10)
        return fp.analyze_fast("NSE:BURST", cache=cache, fetcher_overrides=providers, position_value=1000 + index)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(scan, range(6)))
    for name in ("ohlcv", "quote", "regime", "news", "filings"):
        assert providers[name].call_count == 1
        assert sum(not report["cache_hits"][name] for report in results) == 1
    assert cache.stats()["misses"] == 5
    assert cache.stats()["hits"] == 25
    for i, report in enumerate(results):
        assert report["sentinel"]["exposure"]["position_value_inr"] == 1000 + i


def test_provider_identity_and_explicit_bypass():
    cache = FastTTLCache()
    original = _make_overrides(quote_price=106)
    changed = dict(original, quote=_make_overrides(quote_price=104)["quote"])

    def run(providers, use_cache=True):
        return fp.analyze_fast("NSE:PROVIDER", cache=cache, fetcher_overrides=providers, use_cache=use_cache)

    assert run(original)["quote"]["price"] == 106
    second = run(changed)
    assert second["quote"]["price"] == 104
    assert not second["cache_hits"]["quote"] and second["cache_hits"]["news"]
    assert run(original)["quote"]["price"] == 106
    assert not any(run(original, use_cache=False)["cache_hits"].values())


@pytest.mark.parametrize("source", ["ohlcv", "quote", "news"])
def test_expired_cache_recovery_and_safety(source, monkeypatch):
    from types import SimpleNamespace
    from engine import fast_cache, fast_dashboard

    clock = 10.0
    monkeypatch.setattr(fast_cache, "time", SimpleNamespace(monotonic=lambda: clock, perf_counter=time.perf_counter))
    cache = FastTTLCache()
    providers = _make_overrides()
    fetch = providers[source]
    offline = False

    def flaky(symbol):
        if offline:
            raise RuntimeError("test outage")
        return fetch(symbol)

    providers[source] = flaky

    def run():
        return fp.analyze_fast("NSE:RETRY", cache=cache, fetcher_overrides=providers)

    assert not run()["stale"]
    offline = True
    clock += 301
    report = run()
    assert report["stale_sources"] == [source]
    assert report["cache_hits"][source]
    assert any("expired snapshot" in gap for gap in report["oracle"]["gaps"])
    if source != "news":
        assert report["stale"] and report["judge"]["verdict"] == "BLOCK"
        assert report["judge"]["final_action"] == "WAIT FOR DATA"
        assert "Outdated price" in fast_dashboard.render_fast_dashboard(report)
    else:
        assert not report["stale"]
    clock += 901
    expired = run()
    assert not expired["cache_hits"][source] and not expired["stale_sources"]
    if source != "news":
        assert expired["judge"]["final_action"] == "WAIT FOR DATA"
    offline = False
    recovered = run()
    assert not recovered["cache_hits"][source] and not recovered["stale"]
    assert not recovered["stale_sources"]
