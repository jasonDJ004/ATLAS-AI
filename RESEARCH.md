# ORACLE research notes

Codex calls these functions internally. Keep a dated source link for each input, check the actual reporting period and publication time, and discard future information. With incomplete inputs, report gaps and downgrade confidence. A missing result is unknown.

## Official index closes

Use `engine.research.index_close(day, name="Nifty 50", refresh=False)` with a Python date and an exact published index name. It downloads one NSE public daily index CSV and reuses it for other indices on the same date. The session date determines freshness. The retrieval timestamp comes from local file modification time. Request refresh after a correction. Check the exchange calendar and report errors for holidays, blocked access or missing sessions. Respect source terms, avoid bulk requests, and never send account data. The reader was verified on [2 March 2026](https://archives.nseindia.com/content/indices/ind_close_all_02032026.csv). This archive supplies index points only. Use a licensed adjusted history for stock returns and a matching total-return index when comparing reinvested dividends.

## News and ownership

ORACLE gathers and verifies primary disclosures with available Codex tools. No background feed runs. Pass dictionaries to `engine.research.windows(events, as_of)`. Required keys are event, date (event time), disclosed (public time), source (HTTPS), stocks (affected names), scope (market, sector or company), impact (positive, negative or neutral), short, long, severity, confidence and mechanism. For institutional items set institutional to true and give period. Supply time-zone-aware datetimes or ISO strings. Keep imprecisely dated reports separate if they cannot be placed in the requested window. Windows overlap. Report each event once. Distinguish affected names from disclosed transactions. Read original filings and verify URLs independently. This helper groups records without assessing credibility.

## Statements

Use `engine.fundamentals.fundamentals(records, price, financial=False)` on comparable consolidated annual statements keyed by integer fiscal year. Report new quarters and trailing multiples separately. Use comparable INR units, per-share INR for price, eps, bvps and dps, and fractional rates. Optional numeric fields include revenue, profit, equity, shares, promoter, pledge, ebit, capital_employed, debt, interest, ev, ebitda, ocf and positive capex. Align EV with the valuation date and adjust share counts and per-share values for corporate actions. PEG divides P/E by prior-year EPS growth in percentage points. ROE and ROCE use average opening and closing balances. For lenders set financial to true and supply gnpa, nnpa, car, nim, roa and provision_coverage as applicable. Compare only like-for-like definitions across peers. For ETFs assess holdings, spreads, expenses and tracking instead.

## Technical evidence

Use `engine.technical_analysis.technical(bars, nifty)` with ascending unique complete session dates, an adjusted close column, optional consistently adjusted high and low, optional volume and a NIFTY Series on matching dates. Column names are lowercase. Check for missing sessions first. Indicators include Wilder RSI and ATR over 14 sessions, MACD 12/26 with EMA 9 signal, SMA 20/50/200 alignment, two population standard deviation bands around SMA20, previous 20-session low and high as tentative support and resistance, and the ratio of stock and index growth factors over 20 sessions minus one. Trend requires price and all three averages in strict order. A flat RSI window returns 50. Never base decisions on technicals alone.
