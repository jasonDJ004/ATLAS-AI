"""Synthetic daily files and Google APIs only."""

import asyncio
from datetime import date, timedelta
from unittest.mock import Mock

import pytest

pytest.importorskip("mcp")
from engine import chart, market_data as market, google_setup, mcp_server

DAY = date(2025, 1, 2)
FILE = b"""SYMBOL, SERIES, DATE1, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, CLOSE_PRICE, TTL_TRD_QNTY
TEST, EQ, 02-Jan-2025, 110, 115, 101, 112, 201
TEST, BE, 02-Jan-2025, 110, 115, 101, 112, 201
"""


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.sqlite"
    market.initialize(path)
    market.initialize(path)
    return path


def test_idempotent_and_provenance(db):
    assert market.ingest(db, DAY, FILE, "archive") == 1
    assert market.ingest(db, DAY, FILE, "archive") == 0
    assert market.status(db)["sessions"] == 1
    assert market.history(db, "NSE:TEST") == [
        dict(
            date="2025-01-02",
            open=110,
            high=115,
            low=101,
            close=112,
            volume=201,
            source="archive",
        )
    ]
    with pytest.raises(ValueError):
        market.ingest(db, DAY, FILE.replace(b"112", b"113"), "archive")
    assert (
        market.ingest(
            db, DAY, FILE.replace(b"112", b"113"), market.OFFICIAL + "test.csv"
        )
        == 1
    )
    assert market.history(db, "NSE:TEST")[0]["close"] == 113


@pytest.mark.parametrize("bad", [b"NaN", b"-1", b"0", b"inf", b""])
def test_atomic_validation(db, bad):
    with pytest.raises(ValueError):
        market.ingest(
            db,
            DAY,
            FILE + FILE.splitlines()[1].replace(b"TEST", b"NEW").replace(b"112", bad),
            "test",
        )
    assert market.status(db)["rows"] == 0


def test_dates_and_duplicates(db):
    with pytest.raises(market.SessionMismatch):
        market.ingest(db, DAY + timedelta(days=1), FILE, "test")
    with pytest.raises(ValueError):
        market.ingest(db, DAY, FILE + FILE.splitlines()[1], "test")
    assert market.history(db, "NSE:TEST") == []


def test_archive_sync(db, monkeypatch):
    monkeypatch.setattr(
        market,
        "archive_files",
        lambda *_: {DAY: "archive", DAY + timedelta(days=1): "duplicate"},
    )
    monkeypatch.setattr(market, "_download", lambda *_: (FILE, None))
    result = market.sync(db, 3, "archive")
    assert result["imported"] == 1 and result["repeated"] == ["2025-01-03"]
    assert market.sync(db, 3, "archive")["imported"] == 0


def test_nse_denied(db, monkeypatch):
    mock = Mock(return_value=(None, "HTTP 403"))
    monkeypatch.setattr(market, "_download", mock)
    result = market.sync(db, 3, "nse")
    assert mock.call_count == 1 and result["rows"] == 0 and result["issues"]


def test_agent_reads_history(db):
    market.ingest(db, DAY, FILE, "archive")

    async def run():
        bindings = {"charts": {"database": str(db)}}
        mcp_server.accounts.set(bindings)
        result = await mcp_server.stored_prices("NSE:TEST", 1)
        assert result["observations"][0]["close"] == 112
        data = await chart.chart_data(
            bindings, "NSE:TEST", [], "MAX", False, None, None, None
        )
        assert data["series"][0]["points"] == [("2025-01-02", 112)]
        assert not data["series"][0]["mark"]
        assert str(db) not in str(data)

    asyncio.run(run())


def test_private_sheet_setup(tmp_path, monkeypatch):
    from google_auth_oauthlib.flow import InstalledAppFlow

    monkeypatch.delenv("ATLAS_GOOGLE_SHEET_ID", raising=False)
    monkeypatch.setattr(google_setup, "LOCAL", tmp_path / "private" / "google.json")
    flow = Mock()
    flow.run_local_server.return_value.token = "demo"
    flow.run_local_server.return_value.to_json.return_value = '{"refresh_token":"demo"}'
    monkeypatch.setattr(
        InstalledAppFlow, "from_client_secrets_file", Mock(return_value=flow)
    )
    post = Mock()
    post.return_value.json.return_value = {"spreadsheetId": "demo"}
    monkeypatch.setattr(google_setup.httpx, "post", post)
    google_setup.create(tmp_path / "client.json", ["NSE:TEST"])
    rows = post.call_args.kwargs["json"]["sheets"][0]["data"][0]["rowData"]
    assert (
        rows[1]["values"][1]["userEnteredValue"]["formulaValue"]
        == '=GOOGLEFINANCE(A2,"price")'
    )
    assert google_setup.binding()["spreadsheet_id"] == "demo"
    with pytest.raises(ValueError):
        google_setup.create(tmp_path / "client.json", ["NSE:TEST"])
    assert post.call_count == 1
