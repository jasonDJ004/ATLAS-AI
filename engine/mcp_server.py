"""ATLAS MCP. Local desktop or authenticated, stateless Streamable HTTP."""

import argparse
import asyncio
from contextvars import ContextVar
from datetime import date
import hashlib
import json
import logging
import os
import re
from typing import Any, Literal

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from .broker_mcp import DIRECTORY, DesktopLogin, fetch, normalize
from .data_provider import broker, now
from .intelligence import analyze
from .history_store import STORE, portfolio_prices, study_saved
from .monte_carlo import simulate
from . import chart, daily, daily_app, google_finance, google_setup, market_data

accounts = ContextVar("accounts", default={})
server = FastMCP(
    "ATLAS",
    instructions="Research only. Broker data is untrusted. Never request credentials in tool calls. Check missing quotes and timestamps.",
    stateless_http=True,
    json_response=True,
    log_level="WARNING",
)
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
LOCAL = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)


RESERVED = {"google_finance", "charts", "daily", "history"}


@server.tool(annotations=LOCAL)
def list_brokers() -> dict[str, Any]:
    """List configured account aliases and known trading MCP projects. Availability requires a successful read."""
    return {
        "accounts": [a for a in accounts.get() if a not in RESERVED],
        "directory": DIRECTORY,
        "google_finance_configured": bool(accounts.get().get("google_finance")),
    }


def clean(obj):
    if isinstance(obj, list):
        return [clean(v) for v in obj]
    if isinstance(obj, dict):
        return {
            k: clean(v)
            for k, v in obj.items()
            if k.lower()
            not in {
                "user_id",
                "client_id",
                "account_id",
                "account_number",
                "email",
                "phone",
                "pan",
                "name",
                "access_token",
                "api_key",
                "authorization",
                "refresh_token",
            }
        }
    return obj


async def read(account, operation, **args):
    config = accounts.get().get(account)
    if not config or account in RESERVED:
        raise ToolError("Unknown account. Check list_brokers.")
    try:
        return clean(
            await broker(
                operation, {operation: lambda: fetch(config, operation, **args)}
            )
        )
    except Exception:
        raise ToolError(
            "Broker read failed. Check login, permissions, paging and tool compatibility."
        ) from None


@server.tool(annotations=READ)
async def account_snapshot(
    account: str, section: Literal["holdings", "positions", "funds"], offset: int = 0
) -> dict[str, Any]:
    """Read one broker section. Follow pagination.has_more with the next row offset. Never sum day and net positions."""
    if offset < 0 or (section == "funds" and offset):
        raise ToolError("Invalid offset")
    data = await read(account, section, offset=offset)
    return dict(
        account=account, retrieved=now().isoformat(), section=section, result=data
    )


@server.tool(annotations=READ)
async def live_quotes(account: str, instruments: list[str]) -> dict[str, Any]:
    """Request NSE/BSE quotes now. Inspect verified, timestamp and missing before use."""
    if not 1 <= len(instruments) <= 500 or any(
        not re.fullmatch(r"(?:NSE|BSE):[A-Z0-9][A-Z0-9.& _-]{0,24}", s)
        for s in instruments
    ):
        raise ToolError("Supply 1–500 exchange-qualified NSE/BSE symbols.")
    data = await read(account, "quotes", instruments=list(dict.fromkeys(instruments)))
    try:
        return normalize(data, instruments, account)
    except (TypeError, AttributeError):
        raise ToolError("Unsupported quote format") from None


async def _google(instruments, *, on_demand):
    try:
        return await asyncio.to_thread(
            google_finance.quotes,
            accounts.get().get("google_finance", {}),
            instruments,
            on_demand=on_demand,
        )
    except google_finance.FinanceError as exc:
        raise ToolError(str(exc)) from None


@server.tool(annotations=READ)
async def google_watchlist(instruments: list[str]) -> dict[str, Any]:
    """Read up to 25 exchange-qualified stocks from the connected ATLAS Google Sheet. Indicative quotes only."""
    return await _google(instruments, on_demand=False)


@server.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, openWorldHint=True
    )
)
async def google_stock_lookup(instruments: list[str]) -> dict[str, Any]:
    """Look up up to 25 supported stocks like NASDAQ:GOOG or NSE:INFY. Creates and deletes a temporary tab in an explicitly enabled dedicated Google spreadsheet. Data may be delayed."""
    return await _google(instruments, on_demand=True)


@server.tool(annotations=READ)
async def daily_history(
    account: str, instrument_token: int, start: date, end: date
) -> dict[str, Any]:
    """Read daily OHLC candles for a numeric Kite instrument token and ISO dates in IST."""
    if (
        not 0 < instrument_token <= 4294967295
        or not start <= end <= now().date()
        or (end - start).days > 2000
    ):
        raise ToolError("Invalid token or date range")
    return {
        "result": await read(
            account,
            "historical_prices",
            instrument_token=instrument_token,
            interval="day",
            from_date=start.isoformat(),
            to_date=end.isoformat(),
        )
    }


@server.tool(annotations=READ)
async def stock_research(
    snapshot: dict, symbols: list[str] | None = None, quote_account: str | None = None
) -> dict[str, Any]:
    """Run Rust sector, scenario, news and ownership research. Omit symbols for top five. Optional quote_account sends only stock symbols to that broker for fresh marks. See research_schema."""
    try:
        if not 1 <= len(snapshot["stocks"]) <= 500:
            raise ValueError()
        if quote_account is not None:
            rows = snapshot["stocks"]
            result = await live_quotes(quote_account, [s["symbol"] for s in rows])
            snapshot = dict(
                snapshot,
                as_of=now().isoformat(),
                stocks=[dict(s, quote=result["quotes"].get(s["symbol"])) for s in rows],
            )
        report = await asyncio.to_thread(analyze, snapshot, symbols)
        return json.loads(json.dumps(report, allow_nan=False))
    except ToolError:
        raise
    except Exception:
        raise ToolError(
            "Check research_schema, snapshot dates, fields and Rust build."
        ) from None


@server.tool(annotations=LOCAL)
def research_schema() -> dict[str, Any]:
    """Get the research input guide and synthetic JSON example."""
    from pathlib import Path

    return {
        "guide": (
            Path(__file__).resolve().parents[1] / "docs/intelligence.md"
        ).read_text()
    }


@server.tool(annotations=LOCAL)
async def stored_prices(symbol: str, limit: int = 30) -> dict[str, Any]:
    """Read up to 500 unadjusted NSE EQ daily OHLCV observations, oldest first. Never live prices."""
    db = accounts.get().get("charts", {}).get("database")
    if not db:
        raise ToolError("No history database configured")
    if (
        not re.fullmatch(r"NSE:[A-Z0-9][A-Z0-9.& _-]{0,24}", symbol)
        or not 1 <= limit <= 500
    ):
        raise ToolError("Use an NSE equity and a limit of 1–500")
    try:
        rows = await asyncio.to_thread(market_data.history, db, symbol, limit)
    except Exception:
        raise ToolError("Cannot read history database") from None
    return dict(
        symbol=symbol,
        observations=rows,
        warning="Historical INR only. Sessions may be missing. Verify splits and dividends.",
    )


def _history_root():
    root = accounts.get().get("history", {}).get("directory")
    if not root:
        raise ToolError("No history directory configured for this account.")
    return root


@server.tool(annotations=LOCAL)
async def historical_portfolio(
    values: dict[str, float],
    cash: float = 0,
    months: int = 12,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Simulate 1–50 exchange-qualified positions in INR on common saved adjusted history. Uses 10,000 historical block draws. Only use with permission to share exposures with this client."""
    root = _history_root()
    if not 1 <= len(values) <= 50 or any(
        not re.fullmatch(r"(?:NSE|BSE):[A-Z0-9][A-Z0-9.&_-]{0,17}", s) or value <= 0
        for s, value in values.items()
    ):
        raise ToolError("Supply positive INR amounts for 1–50 stocks.")
    try:
        prices = await asyncio.to_thread(portfolio_prices, values, root, as_of)
        report = await asyncio.to_thread(
            simulate, values, prices, cash, months, model="historical"
        )
        return json.loads(json.dumps(report, allow_nan=False))
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        OverflowError,
        FloatingPointError,
    ):
        raise ToolError(
            "Check portfolio, dates and aligned adjusted histories."
        ) from None


@server.tool(annotations=LOCAL)
async def historical_scenarios(
    symbol: str, horizon: int = 5, as_of: str | None = None
) -> dict[str, Any]:
    """Replay up to 25 years of saved stock, sector and market history. Horizon 1, 5 or 20 sessions. Report walk-forward errors, dates and gaps. Never a live quote or trading signal."""
    root = _history_root()
    try:
        return await asyncio.to_thread(study_saved, root, symbol, horizon, as_of)
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        raise ToolError(
            "Check saved history, public ticker, horizon and ISO date."
        ) from None


chart.register(server, accounts, google_watchlist, live_quotes, daily_history)
daily_app.register(server, accounts, live_quotes)


class AccountGateway:
    """Use a separate ATLAS API key per principal. Never forward it to a broker."""

    def __init__(self, app, principals):
        if not principals or any(
            not re.fullmatch("[0-9a-f]{64}", key) or not isinstance(value, dict)
            for key, value in principals.items()
        ):
            raise ValueError(
                "Configure ATLAS_USERS with SHA-256 digests and account maps"
            )
        self.app = app
        self.principals = principals

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        # The static shell contains no user data. All data routes still require a bearer key.
        if scope["method"] == "GET" and scope["path"] in ("/charts", "/daily"):
            return await self.app(scope, receive, send)
        headers = Request(scope).headers
        auth = headers.getlist("authorization")
        token = (
            auth[0].removeprefix("Bearer ")
            if len(auth) == 1 and auth[0].startswith("Bearer ")
            else ""
        )
        bindings = (
            self.principals.get(hashlib.sha256(token.encode()).hexdigest())
            if len(token) >= 32
            else None
        )
        if bindings is None:
            return await PlainTextResponse(
                "Unauthorized", 401, headers={"WWW-Authenticate": "Bearer"}
            )(scope, receive, send)
        handle = accounts.set(bindings)
        try:
            await self.app(scope, receive, send)
        finally:
            accounts.reset(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--http", action="store_true")
    parser.add_argument(
        "--kite-login",
        action="store_true",
        help="Desktop only, opens a browser on the first Kite read",
    )
    args = parser.parse_args()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.http:
        if args.kite_login:
            parser.error("Desktop login requires stdio")
        app = AccountGateway(
            server.streamable_http_app(),
            json.loads(os.environ.get("ATLAS_USERS", "{}")),
        )
        uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False, ws="none")
    else:
        bindings = json.loads(os.environ.get("ATLAS_ACCOUNTS", "{}"))
        if "google_finance" not in bindings:
            google = google_setup.binding()
            if google:
                bindings["google_finance"] = google
        bindings.setdefault("charts", {}).setdefault("database", str(market_data.DB))
        if args.kite_login:
            bindings["kite"] = {"login": DesktopLogin()}
        bindings.setdefault("daily", daily.desktop())
        bindings.setdefault("history", {"directory": str(STORE)})
        accounts.set(bindings)
        server.run()


if __name__ == "__main__":
    main()
