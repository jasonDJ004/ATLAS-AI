"""Synthetic, offline market chart integration tests."""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

pytest.importorskip("mcp")
import httpx
from mcp.server.fastmcp.exceptions import ToolError
from engine import chart, mcp_server
from engine.data_provider import now


def fixture(tmp_path):
    path = tmp_path / "daily.csv"
    path.write_text("date,close\n2024-02-02,120\n2024-02-01,100\n")
    return {"charts": {"series": {"NSE:TEST": {"currency": "INR", "csv": str(path)}}}}


@pytest.mark.parametrize("period", chart.RANGES)
def test_range_and_comparison(tmp_path, period):
    result = asyncio.run(
        chart.chart_data(
            fixture(tmp_path),
            "NSE:TEST",
            ["NSE:SECTOR", "NSE:TEST"],
            period,
            False,
            None,
            None,
            None,
        )
    )
    stock, sector = result["series"]
    assert result["period"] == period and stock["points"] == [
        ("2024-02-01", 100),
        ("2024-02-02", 120),
    ]
    assert not sector["points"] and result["warnings"]


def test_marks_only(tmp_path):
    bindings = fixture(tmp_path)
    bindings["google_finance"] = {"sheets_key": "private"}
    fake = AsyncMock(
        return_value={
            "quotes": {
                "NSE:TEST": {
                    "price": 95,
                    "currency": "INR",
                    "verified": False,
                    "timestamp": None,
                }
            }
        }
    )
    data = asyncio.run(
        chart.chart_data(bindings, "NSE:TEST", [], "1M", True, fake, None, None)
    )
    fake.assert_awaited_once_with(["NSE:TEST"])
    assert data["series"][0]["mark"]["price"] == 95
    assert (
        not data["series"][0]["points"]
        and "private" not in str(data)
        and str(tmp_path) not in str(data)
    )


def test_no_mixed_currency(tmp_path):
    bindings = fixture(tmp_path)
    bindings["google_finance"] = {"configured": True}
    fake = AsyncMock(
        return_value={"quotes": {"NSE:TEST": {"price": 95, "currency": "USD"}}}
    )
    data = asyncio.run(
        chart.chart_data(bindings, "NSE:TEST", [], "MAX", False, fake, None, None)
    )
    assert not data["series"][0]["mark"]
    assert "NSE:TEST currency mismatch" in data["warnings"]


def test_daily_pages():
    spans = []

    async def history(account, token, start, end):
        spans.append((start, end))
        return {"result": {"candles": [[start.isoformat(), 1, 2, 1, 1.5, 10]]}}

    today = now().date()
    rows = asyncio.run(
        chart._candles(
            history,
            "broker",
            {
                "start": (today - timedelta(days=2100)).isoformat(),
                "instrument_token": 1,
            },
        )
    )
    assert len(rows) == 2 and spans[1][0] == spans[0][1] + timedelta(days=1)
    assert spans[-1][1] == today and rows[0][1] == 1.5


@pytest.mark.parametrize("value", ["-1", "NaN", "0", "inf"])
def test_bad_price(tmp_path, value):
    path = tmp_path / "bad.csv"
    path.write_text("date,close\n2020-01-01," + value)
    with pytest.raises(ValueError):
        chart._csv(path)


def test_no_client_paths():
    with pytest.raises(ToolError):
        asyncio.run(
            chart.chart_data({}, "../../private", [], "MAX", False, None, None, None)
        )


def test_site(tmp_path):
    import hashlib

    token = "demo" * 12
    gateway = mcp_server.AccountGateway(
        mcp_server.server.streamable_http_app(),
        {hashlib.sha256(token.encode()).hexdigest(): fixture(tmp_path)},
    )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gateway), base_url="http://127.0.0.1:8765"
        ) as http:
            shell = await http.get("/charts")
            assert shell.status_code == 200 and str(tmp_path) not in shell.text
            assert (await http.post("/charts/data", json={})).status_code == 401
            http.headers["Authorization"] = "Bearer " + token
            assert (
                await http.post("/charts/data", json={"path": "private"})
            ).status_code == 400
            data = await http.post("/charts/data", json={"symbol": "NSE:TEST"})
            assert data.json()["series"][0]["points"][-1] == ["2024-02-02", 120]
            assert data.headers["cache-control"] == "no-store"

    asyncio.run(run())
