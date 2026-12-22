# Market data setup

Use a private checkout. Google sign-in and historical files are separate options. Public source code contains no broker credentials, Google grants or stock database.

## Install and load historical data

Use Python 3.11+ and stable Rust with Cargo supporting lockfile v4. On Linux/macOS, from the checkout

```bash
bash setup-market.sh --source archive --days 450
source .venv/bin/activate
python -m engine.market_data status
```

The installer creates or refreshes .venv, installs MCP and Google dependencies, builds the Rust library and initializes SQLite. Omit all flags to skip downloads. For Windows, follow [manual installation](mcp.md#install) then run `python -m engine.market_data init` and the sync commands below.

Choose the sources you have rights to use. Archive mode reads historical CSVs from the [community NSE Data Bank](https://github.com/tilak999/NSE-Data-bank) via api.github.com and raw.githubusercontent.com. It pins each sync to a Git commit and never executes archive code. Expect missing dates, unofficial data and GitHub request limits. Recent sessions may be incomplete. Check data licensing before distributing or serving quotes.

For the official [NSE reports](https://www.nseindia.com/all-reports) endpoint, use the nse source. The archive is a separate opt-in alternative. To update, run one of these commands in the activated virtual environment

```bash
python -m engine.market_data sync --source nse --days 7
python -m engine.market_data sync --source archive --days 30
```

Each sync covers calendar days ending yesterday in IST. Existing sessions are skipped, except that the official source can upgrade unofficial rows. Repeated files are skipped by digest. Non-trading dates can return 404. A blocked or rate-limited source stops the batch. The summary includes exceptions and counts for the requested window. A nonzero exit signals issues or missing coverage. Successful days remain committed even when another day fails. Inspect issues before relying on results. SessionMismatch means the file contained a different session date and was excluded. Retry when the source is corrected. No scheduler is installed.

For offline use import an authorized, uncompressed NSE security-wise CSV (sec_bhavdata_full_DDMMYYYY.csv) up to 8 MB

```bash
python -m engine.market_data import --date 2025-01-02 --file /private/sec_bhavdata_full_02012025.csv
```

The database in data/market/nse.sqlite holds unadjusted EQ daily open, high, low, close and volume, with source, checksum and ingestion time per session. Check for symbol changes, corporate actions, stale prices and missing sessions. Symbol counts span all dates and can include ETFs or delisted securities. The database cannot replace verified live prices, financial statements, grades or risk reviews.

## Use in ATLAS

Restart the [MCP server](mcp.md) after installation. The desktop server automatically reads the database. Call stored_prices with `{"symbol":"NSE:INFY","limit":30}` to inspect up to 500 rows with provenance. For an interactive chart use market_chart with `{"symbol":"NSE:INFY","compare":["NSE:TCS"],"period":"6M"}`. Explicit file and broker history mappings take precedence. For HTTP mode set charts.database to an absolute database path **inside each authorized user's account configuration**. There is no automatic HTTP access to desktop files. MCP callers cannot provide local database paths or run downloads.

## Optional Google Finance sign-in

For an existing Google sheet see [watchlist setup](google-finance.md). To create a new private watchlist automatically, enable the Google Sheets API in your Google Cloud project, configure consent for your Google user, and obtain a [Desktop OAuth client JSON](https://developers.google.com/workspace/sheets/api/quickstart/python). Keep it outside the checkout. Run on the same desktop as the browser

```bash
python -m engine.google_setup --client /private/desktop-client.json NSE:INFY NSE:TCS NASDAQ:GOOG
```

Sign in directly with Google. The helper requests drive.file for files created or opened with this app and creates a private spreadsheet with current GOOGLEFINANCE formulas. A local callback on 127.0.0.1 receives consent. Only use trusted client files. ATLAS stores the renewable grant in data/market/google.json. Protect it as a password. Do not publish the workspace or copy that file into GitHub. Revoke access in your Google Account when retiring the installation. Existing explicit bindings take priority. Restart ATLAS and call google_watchlist. Check trade time, delay and missing symbols. The generated watchlist does not enable temporary tabs.

## Cloud networks

For a restricted environment, retain existing settings and add only needed HTTPS destinations. Direct NSE data uses nsearchives.nseindia.com and index snapshots use archives.nseindia.com. Google Sheets uses sheets.googleapis.com and OAuth uses oauth2.googleapis.com plus accounts.google.com in the sign-in browser. Desktop OAuth requires the callback and browser to be on the same machine. For headless instances use the existing Sheets key or dedicated service account option. HTTP 403 from a network proxy requires an environment settings change. An upstream denial may also require provider permission. Never disable verification or share tokens.
