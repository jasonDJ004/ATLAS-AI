# Daily portfolio brief

Ask **“Atlas, give me my daily brief.”** ATLAS starts with portfolio gains, losses and risk. It follows with alerts for your holdings and watchlist, the biggest market moves, unusual volume and events you saved. The brief is read-only and runs on demand.

## Read the first screen

Reader compares the same number of shares at two closing prices. If one holding added ₹300 and another fell by ₹100, the portfolio rose by ₹200. Trades, cash, fees and dividends are excluded. **Since purchase** compares the latest value with your recorded cost.

Read **Alerts** to see which price crossed a limit or how trading volume compared with the previous 20 sessions. The **If the market falls** slider shows a hypothetical loss. Missing prices appear as gaps. With the portfolio turned off, Reader summarizes the market instead.

## Start locally

Follow the [setup guide](../RUNBOOK.md#developer-setup) and [import NSE EQ history](market-data.md) from an authorized source. For example, in the activated Python environment, run

```bash
python -m engine.market_data init
python -m engine.market_data sync --source nse --days 45
python -m engine.daily --watch INFY TCS --no-portfolio
```

Use the printed dates and warnings to check coverage. The brief works offline after import. If the provider blocks access, use the [documented archive or file import](market-data.md) where permitted.

Save your current positions in the private file `data/portfolio.csv`. The example quantities and costs are fictional. Average cost is in rupees per share. Use consistent sector names.

```csv
symbol,quantity,average,sector
NSE:INFY,10,1450,IT
NSE:TCS,4,3300,IT
```

Run `python -m engine.daily` to include the portfolio. Use `--json` for all metrics, dates and sources. Add `--sync nse` or `--sync archive` to first update the past seven calendar days through yesterday in IST. This contacts the chosen source. If the update fails, inspect the reported issues before running offline.

## Personalize the brief

Put a list such as `["NSE:INFY", "NSE:TCS"]` in `config/watchlist.json`. Unqualified tickers default to NSE. Optional settings in `data/daily.json` can override that list and set alert levels. Replace the illustrative event with one you have verified.

```json
{
  "watchlist": ["NSE:INFY", "NSE:TCS"],
  "move_pct": 3,
  "volume_multiple": 2,
  "concentration_pct": 25,
  "levels": {"NSE:INFY": {"above": 1800, "below": 1350}},
  "calendar": [
    {"symbol": "NSE:INFY", "date": "2030-01-15", "title": "Example event", "source": "https://example.org/"}
  ]
}
```

All settings are optional. The default thresholds appear above. Alerts flag a close moving at least 3% in either direction, volume at least twice its prior 20-date mean, closes outside the previous 20 highs or lows, and crossings of your saved levels. A close that stays beyond a custom level does not cross it again. Events cover today through seven days ahead in IST. You supply the dates and HTTPS sources. Refresh to check again. There are no background notifications.

## Chat and web

Install [ATLAS MCP](mcp.md) and restart the server. The `daily_brief` tool provides a text summary and an interactive dashboard in clients supporting MCP Apps. Desktop mode reads the local files by default. Use a trusted client authorized to see your portfolio.

| Request | Tool arguments |
| --- | --- |
| “Show my gains, losses and risk.” | `{}` |
| “Only check INFY and TCS. Flag moves of 2% and volume above 3×.” | `{"symbols":["INFY","TCS"],"include_portfolio":false,"move_pct":2,"volume_multiple":3}` |
| “Also get fresh quotes for my holdings using Kite.” | `{"quote_account":"kite"}` |

The watchlist accepts up to 100 symbols and `limit` selects 1–20 entries per market list (default 5). Only an explicit broker alias sends held tickers to the configured broker. Quantities and costs still come from your CSV. The separate broker total requires a fresh quote for every holding. This is a snapshot. The dashboard keeps the historical calculations separate.

For the web view, configure [HTTP access](mcp.md) and run `python -m engine.mcp_server --http`. Give each authorized user's account map its own bindings, for example

```json
{
  "charts": {"database": "/private/market/nse.sqlite"},
  "daily": {
    "portfolio_file": "/private/user-a/portfolio.csv",
    "settings_file": "/private/user-a/daily.json"
  }
}
```

Open [the local dashboard](http://127.0.0.1:8765/daily), enter your ATLAS key and choose **Open brief**. Uncheck **Include my holdings** to start with a market-only view. Use **Refresh** to reload the latest available data. Under **Settings**, change the watchlist, thresholds or broker for this session and choose **Apply**. **Sign out** clears the page and key without revoking the key on the server. The key is distinct from broker credentials. The public page contains only the interface. The authenticated `POST /daily/data` route accepts the same arguments as the tool. File paths come only from operator settings. HTTP users have no default access to desktop files. Keep keys, private settings and financial records out of Git.

## Quick daily review

1. Check the close dates, portfolio value, last move and unrealized P&L. The chart estimates what your current shares were worth at each stored close. It does not track your actual trading history. Switch between five closes and the full available window of up to 21. Touch the chart, hover or use the arrow keys to inspect a date. Missing marks leave gaps.
2. Move the **Market drop** slider to check the estimated loss. Expand **Sector weights & risk details** for concentration and individual shocks.
3. Switch between **Holdings**, **Watchlist**, **Market** and **Events**. Holdings start with the largest absolute contributors. Lists of six or more holdings or tracked symbols include an instant search box. Switching tabs and searching use the loaded data.

## Reading the numbers

- **Unrealized P&L** is holdings value less cost. **Estimated move** sums each current quantity times the difference between the two displayed closes. It assumes unchanged quantities and excludes cash, transactions, fees and dividends. Actual account returns can differ.
- **Risk** uses the weight of each holding in the invested balance. The slider models a uniform fall. Separate scenarios drop the largest position by 30% or the largest sector by 40%. Missing sectors are grouped as Unknown. These are hypothetical losses.
- **Prices** are unadjusted stored NSE EQ closes in INR. Check corporate actions, source and actual dates before interpreting returns. ATLAS warns about data older than three calendar days and gaps over four days. Shorter gaps can still occur.
- **Coverage** matters. Missing current marks suppress aggregate valuation and stress figures. Missing prior marks suppress the change estimate. Volume comparisons and reference levels require all 20 preceding observations. Market rankings compare securities with both closes. A large move alone is insufficient evidence for a trade.
