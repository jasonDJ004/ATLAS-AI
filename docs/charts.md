# Interactive market charts

ATLAS uses the same self-contained chart inside MCP Apps chat clients and on its web page. No iframe of Google Finance, third-party chart scripts or external navigation are required. Google Finance supplies optional current observations through the configured Sheets watchlist. This is a periodically refreshed ATLAS chart. It does not stream exchange ticks or extract Google Finance's historical chart.

## Open a chart

Install the [MCP server](mcp.md) and restart the client after updating. In an MCP Apps client, ask for a stock and up to three sector indices or peers. For example, ask “Show NSE:INFY against NSE:NIFTY IT for six months in an interactive chart.” The market_chart tool takes these arguments

```json
{"symbol":"NSE:INFY","compare":["NSE:NIFTY IT"],"period":"6M"}
```

The client must support the MCP Apps UI resource and tool result metadata. Text-only clients get an observation summary. The refresh button and automatic refresh inside chat require permission to call market_chart from the app.

For the web page, run the authenticated HTTP mode in the [setup guide](mcp.md#hosted-access-for-multiple-users). Visit `/charts` on that ATLAS server. Enter your ATLAS access key, the primary ticker and optionally a comma-separated list of comparisons. Only enter an ATLAS key on your trusted server, never a broker credential or Google key. The static page contains no account data. POST `/charts/data` requires the same per-user bearer authorization as MCP. Route both paths through the same HTTPS origin. The key stays in the page while open. Close the page when finished.

## Supply price history

Reserve the `charts` object within each user's ATLAS_USERS account map or the desktop ATLAS_ACCOUNTS map. Merge with existing broker and google_finance bindings. This example uses operator-provided files. Create the files with authorized prices and replace paths before use.

```json
{
  "charts": {
    "series": {
      "NSE:INFY": {
        "label": "Infosys",
        "currency": "INR",
        "csv": "/private/infy.csv",
        "source": "Daily closes"
      },
      "NSE:NIFTY IT": {
        "label": "Nifty IT",
        "currency": "points",
        "google": null,
        "csv": "/private/nifty-it.csv",
        "source": "Sector index"
      }
    }
  }
}
```

- Use one UTF-8 CSV per stock or sector with headers `date,close`. Supply up to 30,000 distinct ISO dates (YYYY-MM-DD) and positive prices per series. Verify splits, units, currency, time zone and comparable return conventions. Do not interpolate missing days. File paths are controlled by the operator and cannot be supplied by a tool caller.
- To fetch Kite history instead, set `charts.broker` to an authorized account alias, such as `kite`. Replace the csv field on each relevant entry with its verified numeric `instrument_token` and a `start` date. ATLAS requests daily candles in batches of at most 2,000 calendar days through today. An unfinished daily candle can change. Verify symbol-to-token mappings before use. If both are present CSV takes priority.
- Connect the [Google watchlist](google-finance.md) for current quotes. Use the optional google field to map an alias to a supported Google ticker, or null to disable that lookup. If the watchlist lacks a quote, a configured broker can supply an NSE/BSE mark. The chart never edits Google Sheets. Google restricts historical GOOGLEFINANCE data retrieval through Sheets APIs.
- Current quotes alone can populate Session. It records at most 1,440 distinct observed UTC trade minutes per symbol in the open view. Two different timestamps in separate minutes are needed for a line. Repeated or undated prices do not create artificial movement. Observations reset on a new chart load.

## Explore and compare

Choose Session, 1M, 6M, 1Y, 3Y, 5Y or MAX. Historical ranges end at the last available primary observation. MAX means all available history. Missing history is flagged. The chart requests fresh quotes every 60 seconds while visible. This interval is independent of the provider's data delay. Refresh reloads history outside Session. Verify each source and observation timestamp, particularly when markets are closed.

Scroll or pinch to zoom, use − / + / Fit controls, and double-click to reset the view (2D only; no PNG/PDF export). Inspect prices by hovering, tapping or using arrow keys on the plot. Toggle comparison series in the legend. Switch between price and return with only one series visible.

Comparisons use overlapping observation dates and local-currency percentage changes from the first shared observation. The latest dated mark may replace a same-day close. Differences in closing times, currency and dividends can affect interpretation. The table shows start and end values, highs and lows of sampled prices and peak-to-trough drawdown. The difference against the first visible comparison is in percentage points.
