# International stock quotes in ATLAS

Google provides [GOOGLEFINANCE](https://support.google.com/docs/answer/3093281) in Sheets. There is no standalone free Google Finance quote key. ATLAS uses the [Google Sheets API](https://developers.google.com/workspace/sheets/api/guides/concepts) to read current cells. Google describes the Sheets API as available at no additional cost [subject to quotas](https://developers.google.com/workspace/sheets/api/limits). Check Google's market data terms before professional use or redistribution.

Choose one mode. A Sheets API key can read an already public spreadsheet. For private quotes or lookup of new symbols, use a service account. No broker login is needed for these tools.

## Read a watchlist

1. Follow the [MCP installation steps](mcp.md#install). Enable the Google Sheets API in your own Google Cloud project.
2. Create a dedicated spreadsheet. Set its locale to United States for the formula syntax and choose the correct time zone in File → Settings. Name a tab `ATLAS`. Copy the raw [tab-separated template](google-watchlist.tsv) into A1. Check that B–F calculate. Adjust the tickers and fill the formulas down as needed. Use rows 2–1000 with one symbol per row. The sample tickers illustrate syntax only.
3. Set `ATLAS_GOOGLE_SHEET_ID` to the ID between /d/ and /edit in the spreadsheet URL. For a private sheet share it as Viewer with a dedicated Google service account and set `ATLAS_GOOGLE_SERVICE_ACCOUNT_FILE` to the absolute path of its protected JSON file outside the checkout. For an already public, non-sensitive sheet use `ATLAS_GOOGLE_SHEETS_KEY` instead. Restrict this key to the Sheets API and the applicable client restrictions. A key cannot unlock private sheets.
4. Inject these variables into the desktop MCP server using your secret manager and restart it. Do not paste credentials into chat, client arguments or source files. No default system credentials are used.
5. Call `list_brokers` to check google_finance_configured, then call `google_watchlist` with the following arguments. Only a successful response confirms access.

```json
{"instruments":["NASDAQ:GOOG","NYSE:IBM","NSE:INFY"]}
```

## Look up new symbols on demand

Use a separate private spreadsheet with an existing blank tab, the same locale and time zone settings and a dedicated service account with Editor access only to this spreadsheet. Configure the sheet ID and service account file as above and set `ATLAS_GOOGLE_TEMP_TABS=1`. Restart the desktop server. Call `google_stock_lookup` with the same argument format. No template is required in this mode.

The tool creates one uniquely named tab, writes symbol strings and fixed GOOGLEFINANCE formulas, polls for calculation, then requests deletion of that specific tab even after read errors. The tool flags this write to the MCP client. Review before approving. Interrupted requests or ambiguous network failures may leave ATLAS_ tabs behind. Check the sheet manually in that case. Google may retain revision history. Never use a portfolio or shared client workbook.

## Hosted MCP

In each user's [ATLAS_USERS account map](mcp.md#hosted-access-for-multiple-users), reserve the alias `google_finance` for the following operator-controlled configuration. The same map works in ATLAS_ACCOUNTS for desktop and takes precedence over standalone variables. Use a separate sheet and credentials per user. HTTP ignores desktop variables.

```json
{
  "google_finance": {
    "spreadsheet_id": "YOUR_SHEET_ID",
    "service_account_file": "/secure/user-specific-file.json",
    "allow_temporary_tabs": true
  }
}
```

For public reads use the field `sheets_key` instead of service_account_file and omit allow_temporary_tabs. Never let clients supply filesystem paths or server account maps.

## Interpretation

- Both tools accept 1–25 uppercase exchange-qualified symbols. Use Google's exchange codes. [Coverage](https://www.google.com/googlefinance/disclaimer/) varies and many international exchanges are unsupported. A missing price or currency puts the ticker in missing. Check unsupported symbols and spreadsheet errors directly.
- Prices are in the reported currency. change_pct is the percentage move from the previous close. timestamp uses the spreadsheet's time zone for the trade time. Unknown time or delay stays null. retrieved records the API read time in UTC.
- Google quotes may be delayed by 20 minutes or stale after hours. The sheet owner can modify cells. ATLAS always returns verified=false. Never use the results as execution prices. No historical data export, streaming feed, currency conversion or expansion of the existing NSE/BSE screener is implied.

To create a private watchlist directly from ATLAS using your own Google Desktop OAuth client, follow the [sign-in helper guide](market-data.md#optional-google-finance-sign-in).
