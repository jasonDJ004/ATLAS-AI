"""Shared desktop MCP and authenticated HTTP entry points for the daily brief."""

import asyncio
from pathlib import Path
import json
import sqlite3

from mcp import types
from mcp.server.fastmcp.exceptions import ToolError
from starlette.responses import HTMLResponse, JSONResponse

from . import daily

URI = "ui://atlas/daily.html"


def register(server, accounts, live_quotes):
    async def load(
        symbols=None,
        include_portfolio=True,
        move_pct=None,
        volume_multiple=None,
        limit=5,
        quote_account=None,
    ):
        config = accounts.get()
        if type(include_portfolio) is not bool:
            raise ToolError("Invalid portfolio setting")
        try:
            data = await asyncio.to_thread(
                daily.brief,
                config.get("charts", {}).get("database"),
                config.get("daily", {}),
                symbols=symbols,
                include_portfolio=include_portfolio,
                move_pct=move_pct,
                volume_multiple=volume_multiple,
                limit=limit,
            )
            if quote_account and data["portfolio"]:
                symbols = list(data["portfolio"]["holdings"])
                try:
                    prices = await live_quotes(quote_account, symbols)
                    data["broker"] = daily.broker_values(
                        data["portfolio"], prices["quotes"]
                    )
                    if data["broker"]["missing"]:
                        data["warnings"].append(
                            "Broker total withheld. Missing or stale quotes for "
                            + ", ".join(data["broker"]["missing"])
                        )
                except ToolError:
                    data["warnings"].append(
                        "Broker read failed. Only stored marks available."
                    )
            return data
        except (
            TypeError,
            ValueError,
            KeyError,
            AttributeError,
            OverflowError,
            OSError,
            sqlite3.Error,
        ):
            raise ToolError(
                "Check symbols, positive alert limits, local database and daily settings."
            ) from None

    @server.resource(
        URI,
        mime_type="text/html;profile=mcp-app",
        meta={
            "ui": {
                "prefersBorder": True,
                "csp": {"connectDomains": [], "resourceDomains": []},
            }
        },
    )
    def daily_view() -> str:
        """Portfolio, watchlist and market moves from the latest stored session."""
        return Path(__file__).with_name("daily.html").read_text(encoding="utf8")

    @server.tool(
        annotations=types.ToolAnnotations(
            readOnlyHint=True, destructiveHint=False, openWorldHint=True
        ),
        meta={"ui": {"resourceUri": URI}, "openai/outputTemplate": URI},
    )
    async def daily_brief(
        symbols: list[str] | None = None,
        include_portfolio: bool = True,
        move_pct: float | None = None,
        volume_multiple: float | None = None,
        limit: int = 5,
        quote_account: str | None = None,
    ) -> types.CallToolResult:
        """Private portfolio P&L, concentration, shocks, watchlist alerts, calendar and movers. Includes local holdings by default. Set include_portfolio=false for market-only requests. Uses stored NSE prices. Only supply quote_account on explicit request to also send held symbols to that authorized broker for current marks."""
        data = await load(
            symbols, include_portfolio, move_pct, volume_multiple, limit, quote_account
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=daily.describe(data))],
            _meta={"daily": data},
        )

    @server.custom_route("/daily", methods=["GET"])
    async def page(request):
        return HTMLResponse(
            daily_view(),
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            },
        )

    @server.custom_route("/daily/data", methods=["POST"])
    async def web_data(request):
        try:
            raw = bytearray()
            async for chunk in request.stream():
                raw.extend(chunk)
                if len(raw) > 8192:
                    return JSONResponse({"error": "Too large"}, 413)
            args = json.loads(raw)
            data = await load(**args)
            return JSONResponse(data, headers={"Cache-Control": "no-store"})
        except (TypeError, ValueError, ToolError):
            return JSONResponse(
                {"error": "Check daily settings and requested symbols."}, 400
            )
