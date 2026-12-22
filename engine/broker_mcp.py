"""Fixed read operations for operator-configured brokerage connections."""

import asyncio
import json
import webbrowser
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime
from urllib.parse import urlsplit, parse_qs
import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata

from .data_provider import IST, verified

KITE = "https://mcp.kite.trade/mcp"
DIRECTORY = {
    "Kite MCP": {
        "url": KITE,
        "source": "https://github.com/zerodha/kite-mcp-server",
        "support": "account, quotes, daily history",
    },
    "Upstox": {
        "source": "https://github.com/upstox/mcp-server-upstox-api",
        "support": "account via compatible MCP with existing authorization",
    },
    "Alpaca": {
        "source": "https://github.com/alpacahq/alpaca-mcp-server",
        "support": "separate MCP client connection only",
    },
    "LongPort": {
        "source": "https://github.com/longportapp/longport-mcp",
        "url": "https://mcp.longportapp.com",
        "support": "separate MCP client connection only",
    },
}


class Memory:
    """One desktop user per stdio process. Nothing persisted."""

    tokens = client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client):
        self.client = client


class DesktopLogin:
    def __init__(self):
        self.storage = Memory()
        self.port = 0
        self.lock = asyncio.Lock()

    @asynccontextmanager
    async def authorization(self):
        async with self.lock:
            future = asyncio.get_running_loop().create_future()

            async def callback(reader, writer):
                try:
                    request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
                    method, target, _ = (
                        request.split(b"\r\n")[0].decode("ascii").split()
                    )
                    uri = urlsplit(target)
                    args = parse_qs(uri.query)
                    if (
                        method == "GET"
                        and uri.path == "/callback"
                        and "state" in args
                        and not future.done()
                    ):
                        future.set_result((args.get("code", [""])[0], args["state"][0]))
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nCache-Control: no-store\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\nReturn to ATLAS to check login."
                    )
                    await writer.drain()
                except (
                    ValueError,
                    TimeoutError,
                    ConnectionError,
                    asyncio.IncompleteReadError,
                    asyncio.LimitOverrunError,
                ):
                    pass
                finally:
                    writer.close()

            async def redirect(url):
                if urlsplit(url).scheme != "https" or not await asyncio.to_thread(
                    webbrowser.open, url
                ):
                    raise RuntimeError("Desktop login unavailable")

            async def receive():
                return await asyncio.wait_for(future, 180)

            async with await asyncio.start_server(
                callback, "127.0.0.1", self.port
            ) as server:
                port = self.port = server.sockets[0].getsockname()[1]
                metadata = OAuthClientMetadata(
                    client_name="ATLAS research",
                    redirect_uris=[f"http://127.0.0.1:{port}/callback"],
                    token_endpoint_auth_method="none",
                )
                yield OAuthClientProvider(
                    KITE, metadata, self.storage, redirect, receive
                )


def select_tool(names, operation, args):
    if operation == "quotes":
        if "market" in names:
            return "market", dict(mode="quote", **args)
        choices = ["get_quotes"]
    elif operation == "historical_prices":
        if "market" in names:
            return "market", dict(mode="historical", **args)
        choices = ["get_historical_data"]
    else:
        mode = {"holdings": "holdings", "positions": "positions", "funds": "margins"}[
            operation
        ]
        if "portfolio" in names:
            payload = {"mode": mode}
            if mode != "margins":
                payload.update({"from": args["offset"], "limit": 100})
            if mode == "holdings":
                payload["type"] = "full"
            return "portfolio", payload
        if args.get("offset"):
            raise ValueError("No paging")
        choices = {
            "holdings": ["get_holdings", "get-holdings"],
            "positions": ["get_positions", "get-positions"],
            "funds": ["get_margins", "get-funds-margin"],
        }[operation]
        args = {}
    return next(name for name in choices if name in names), args


async def upstream(url, operation, args, *, auth=None, headers=None):
    async with httpx.AsyncClient(
        auth=auth, headers=headers, timeout=30, follow_redirects=False
    ) as client:
        async with streamable_http_client(url, http_client=client) as (
            reader,
            writer,
            _,
        ):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {t.name for t in tools.tools}
                while tools.nextCursor:
                    tools = await session.list_tools(cursor=tools.nextCursor)
                    names.update(t.name for t in tools.tools)
                name, payload = select_tool(names, operation, args)
                response = await session.call_tool(name, payload)
                if response.isError:
                    raise ValueError("Broker rejected read")
                if response.structuredContent is not None:
                    return response.structuredContent
                if len(response.content) != 1:
                    raise ValueError("Expected JSON")
                return json.loads(response.content[0].text)


async def kite_connect(config, operation, args, *, session=None):
    params = {}
    if operation == "quotes":
        path = "/quote"
        params = {"i": args["instruments"]}
    elif operation == "historical_prices":
        path = f'/instruments/historical/{int(args["instrument_token"])}/day'
        params = {"from": args["from_date"], "to": args["to_date"]}
    else:
        if args.get("offset"):
            raise ValueError("No paging")
        path = {
            "holdings": "/portfolio/holdings",
            "positions": "/portfolio/positions",
            "funds": "/user/margins",
        }[operation]
    headers = {
        "X-Kite-Version": "3",
        "Authorization": f'token {config["api_key"]}:{config["access_token"]}',
    }
    connection = httpx.AsyncClient(timeout=20) if session is None else nullcontext(session)
    async with connection as client:
        response = await client.get(
            "https://api.kite.trade" + path, params=params, headers=headers
        )
        response.raise_for_status()
        return response.json()["data"]


async def fetch(config, operation, **args):
    async with asyncio.timeout(240):
        if config.get("login"):
            async with config["login"].authorization() as auth:
                return await upstream(KITE, operation, args, auth=auth)
        if config.get("api_key") and config.get("access_token"):
            return await kite_connect(config, operation, args)
        url = config.get("url", KITE)
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Trusted HTTPS MCP endpoint required")
        if not config.get("token"):
            raise ValueError("No broker configured")
        return await upstream(
            url, operation, args, headers={"Authorization": "Bearer " + config["token"]}
        )


def normalize(data, instruments, source):
    payload = data.get("data", data)
    quotes = {}
    for symbol in instruments:
        row = payload.get(symbol)
        if not isinstance(row, dict):
            continue
        timestamp = row.get("timestamp")
        try:
            dt = datetime.fromisoformat(timestamp)
            if not dt.tzinfo:
                dt = dt.replace(tzinfo=IST)
            timestamp = dt.astimezone(IST).isoformat()
        except (TypeError, ValueError):
            timestamp = None
        quote = dict(
            price=row.get("last_price"),
            timestamp=timestamp,
            source=source,
            last_trade_time=row.get("last_trade_time"),
            verified=True,
        )
        quote["verified"] = verified(quote)
        quotes[symbol] = quote
    return dict(quotes=quotes, missing=[s for s in instruments if s not in quotes])
