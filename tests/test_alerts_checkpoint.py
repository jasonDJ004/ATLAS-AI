import json
from pathlib import Path

import pytest

from engine.alerts import evaluate_bars, load_watchlist
from engine.checkpoint import RunCheckpoint
from engine.visuals import trading_chart


def _bars(closes, *, vol=1000.0, spike_last=None):
    out = []
    for i, c in enumerate(closes):
        v = spike_last if (spike_last is not None and i == len(closes) - 1) else vol
        out.append(
            {
                "time": f"2026-10-{(i % 28) + 1:02d}",
                "open": c,
                "high": c + 1.0,
                "low": c - 1.0,
                "close": c,
                "volume": v,
            }
        )
    return out


def test_alerts_insufficient_bars_emits_gap():
    res = evaluate_bars("NSE:TEST", _bars([100.0] * 10), provider="yahoo_public")
    assert res["support_20"] is None
    assert any(a["rule"] == "insufficient_bars" and a["severity"] == "gap" for a in res["alerts"])


def test_alerts_sr_breakout_and_volume_spike():
    closes = [100.0] * 21 + [105.0]
    bars = _bars(closes, vol=1000.0, spike_last=3200.0)
    res = evaluate_bars("NSE:TEST", bars, provider="yahoo_public", current_price=105.0)
    rules = {a["rule"] for a in res["alerts"]}
    assert "sr_breakout" in rules
    assert "volume_spike" in rules
    assert res["volume_ratio"] >= 2.5


def test_alerts_sr_support_touch_and_breakdown():
    closes = [100.0] * 22
    bars = _bars(closes)
    # prior 20-bar low is 99.0; 99.5 is within 1.5% touch zone
    touch = evaluate_bars("NSE:TEST", bars, current_price=99.5)
    assert any(a["rule"] == "sr_support_touch" for a in touch["alerts"])
    brk = evaluate_bars("NSE:TEST", bars, current_price=97.0)
    assert any(a["rule"] == "sr_breakdown" for a in brk["alerts"])


def test_alerts_dma_cross_bullish():
    # Long downtrend followed by sharp rebound so SMA20 crosses above SMA50 on last bar
    closes = [120.0 - i * 0.5 for i in range(45)] + [98.0 + i * 3.0 for i in range(15)]
    # Find the exact bar where crossover happens
    crossed = False
    for end in range(51, len(closes) + 1):
        res = evaluate_bars("NSE:TEST", _bars(closes[:end]))
        if any(a["rule"] == "dma_cross_bullish" for a in res["alerts"]):
            crossed = True
            break
    assert crossed


def test_load_watchlist_normalizes_symbols(tmp_path: Path):
    wl = tmp_path / "watchlist.json"
    wl.write_text(json.dumps({"symbols": ["NSE:AHCL", "SCI", {"symbol": "BSE:TCS"}]}), encoding="utf-8")
    assert load_watchlist(wl) == ["NSE:AHCL", "NSE:SCI", "BSE:TCS"]


def test_checkpoint_save_resume_and_clear(tmp_path: Path):
    cp = RunCheckpoint("NSE:AHCL / 2026-12-22", base_dir=tmp_path)
    cp.save_step("snapshot", {"price": 26.35})
    cp.save_step("oracle", {"confidence": 0.72})

    reloaded = RunCheckpoint("NSE:AHCL / 2026-12-22", base_dir=tmp_path)
    assert reloaded.completed_steps() == ["snapshot", "oracle"]
    assert reloaded.has_step("oracle")
    assert reloaded.get_step("snapshot") == {"price": 26.35}
    assert reloaded.get_step("missing", "fallback") == "fallback"

    reloaded.clear()
    assert reloaded.completed_steps() == []
    assert not reloaded.path.exists()


def test_trading_chart_benchmark_and_markers():
    bars = [
        {"time": f"2026-12-{d:02d}", "open": 100 + d, "high": 102 + d, "low": 99 + d, "close": 101 + d, "volume": 1000}
        for d in range(1, 10)
    ]
    bm = [
        {"time": f"2026-12-{d:02d}", "open": 24000 + d * 10, "high": 24050 + d * 10, "low": 23950 + d * 10, "close": 24020 + d * 10, "volume": 0}
        for d in range(1, 10)
    ]
    markers = [{"time": "2026-12-05", "position": "aboveBar", "color": "#f59e0b", "shape": "arrowDown", "text": "R1 Test", "note": "Tested resistance zone"}]
    res = trading_chart(
        "NSE:AHCL",
        "2026-12-22",
        series_by_tf={"1Y": bars},
        benchmark={"label": "NIFTY 50", "symbol": "^NSEI", "series_by_tf": {"1Y": bm}},
        markers=markers,
        fmt="html",
    )
    assert res["data"]["benchmark"]["label"] == "NIFTY 50"
    assert len(res["data"]["benchmark"]["series"]["1Y"]) == 9
    assert "vs NIFTY" in res["html"]
    assert "events-bar" in res["html"]
    with pytest.raises(ValueError):
        trading_chart("NSE:AHCL", "2026-12-22", series_by_tf={"1Y": bars}, fmt="png")
