"""Indicative international equities via current GOOGLEFINANCE cells in Google Sheets."""

import math
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

API = "https://sheets.googleapis.com/v4/spreadsheets/"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"
ATTRIBUTES = ("price", "currency", "tradetime", "datadelay", "closeyest")
SYMBOL = re.compile(r"[A-Z][A-Z0-9_]{0,19}:[A-Z0-9][A-Z0-9.&_-]{0,39}")


class FinanceError(Exception):
    """Only static, credential-free messages may cross the MCP boundary."""


def _headers(config, write):
    if config.get("user_file") and not write:
        import json
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from .storage import checked, write_private

        file = checked(config["user_file"])
        saved = json.loads(file.read_text(encoding="utf8"))
        credentials = Credentials.from_authorized_user_info(saved["credentials"])
        if not credentials.valid:
            credentials.refresh(Request())
            saved["credentials"] = json.loads(credentials.to_json())
            write_private(file, json.dumps(saved))
        return {"Authorization": "Bearer " + credentials.token}
    if config.get("service_account_file"):
        from google.auth.transport.requests import Request
        from google.oauth2.service_account import Credentials

        credentials = Credentials.from_service_account_file(
            config["service_account_file"],
            scopes=[SCOPE if write else SCOPE + ".readonly"],
        )
        credentials.refresh(Request())
        return {"Authorization": "Bearer " + credentials.token}
    if not write and config.get("sheets_key"):
        return {"X-Goog-Api-Key": config["sheets_key"]}
    raise FinanceError(
        "Configure a Google Sheets key for public reads or a dedicated service account."
    )


def _tab(symbols, title, sheet_id, first_row=1):
    # String cells hold untrusted tickers. Formulas contain only fixed attributes and row references.
    rows = []
    for index, symbol in enumerate(symbols, first_row):
        cells = [{"stringValue": symbol}]
        cells.extend(
            {"formulaValue": f'=GOOGLEFINANCE(A{index},"{attr}")'}
            for attr in ATTRIBUTES
        )
        rows.append({"values": [{"userEnteredValue": cell} for cell in cells]})
    return {
        "requests": [
            {
                "addSheet": {
                    "properties": {
                        "sheetId": sheet_id,
                        "title": title,
                        "gridProperties": {"rowCount": len(rows), "columnCount": 6},
                    }
                }
            },
            {
                "updateCells": {
                    "start": {"sheetId": sheet_id, "rowIndex": 0, "columnIndex": 0},
                    "rows": rows,
                    "fields": "userEnteredValue",
                }
            },
        ]
    }


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _timestamp(serial, zone):
    if not _number(serial) or not 1 <= serial < 100000:
        return None
    try:
        # Sheets encodes local wall time in fractional days since 1899-12-30.
        local = datetime(1899, 12, 30, tzinfo=ZoneInfo(zone)) + timedelta(days=serial)
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            return None
        return local.isoformat(timespec="seconds")
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return None


def _parse(payload, symbols):
    zone = payload["properties"]["timeZone"]
    rows = payload["sheets"][0]["data"][0].get("rowData", [])
    quotes = {}
    seen = set()
    for row in rows:
        values = []
        for cell in row.get("values", [])[:6]:
            v = cell.get("effectiveValue", {})
            values.append(v.get("numberValue", v.get("stringValue")))
        symbol, price, currency, serial, delay, prior = values + [None] * (
            6 - len(values)
        )
        if symbol not in symbols:
            continue
        if symbol in seen:
            raise FinanceError("Duplicate symbol in Google watchlist.")
        seen.add(symbol)
        if (
            not _number(price)
            or price <= 0
            or not isinstance(currency, str)
            or not re.fullmatch("[A-Z]{3}", currency)
        ):
            continue
        previous = prior if _number(prior) and prior > 0 else None
        quotes[symbol] = dict(
            price=price,
            currency=currency,
            previous_close=previous,
            change_pct=round(100 * (price / previous - 1), 6) if previous else None,
            timestamp=_timestamp(serial, zone),
            delay_minutes=delay if _number(delay) and delay >= 0 else None,
            verified=False,
        )
    return dict(
        source="Google Sheets / GOOGLEFINANCE",
        quotes=quotes,
        missing=[s for s in symbols if s not in quotes],
        retrieved=datetime.now(timezone.utc).isoformat(),
        warning="Indicative, potentially delayed. Check trade times and currencies. Ineligible for broker screening.",
    )


def _request(config, symbols, on_demand):
    sheet = config.get("spreadsheet_id", "")
    if not re.fullmatch("[a-zA-Z0-9_-]+", sheet):
        raise FinanceError("Configure a Google Finance spreadsheet ID.")
    if on_demand and config.get("allow_temporary_tabs") is not True:
        raise FinanceError("Temporary tabs are disabled. Use the read-only watchlist.")
    url = API + sheet
    with httpx.Client(
        headers=_headers(config, on_demand), timeout=15, follow_redirects=False
    ) as client:
        title = "ATLAS"
        cells = "A2:F1000"
        if on_demand:
            title = "ATLAS_" + secrets.token_hex(12)
            sheet_id = secrets.randbelow(2**31 - 1) + 1
            cells = f"A1:F{len(symbols)}"
            # One atomic batch. Never delete anything if creation was rejected.
            client.post(
                url + ":batchUpdate", json=_tab(symbols, title, sheet_id)
            ).raise_for_status()
        try:
            for attempt in range(4 if on_demand else 1):
                if attempt:
                    time.sleep(2 ** (attempt - 1))
                response = client.get(
                    url,
                    params={
                        "ranges": f"'{title}'!{cells}",
                        "fields": "properties(timeZone),sheets(data(rowData(values(effectiveValue))))",
                    },
                )
                result = _parse(response.raise_for_status().json(), symbols)
                if not result["missing"] and all(
                    q["timestamp"] for q in result["quotes"].values()
                ):
                    break
            return result
        finally:
            if on_demand:
                try:
                    client.post(
                        url + ":batchUpdate",
                        json={"requests": [{"deleteSheet": {"sheetId": sheet_id}}]},
                    ).raise_for_status()
                except httpx.HTTPError:
                    raise FinanceError(
                        f"Cleanup failed. Inspect temporary tab {title} in the dedicated spreadsheet."
                    ) from None


def quotes(config, instruments, *, on_demand=False):
    if not 1 <= len(instruments) <= 25 or any(
        not SYMBOL.fullmatch(s) for s in instruments
    ):
        raise FinanceError(
            "Use 1–25 uppercase exchange-qualified symbols such as NASDAQ:GOOG."
        )
    try:
        return _request(config, list(dict.fromkeys(instruments)), on_demand)
    except FinanceError:
        raise
    except Exception:
        raise FinanceError(
            "Sheets lookup failed. Check access, quota, spreadsheet layout and connectivity."
        ) from None
