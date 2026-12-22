"""Optional interactive Google Sheets setup for one private desktop checkout."""

import argparse
import json
import os
from pathlib import Path

import httpx

from . import google_finance as gf
from .storage import ROOT, checked, private_dir, write_private

LOCAL = ROOT / "data/market/google.json"
FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"


def binding():
    """Only explicitly configured desktop credentials. Never inspect ambient cloud identities."""
    if os.getenv("ATLAS_GOOGLE_SHEET_ID"):
        return dict(
            spreadsheet_id=os.environ["ATLAS_GOOGLE_SHEET_ID"],
            sheets_key=os.getenv("ATLAS_GOOGLE_SHEETS_KEY"),
            service_account_file=os.getenv("ATLAS_GOOGLE_SERVICE_ACCOUNT_FILE"),
            allow_temporary_tabs=os.getenv("ATLAS_GOOGLE_TEMP_TABS") == "1",
        )
    if checked(LOCAL).is_file():
        cfg = json.loads(LOCAL.read_text(encoding="utf8"))
        return {"spreadsheet_id": cfg["spreadsheet_id"], "user_file": str(LOCAL)}
    return {}


def create(client_file, symbols):
    from google_auth_oauthlib.flow import InstalledAppFlow

    if (
        not 1 <= len(symbols) <= 25
        or len(set(symbols)) != len(symbols)
        or any(not gf.SYMBOL.fullmatch(s) for s in symbols)
    ):
        raise ValueError("Supply 1–25 distinct exchange-qualified symbols")
    if binding():
        raise ValueError("A Google binding already exists. No changes made.")
    private_dir(LOCAL.parent)
    flow = InstalledAppFlow.from_client_secrets_file(
        str(checked(client_file)), [FILE_SCOPE], autogenerate_code_verifier=True
    )
    creds = flow.run_local_server(
        host="127.0.0.1",
        port=0,
        timeout_seconds=240,
        access_type="offline",
        prompt="consent",
        authorization_prompt_message="Complete Google sign-in in your browser.",
    )
    if not creds.refresh_token:
        raise ValueError("Google did not return an offline grant")
    tab = gf._tab(symbols, "ATLAS", 1, first_row=2)
    rows = tab["requests"][1]["updateCells"]["rows"]
    header = {
        "values": [
            {"userEnteredValue": {"stringValue": v}} for v in ("Symbol", *gf.ATTRIBUTES)
        ]
    }
    payload = {
        "properties": {
            "title": "ATLAS watchlist",
            "locale": "en_US",
            "timeZone": "Asia/Kolkata",
        },
        "sheets": [
            {"properties": {"title": "ATLAS"}, "data": [{"rowData": [header, *rows]}]}
        ],
    }
    response = httpx.post(
        gf.API.rstrip("/"),
        headers={"Authorization": "Bearer " + creds.token},
        json=payload,
        timeout=20,
    )
    response.raise_for_status()
    config = dict(
        spreadsheet_id=response.json()["spreadsheetId"],
        credentials=json.loads(creds.to_json()),
    )
    write_private(LOCAL, json.dumps(config))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", required=True, type=Path)
    parser.add_argument("symbols", nargs="+")
    args = parser.parse_args()
    try:
        create(args.client, args.symbols)
    except Exception as exc:
        parser.exit(
            1,
            f"Google setup failed ({type(exc).__name__}). Check Desktop OAuth configuration, browser consent, existing bindings and network.\n",
        )
    print("Created the ATLAS watchlist. Restart the desktop MCP server.")
