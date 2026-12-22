"""Offline MCP integration tests with synthetic credentials and observations."""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP

from engine import broker_mcp as bridge, mcp_server as atlas
from engine.data_provider import now


def example():
    return json.loads(
        Path("docs/intelligence.md").read_text().split("```json")[1].split("```")[0]
    )


def test_stdio():
    async def run():
        config = StdioServerParameters(
            command=sys.executable, args=["-m", "engine.mcp_server", "--kite-login"]
        )
        async with stdio_client(config) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            assert len(tools) == 13
            tool = next(t for t in tools if t.name == "market_chart")
            resource = (await client.list_resources()).resources[0]
            assert str(resource.uri) == tool.meta["ui"]["resourceUri"]
            html = (await client.read_resource(resource.uri)).contents[0]
            assert (
                html.mimeType == "text/html;profile=mcp-app"
                and "ui/initialize" in html.text
            )
            chart = await client.call_tool("market_chart", {"symbol": "NASDAQ:DEMO"})
            assert chart.meta["atlasChart"]["series"][0]["points"] == []
            assert {t.name for t in tools if not t.annotations.readOnlyHint} == {
                "google_stock_lookup"
            }
            assert (
                await client.call_tool(
                    "google_watchlist", {"instruments": ["NASDAQ:GOOG"]}
                )
            ).isError
            assert (await client.call_tool("list_brokers", {})).structuredContent[
                "accounts"
            ] == ["kite"]
            report = await client.call_tool(
                "stock_research", {"snapshot": example(), "symbols": ["NSE:DEMO1"]}
            )
            assert not report.isError, report.content
            assert (
                report.structuredContent["stocks"]["NSE:DEMO1"]["periods"]["1"]["stock"]
                == 0.02
            )
            assert (
                await client.call_tool(
                    "account_snapshot", dict(account="kite", section="place_order")
                )
            ).isError

    asyncio.run(run())


def test_http_isolation(monkeypatch):
    tokens = ["a" * 40, "b" * 40]
    users = {
        hashlib.sha256(key.encode()).hexdigest(): {
            "personal": {"token": "private" + key, "balance": i},
            "google_finance": {"spreadsheet_id": str(i), "sheets_key": "private" + key},
        }
        for i, key in enumerate(tokens)
    }

    async def fake(config, operation, **kwargs):
        if operation == "funds":
            raise RuntimeError(config["token"])
        return {"data": [{"quantity": config["balance"], "user_id": "secret"}]}

    monkeypatch.setattr(atlas, "fetch", fake)
    monkeypatch.setattr(
        atlas.google_finance,
        "quotes",
        lambda config, *a, **kw: {"selected": config["spreadsheet_id"]},
    )
    app = atlas.server.streamable_http_app()

    async def run():
        gateway = atlas.AccountGateway(app, users)
        async with app.router.lifespan_context(app):

            async def call(key):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=gateway),
                    headers={"Authorization": "Bearer " + key},
                ) as http:
                    url = "http://127.0.0.1:8765/mcp"
                    if not key:
                        return (await http.post(url)).status_code
                    async with streamable_http_client(url, http_client=http) as (
                        r,
                        w,
                        _,
                    ), ClientSession(r, w) as client:
                        await client.initialize()
                        watchlist = await client.call_tool(
                            "google_watchlist", {"instruments": ["NYSE:IBM"]}
                        )
                        assert watchlist.structuredContent == {
                            "selected": str(tokens.index(key))
                        }
                        result = await client.call_tool(
                            "account_snapshot",
                            dict(account="personal", section="holdings"),
                        )
                        assert "secret" not in str(result)
                        error = await client.call_tool(
                            "account_snapshot",
                            dict(account="personal", section="funds"),
                        )
                        assert error.isError and "private" not in str(error)
                        assert not result.isError, result.content
                        return result.structuredContent["result"]["data"][0]["quantity"]

            assert await asyncio.gather(call(""), call(tokens[0]), call(tokens[1])) == [
                401,
                0,
                1,
            ]

    asyncio.run(run())


def test_upstream(monkeypatch):
    fake = FastMCP("synthetic", stateless_http=True, json_response=True)

    @fake.tool()
    def market(mode: str, instruments: list[str]) -> dict:
        assert mode == "quote"
        return {
            "data": {
                instruments[0]: {"last_price": 101, "timestamp": now().isoformat()},
                instruments[1]: {"last_price": 55, "timestamp": "2020-05-01 10:00:00"},
            }
        }

    @fake.tool()
    def portfolio(mode: str, type: str, limit: int) -> dict:
        return {"data": [{"quantity": 2}], "pagination": {"has_more": False}}

    app = fake.streamable_http_app()
    original = httpx.AsyncClient

    def local(**kwargs):
        return original(**kwargs, transport=httpx.ASGITransport(app=app))

    monkeypatch.setattr(httpx, "AsyncClient", local)

    async def run():
        async with app.router.lifespan_context(app):
            atlas.accounts.set(
                {"demo": {"url": "https://127.0.0.1:8765/mcp", "token": "synthetic"}}
            )
            result = await atlas.live_quotes("demo", ["NSE:A", "NSE:B", "BSE:C"])
            assert result["quotes"]["NSE:A"]["verified"]
            assert not result["quotes"]["NSE:B"]["verified"]
            assert result["missing"] == ["BSE:C"]
            assert (await atlas.account_snapshot("demo", "holdings"))["result"]["data"][
                0
            ]["quantity"] == 2

    asyncio.run(run())


def test_api(monkeypatch):
    original = httpx.AsyncClient

    def handle(request):
        assert (
            request.method == "GET"
            and request.headers["authorization"] == "token demo:synthetic"
        )
        assert request.url.path == "/quote" and request.url.params.get_list("i") == [
            "NSE:A",
            "NSE:B",
        ]
        return httpx.Response(200, json={"data": {}})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(handle), **kw),
    )
    assert (
        asyncio.run(
            bridge.kite_connect(
                {"api_key": "demo", "access_token": "synthetic"},
                "quotes",
                {"instruments": ["NSE:A", "NSE:B"]},
            )
        )
        == {}
    )
    assert bridge.select_tool({"get-holdings"}, "holdings", {}) == ("get-holdings", {})
    with pytest.raises(KeyError):
        bridge.select_tool({"place_order"}, "place_order", {})


def test_desktop_callback():
    async def run():
        login = bridge.DesktopLogin()
        async with login.authorization() as auth:
            port = login.port
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(
                b"GET /callback?code=demo&state=test HTTP/1.1\r\nHost: localhost\r\n\r\n"
            )
            await writer.drain()
            assert b"200 OK" in await reader.read()
            writer.close()
            assert await auth.context.callback_handler() == ("demo", "test")
        async with login.authorization():
            assert login.port == port

    asyncio.run(run())


def test_refresh_fails_closed(monkeypatch):
    async def fake(config, operation, **args):
        assert args == {"instruments": ["NSE:DEMO1"]}
        return {}

    monkeypatch.setattr(atlas, "fetch", fake)

    async def run():
        data = example()
        from engine.data_provider import settings

        data["stocks"][0].update(
            complete=True,
            critical=False,
            components=dict.fromkeys(settings["opportunity"], 60),
            quote=dict(
                price=10, timestamp=now().isoformat(), verified=True, source="synthetic"
            ),
        )
        atlas.accounts.set({"kite": {"token": "demo"}})
        result = await atlas.stock_research(data, quote_account="kite")
        assert not result["stocks"] and "quote" in result["excluded"][0]["reason"]

    asyncio.run(run())
