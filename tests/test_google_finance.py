"""Sheets API fixtures. No credentials or network required."""

import json

import pytest

httpx = pytest.importorskip("httpx")
from engine import google_finance as gf

PUBLIC = {"spreadsheet_id": "sheet_1", "sheets_key": "private-key"}
DYNAMIC = {
    "spreadsheet_id": "sheet_2",
    "service_account_file": "unused",
    "allow_temporary_tabs": True,
}
SYMBOL = "NASDAQ:GOOG"


def grid(*rows):
    def cell(x):
        if x is None:
            return {"effectiveValue": {"errorValue": {"type": "N_A"}}}
        return {
            "effectiveValue": {
                "stringValue" if isinstance(x, str) else "numberValue": x
            }
        }

    return {
        "properties": {"timeZone": "Asia/Kolkata"},
        "sheets": [
            {
                "data": [
                    {"rowData": [{"values": [cell(v) for v in row]} for row in rows]}
                ]
            }
        ],
    }


@pytest.fixture
def transport(monkeypatch):
    requests = []
    replies = []
    original = httpx.Client

    def handler(request):
        requests.append(request)
        status, body = replies.pop(0)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: original(**kw, transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(gf.time, "sleep", lambda _: None)
    return requests, replies


def test_public_watchlist(transport):
    requests, replies = transport
    replies.append(
        (
            200,
            grid(
                [SYMBOL, 110, "USD", 45658.5, 20, 100],
                ["NSE:INFY", None, "INR"],
                ["NYSE:IBM", 120, "USD"],
            ),
        )
    )
    report = gf.quotes(PUBLIC, [SYMBOL, "NSE:INFY", SYMBOL])
    assert report["missing"] == ["NSE:INFY"]
    assert report["quotes"] == {
        SYMBOL: dict(
            price=110,
            currency="USD",
            timestamp="2025-01-01T12:00:00+05:30",
            delay_minutes=20,
            previous_close=100,
            change_pct=10.0,
            verified=False,
        )
    }
    [request] = requests
    assert request.method == "GET" and request.url.host == "sheets.googleapis.com"
    assert request.headers["X-Goog-Api-Key"] == PUBLIC["sheets_key"]
    assert PUBLIC["sheets_key"] not in str(request.url)
    assert request.url.params["ranges"] == "'ATLAS'!A2:F1000"


def test_unknown_trade_time():
    report = gf._parse(grid([SYMBOL, 10, "USD", None, None, 0]), [SYMBOL])
    quote = report["quotes"][SYMBOL]
    assert quote["timestamp"] is quote["delay_minutes"] is quote["change_pct"] is None


@pytest.mark.parametrize(
    "symbols", [[], [SYMBOL] * 26, ["AAPL"], ['NSE:X")'], ["NSE:INFY\n"], ["NASDAQ:=X"]]
)
def test_reject_invalid_before_network(symbols):
    with pytest.raises(gf.FinanceError, match="exchange-qualified"):
        gf.quotes(PUBLIC, symbols)


def test_duplicates_rejected():
    with pytest.raises(gf.FinanceError, match="Duplicate"):
        gf._parse(grid([SYMBOL], [SYMBOL]), [SYMBOL])


def test_error_redaction(transport):
    _, replies = transport
    replies.append((403, {"error": "private-key"}))
    with pytest.raises(gf.FinanceError, match="lookup failed") as error:
        gf.quotes(PUBLIC, [SYMBOL])
    assert "private-key" not in str(error.value)


def test_public_cannot_write():
    with pytest.raises(gf.FinanceError, match="disabled"):
        gf.quotes(PUBLIC, [SYMBOL], on_demand=True)
    with pytest.raises(gf.FinanceError, match="service account"):
        gf.quotes(dict(PUBLIC, allow_temporary_tabs=True), [SYMBOL], on_demand=True)


@pytest.fixture
def dynamic(monkeypatch, transport):
    monkeypatch.setattr(
        gf, "_headers", lambda config, write: {"Authorization": "Bearer test"}
    )
    return transport


def test_retry_and_cleanup(dynamic):
    requests, replies = dynamic
    replies.extend(
        [
            (200, {}),
            (200, grid([SYMBOL, None])),
            (200, grid([SYMBOL, 90, "USD", 45658, 0, 100])),
            (200, {}),
        ]
    )
    assert (
        gf.quotes(DYNAMIC, [SYMBOL], on_demand=True)["quotes"][SYMBOL]["change_pct"]
        == -10.0
    )
    create, first, second, delete = requests
    add, update = json.loads(create.content)["requests"]
    tab = add["addSheet"]["properties"]
    assert first.url == second.url and tab["title"] in first.url.params["ranges"]
    cells = update["updateCells"]["rows"][0]["values"]
    assert cells[0]["userEnteredValue"] == {"stringValue": SYMBOL}
    assert cells[1]["userEnteredValue"] == {
        "formulaValue": '=GOOGLEFINANCE(A1,"price")'
    }
    assert json.loads(delete.content)["requests"] == [
        {"deleteSheet": {"sheetId": tab["sheetId"]}}
    ]


@pytest.mark.parametrize(
    "codes,count,message",
    [
        ([403], 1, "lookup failed"),
        ([200, 429, 200], 3, "lookup failed"),
        ([200, 429, 403], 3, "Cleanup failed"),
    ],
)
def test_batch_errors(dynamic, codes, count, message):
    requests, replies = dynamic
    replies.extend((code, {}) for code in codes)
    with pytest.raises(gf.FinanceError, match=message):
        gf.quotes(DYNAMIC, [SYMBOL], on_demand=True)
    assert len(requests) == count
    if count == 3:
        assert b"deleteSheet" in requests[-1].content
