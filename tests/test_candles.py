"""Synthetic, offline chart tests."""

import numpy as np
import pandas as pd
import pytest
from engine import candles
from engine.demo import candle_demo
from engine.technical_analysis import technical, _wilder


@pytest.fixture
def bars(tmp_path, monkeypatch):
    monkeypatch.setattr(candles, "ROOT", tmp_path)
    close = 100 + np.sin(np.arange(240))
    return pd.DataFrame(
        dict(open=100, high=102, low=98, close=close, volume=501),
        index=pd.bdate_range("2024-01-01", periods=240),
    )


def test_history_before_crop(bars):
    original = bars.copy()
    data = candles.prepare(bars, "1D")
    delta = bars.close.diff()
    up = _wilder(delta.clip(lower=0))
    down = _wilder((-delta).clip(lower=0))
    assert data.rsi.iloc[-1] == pytest.approx(100 * up / (up + down))
    assert data.rsi.iloc[:14].isna().all()
    result = candles.candles(
        "BSE:123456", bars, count=25, source="fixture", synthetic=True
    )
    assert result["bars"] == 25
    stats = technical(bars)
    for k in ("sma20", "sma50", "sma200"):
        assert result["latest"][k] == pytest.approx(stats[k])
    assert result["latest"]["rsi"] == pytest.approx(stats["rsi14"])
    pd.testing.assert_frame_equal(original, bars)


def test_cache(bars, monkeypatch):
    demo = candle_demo()
    content = demo["chart"].read_text(encoding="utf-8")
    assert demo["format"] == "html"
    assert demo["interactive_2d"] is True
    assert "LightweightCharts" in content
    assert "Synthetic" in demo["brief"]
    monkeypatch.setattr(
        candles, "_draw", lambda *args: pytest.fail("unexpected rendering")
    )
    assert candle_demo() == demo


def test_intraday_html_and_blocked_static(bars):
    short = bars.iloc[:6].copy()
    short.index = pd.date_range("2025-01-02 03:45", periods=6, freq="5min", tz="UTC")
    result = candles.candles(
        "NSE:TEST", short, interval="5m", fmt="html", source="fixture", synthetic=True
    )
    assert result["chart"].suffix == ".html"
    assert "LightweightCharts" in result["chart"].read_text(encoding="utf-8")
    assert "09:40 IST" in result["brief"]
    assert result["latest"]["rsi"] is None
    for blocked in ("png", "pdf", "svg", "jpg"):
        with pytest.raises(ValueError):
            candles.candles(
                "NSE:TEST", short, interval="5m", fmt=blocked, source="fixture", synthetic=True
            )
    with pytest.raises(ValueError):
        candles.prepare(short, "15m")


@pytest.mark.parametrize(
    "column,value",
    [
        ("volume", -1),
        ("open", 200),
        ("close", np.nan),
        ("high", 95),
        ("low", 101),
        ("low", 0),
    ],
)
def test_bad_values(bars, column, value):
    bars.loc[bars.index[0], column] = value
    with pytest.raises(ValueError):
        candles.prepare(bars, "1D")


def test_invalid_history(bars):
    for data in (
        bars.iloc[::-1],
        bars.drop(columns="volume"),
        bars.iloc[[0, 0]],
        bars[:1],
    ):
        with pytest.raises(ValueError):
            candles.prepare(data, "1D")
    for kwargs in (dict(fmt="../pdf"), dict(count=301), dict(interval="tick")):
        with pytest.raises(ValueError):
            candles.candles("NSE:DEMO", bars, source="fixture", **kwargs)


@pytest.mark.parametrize(
    "close,label",
    [
        (103, "Closed above resistance"),
        (97, "Closed below support"),
        (98, "At support"),
        (102, "At resistance"),
        (100, "Inside range"),
    ],
)
def test_levels_exclude_current_and_expired_bars(bars, close, label):
    from engine.technical_analysis import level_brief

    data = bars.tail(22).copy()
    for idx in (data.index[0], data.index[-1]):
        data.loc[idx, ["low", "high"]] = [80, 120]
    data.loc[data.index[-1], "close"] = close
    result = technical(data)
    assert (result["support"], result["resistance"]) == (98, 102)
    assert label in level_brief(close, result["support"], result["resistance"])


def test_levels_survive_crop(bars):
    data = bars.tail(21).copy()
    data.loc[data.index[0], ["low", "high"]] = [81, 115]
    view = candles.candles("NSE:DEMO", data, source="fixture", count=5, synthetic=True)
    assert view["latest"]["support"] == 81 and view["latest"]["resistance"] == 115
    assert "Support ₹81.00" in view["brief"] and "Resistance ₹115.00" in view["brief"]


def test_levels_need_prior_history(bars):
    view = candles.candles("NSE:DEMO", bars.tail(20), source="fixture", synthetic=True)
    assert view["latest"]["support"] is None and view["latest"]["resistance"] is None
    assert "unavailable" in view["brief"]
