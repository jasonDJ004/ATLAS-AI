"""Synthetic ORACLE checks only."""

from datetime import date
import pandas as pd
import pytest
from engine.technical_analysis import technical
from engine.fundamentals import fundamentals
from engine.research import windows, index_close


def test_technical():
    bars = pd.DataFrame(
        {
            "close": range(2, 212),
            "high": range(3, 213),
            "low": range(1, 211),
            "volume": 100,
        }
    )
    x = technical(bars, pd.Series(10.0, index=bars.index))
    assert x["rsi14"] == 100 and x["atr14"] == 2 and x["trend"] == "up"
    assert x["relative20"] == pytest.approx(211 / 191 - 1)
    assert x["sma200"] == 111.5 and x["resistance"] == 211
    assert technical(bars.iloc[:5])["macd"] is None
    with pytest.raises(ValueError):
        technical(bars.iloc[::-1])


def test_statement():
    rows = {
        2022: dict(revenue=100),
        2023: dict(eps=5),
        2024: dict(eps=6, profit=10, revenue=121, capex=4, ocf=9, gnpa=0.01),
    }
    x = fundamentals(rows, 60)
    assert x["revenue_cagr"] == pytest.approx(0.1) and x["fcf"] == 5
    assert x["peg"] == pytest.approx(0.5) and x["roe"] is None
    bank = fundamentals(rows, 60, True)
    assert "fcf" not in bank and bank["gnpa"] == 0.01


def test_event_windows():
    item = dict(
        event="test",
        disclosed="2024-01-01T00:00Z",
        date="2024-01-10T00:00Z",
        source="https://example.org",
        stocks=["TEST"],
        impact="neutral",
        short="none",
        long="none",
        severity="low",
        confidence="low",
        mechanism="none",
        scope="market",
    )
    result = windows([item], "2024-01-03T00:00Z")
    assert not result["24h"] and result["7d"] == result["upcoming30d"] == [item]
    assert not windows([item], "2023-12-31T00:00Z")["upcoming30d"]
    with pytest.raises(ValueError):
        windows([dict(item, institutional=True)], "2024-01-03T00:00Z")


def test_index_file(tmp_path):
    p = tmp_path / "ind_close_all_01012024.csv"
    p.write_text("Index Name,Index Date,Closing Index Value\nTEST,01-01-2024,100")
    assert index_close(date(2024, 1, 1), "TEST", tmp_path)["close"] == 100
    with pytest.raises(ValueError):
        index_close(date(2024, 1, 1), "OTHER", tmp_path)
