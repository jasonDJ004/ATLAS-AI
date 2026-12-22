"""Per-request price chart data. Never persist account or quote state across users."""

import asyncio
import csv
import json
import math
import re
import sqlite3
from . import market_data
from datetime import date, timedelta
from pathlib import Path

from mcp import types
from mcp.server.fastmcp.exceptions import ToolError
from starlette.responses import HTMLResponse, JSONResponse

from .data_provider import now

URI = "ui://atlas/market-chart.html"
HTML = Path(__file__).with_name("chart.html")
SYMBOL = re.compile(r"[A-Z][A-Z0-9_]{0,19}:[A-Z0-9][A-Z0-9.& _-]{0,39}")
RANGES = ("1M", "6M", "1Y", "3Y", "5Y", "MAX")


def _point(day, price):
    day = date.fromisoformat(day[:10])
    value = float(price)
    if not math.isfinite(value) or value <= 0 or day > now().date():
        raise ValueError("Invalid observation")
    return day.isoformat(), value


def _csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = {}
        for row in csv.DictReader(f):
            day, value = _point(row["date"], row["close"])
            if day in rows or len(rows) >= 30000:
                raise ValueError("Invalid series")
            rows[day] = value
        return sorted(rows.items())


async def _candles(read, broker, config):
    start = date.fromisoformat(config["start"])
    end = now().date()
    if not date(1950, 1, 1) <= start <= end:
        raise ValueError("Invalid start")
    rows = {}
    while start <= end:
        stop = min(start + timedelta(days=1999), end)
        result = await read(broker, int(config["instrument_token"]), start, stop)
        data = result["result"]
        if isinstance(data, dict):
            data = data.get("data", data)
        if isinstance(data, dict):
            data = data["candles"]
        for row in data:
            if isinstance(row, list):
                day, price = row[0], row[4]
            else:
                day, price = row.get("date") or row["timestamp"], row["close"]
            day, price = _point(day, price)
            if not start.isoformat() <= day <= stop.isoformat() or day in rows:
                raise ValueError("Inconsistent candles")
            rows[day] = price
        start = stop + timedelta(days=1)
    return sorted(rows.items())


async def chart_data(
    bindings, symbol, compare, period, marks_only, google, quotes, history
):
    if not isinstance(compare, list) or len(compare) > 3 or period not in RANGES:
        raise ToolError("Select 1M, 6M, 1Y, 3Y, 5Y or MAX and up to three comparisons.")
    symbols = [symbol, *compare]
    if any(not isinstance(s, str) or not SYMBOL.fullmatch(s) for s in symbols):
        raise ToolError("Use exchange-qualified symbols.")
    symbols = list(dict.fromkeys(symbols))
    config = bindings.get("charts", {})
    catalog = config.get("series", {})
    broker = config.get("broker")
    warnings = []
    marks = {}
    if bindings.get("google_finance"):
        # An alias lets the Google ticker differ from the local catalog symbol.
        mapping = {s: catalog.get(s, {}).get("google", s) for s in symbols}
        valid = [s for s in mapping.values() if s and " " not in s]
        if valid:
            try:
                data = await google(valid)
                for s, key in mapping.items():
                    if key in data["quotes"]:
                        marks[s] = dict(
                            data["quotes"][key], source="Google Finance · indicative"
                        )
            except ToolError:
                warnings.append("Google watchlist unavailable")
    fallback = [s for s in symbols if s not in marks and s.startswith(("NSE:", "BSE:"))]
    if fallback and broker:
        try:
            data = await quotes(broker, fallback)
            for s, q in data["quotes"].items():
                if (
                    type(q.get("price")) in (int, float)
                    and math.isfinite(q["price"])
                    and q["price"] > 0
                ):
                    marks[s] = dict(
                        q,
                        currency="INR",
                        source=(
                            "Broker"
                            if q["verified"]
                            else "Broker · stale or unverified"
                        ),
                    )
        except ToolError:
            warnings.append("Broker quotes unavailable")
    series = []
    for s in symbols:
        entry = catalog.get(s, {})
        points = []
        source = None
        if not marks_only:
            try:
                if entry.get("csv"):
                    points = await asyncio.to_thread(_csv, entry["csv"])
                    source = entry.get("source", "Imported closes")
                elif broker and entry.get("instrument_token"):
                    points = await _candles(history, broker, entry)
                    source = "Broker daily candles"
                elif config.get("database") and s.startswith("NSE:"):
                    rows = await asyncio.to_thread(
                        market_data.history, config["database"], s
                    )
                    points = [(r["date"], r["close"]) for r in rows]
                    if points:
                        source = "NSE EQ database · unadjusted, possible gaps"
                        if any("githubusercontent.com" in r["source"] for r in rows):
                            source += " · includes community archive"
            except (
                sqlite3.Error,
                OSError,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                ToolError,
                csv.Error,
            ):
                warnings.append(f"{s} history unavailable")
            if not points:
                warnings.append(f"{s} has no historical prices")
        mark = marks.get(s)
        currency = entry.get("currency") or (
            "INR"
            if source and source.startswith("NSE EQ database")
            else (mark or {}).get("currency")
        )
        if mark and currency != mark["currency"]:
            warnings.append(f"{s} currency mismatch")
            mark = None
        if not mark:
            warnings.append(f"{s} current quote unavailable")
        series.append(
            dict(
                symbol=s,
                label=entry.get("label", s),
                currency=currency,
                points=points,
                source=source,
                mark=mark,
            )
        )
    return dict(
        series=series,
        period=period,
        marksOnly=marks_only,
        checked=now().isoformat(),
        warnings=warnings,
        choices=[{"symbol": s, "label": v.get("label", s)} for s, v in catalog.items()],
    )


def register(server, accounts, google, quotes, history):
    async def load(
        symbol: str,
        compare: list[str] | None = None,
        period: str = "1Y",
        marks_only: bool = False,
    ):
        return await chart_data(
            accounts.get(),
            symbol,
            [] if compare is None else compare,
            period,
            marks_only,
            google,
            quotes,
            history,
        )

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
    def chart_view() -> str:
        """Interactive stock and sector comparison."""
        return HTML.read_text(encoding="utf8")

    @server.tool(
        annotations=types.ToolAnnotations(
            readOnlyHint=True, destructiveHint=False, openWorldHint=True
        ),
        meta={"ui": {"resourceUri": URI}, "openai/outputTemplate": URI},
    )
    async def market_chart(
        symbol: str,
        compare: list[str] | None = None,
        period: str = "1Y",
        marks_only: bool = False,
    ) -> types.CallToolResult:
        """Show an interactive 2D/3D price chart with up to three sector or stock comparisons. Use exchange-qualified symbols, period 1M/6M/1Y/3Y/5Y/MAX. Leave marks_only false for a new view."""
        payload = await load(symbol, compare, period, marks_only)
        summary = []
        for s in payload["series"]:
            rows = s["points"]
            quote = s["mark"]
            line = s["symbol"]
            if rows:
                line += (
                    f" · {len(rows)} observations through {rows[-1][0]} ({s['source']})"
                )
            if quote:
                line += f" · {quote['price']} {quote['currency']} · {quote['source']} · {quote['timestamp'] or 'trade time unknown'}"
            summary.append(line)
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text", text="\n".join(summary + payload["warnings"])
                )
            ],
            _meta={"atlasChart": payload},
        )

    @server.custom_route("/charts", methods=["GET"])
    async def page(request):
        return HTMLResponse(
            chart_view(),
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            },
        )

    @server.custom_route("/charts/data", methods=["POST"])
    async def web_data(request):
        try:
            raw = bytearray()
            async for chunk in request.stream():
                raw.extend(chunk)
                if len(raw) > 4096:
                    return JSONResponse({"error": "Oversized request"}, 413)
            args = json.loads(raw)
            if (
                not isinstance(args, dict)
                or type(args.get("marks_only", False)) is not bool
            ):
                raise ValueError
            result = await load(**args)
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except (TypeError, ValueError, ToolError):
            return JSONResponse(
                {"error": "Check the symbol, comparisons and range."}, 400
            )
