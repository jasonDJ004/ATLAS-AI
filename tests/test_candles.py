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
    assert demo["chart"].read_bytes().startswith(b"\x89PNG")
    assert "Synthetic" in demo["brief"]
    monkeypatch.setattr(
        candles, "_draw", lambda *args: pytest.fail("unexpected rendering")
    )
    assert candle_demo() == demo


def test_intraday_pdf(bars):
    short = bars.iloc[:6].copy()
    short.index = pd.date_range("2025-01-02 03:45", periods=6, freq="5min", tz="UTC")
    result = candles.candles(
        "NSE:TEST", short, interval="5m", fmt="pdf", source="fixture", synthetic=True
    )
    assert result["chart"].read_bytes().startswith(b"%PDF")
    assert "09:40 IST" in result["brief"]
    assert result["latest"]["rsi"] is None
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
