# Internal runbook for ATLAS

Use Python 3.11+ from project root. Check imports and install requirements into a private environment when needed. Run `python -m pytest -q` for synthetic validation. Use engine.session.initialize() before reading local files. It creates only missing templates. The two [official Codex agent files](https://developers.openai.com/codex/subagents/) supply specialist roles. A host without selectable custom roles uses native parallel tasks with those instructions. No Python agent orchestration.

1. Read memory/investment_profile.json and config/watchlist.json. Write explicit user updates only. Use engine.reporting.protect(symbol) for protection. Preserve prior decisions and warnings. Check that session files still exist when switching computers. Git ignores private state, so a clone alone does not transfer it. Keep sensitive exports in data/ only. Ignore rules do not encrypt files or protect already tracked files.
2. Use engine.portfolio.holdings(path_or_list, exchange=...) to normalize. Accept canonical symbol,quantity,average,sector, Kite Instrument/Qty./Avg. cost and Console Symbol/Quantity Available/Average Price. For Console available quantities add separate margin and loan pledges and separately identified T1. Reconcile against broker totals, resolve ambiguous layouts, repeated exports and missing costs first. Duplicate lots combine by quantity. Write confirmed holdings to data/portfolio.csv using a DataFrame from the dictionary with index_label="symbol". Use NSE: or BSE: prefixes consistently. Never count the same ISIN twice across venues. Check trading restrictions on pledged and unsettled shares. The engine models long delivery positions only. Report derivatives and intraday exposures separately.
3. Use data/transactions.csv for a complete chronological ledger with ISO offset timestamps, BUY or SELL and total charges. SPLIT and BONUS rows use quantity as new shares per old share, e.g. 2 for a 1-for-1 bonus, zero price and charges. Apply portfolio.adjust(row,factor) only to unadjusted holdings. Reconcile fractional entitlements manually. FIFO P&L is pre-income-tax research accounting. Confirm missing history separately.
4. Discover authorized tools at runtime. No Kite session is bundled. Read through native tools directly or bind verified read callbacks to data_provider.broker. Never bind mutations. Use data_provider.cached(kind,key,fetch) for time-limited JSON observations with source and timezone-aware timestamp, keyed by instrument, venue, interval and date range. Set verified true only after checking origin, price, symbol and time. Archive reader, event schema and analyst inputs are in [RESEARCH.md](RESEARCH.md). No automated live news or individual equity feed is bundled. Use permitted research tools or user exports. Missing sources limit coverage.
5. Run engine.session.snapshot(quotes,prices=frame,ratings=ratings) with quotes keyed by symbol containing numeric price, timestamp, source and verified. Omit optional inputs when unavailable. Historical frames use aligned adjusted daily closes on sorted trading dates with NIFTY reserved. Check coverage, adjustment conventions and last trading session independently. A short history cannot support confident projections. Use [RISK.md](RISK.md) for units, limits and models. Summary weights exclude cash, scenario weights include cash. For exclusions filter the book first. Never infer historical performance from current weights.
6. Use engine.what_if.scenario(book,marks,cash,orders,prices=frame) for signed share deltas. For sell-all-except, exclude protected holdings and named exceptions. Use compare(book,marks,cash,target,alternative,budget,quantity=None,contribution=0,prices=frame,months=12,n=10000,seed=42). Marks are numeric prices. Include both candidates in the same frame, choose an investable ETF for an index alternative, and pass sectors and ratings by symbol. Use one all-in budget, retaining unused cash. Compare to C including contributions. Report fee-adjusted NAV, cash, sector and stock weights, HHI, annual volatility, tail losses, risk coverage, crash and simulation deltas. HHI measures stock weights squared including cash in NAV, so show cash separately. With unavailable history omit prices and disclose missing risk metrics. An infeasible quantity requires a smaller explicit alternative. Protected positions are blocked by default.
7. Settings fees are illustrative proportional delivery equity rates plus flat INR DP per sold symbol, inclusive of DP tax. Verify current [Zerodha charges](https://zerodha.com/charges/) and instrument-specific exemptions before use. Supply rates={symbol: full_fee_dictionary} for ETFs or different venues. Slippage, tax rounding, capital gains taxes and account-specific charges require separate assessment.
8. For opportunity inputs use documented relative grades 0/25/50/75/100 from very weak to very strong against dated sector peers and portfolio objectives, with valuation higher for cheaper comparable quality. Record each grade's evidence. Unknown is None. Use data_provider.opportunity(components,quote,complete=...,critical=...). Complete requires fresh relevant evidence, preferences, both reviews and feasible scenarios. Missing grades block an actionable interpretation. See settings for weights and the function for thresholds. Scores are heuristics. Even a strong candidate requires independent judgment.
9. Use reporting.log("decisions", symbol=..., action=..., reference_price=..., rationale=..., risks=..., review_date=..., assumptions=..., ...) with ISO IST review date YYYY-MM-DD, quote timestamp, sources, horizon, invalidation, confidence and benchmark. Record warnings under risk_history and mistakes under lessons. Use reporting.review(frame) on complete aligned adjusted closes through maturity. It compares the first close strictly after the call to the last close through the review date. Check exchange sessions and missing or delisted names for selection bias. BUY/ACCUMULATE succeed on benchmark outperformance, SELL/REDUCE/AVOID on underperformance, ties fail. Average returns are raw stock and excess returns, adverse movement is direction adjusted. Evaluate non-directional calls separately against stated thesis. Inspect repeated errors by thesis and original evidence. Avoid changing weights from limited results. Render chat sections first and use reporting.save(markdown,values) for local Markdown and optional INR bar chart.

## Verification

Synthetic comparison in tests/test_system.py uses three fictional series and an index. Its fixture(n=1000000) runs all choices with the same seed. No fixtures are loaded into personal files. Tested with Python 3.12 and Codex CLI 0.172.0-alpha.2. Native specialist tasks were exercised. Automatic discovery of the TOML roles in a fresh interactive client remains client-dependent.

## Fast local processing

Use engine.stream.QuoteMonitor(book, cash) for a single fixed holdings snapshot. Pass an authorized iterable of (exchange-qualified symbol, quote dictionary) pairs to monitor.consume(ticks). The adapter must independently verify the source and observation time before setting verified. For repeated polling, call monitor.update(symbol, quote) and monitor.snapshot() on demand. Recheck snapshot even during feed silence. Report rejected events and avoid treating an old mark as a fresh update. Rebuild the monitor on trades, position adjustments or deposits.

Each update adjusts the running market value by the change in one position. A bounded heap tracks the oldest observation. An older or duplicate tick returns False. Invalid or unknown ticks raise ValueError. Missing or stale holdings block aggregate valuation. Never pass a full tick stream to the model. Summarize the latest state and keep the source and time for each quote available to ATLAS.

For Monte Carlo use backend="python" or backend="rust" explicitly, or default auto with ATLAS_RUST=1 for optional acceleration. Use the backend in the result to describe what actually ran. Python generates the same seeded correlated draws in both cases. The Rust library reorders only the private array of terminal values for percentile selection. The original historical frame is unchanged.

## CPU use in v1.3

Use what_if.compare for joint comparisons. It calls monte_carlo.simulate_many with up to four portfolios, one covariance decomposition and one seeded sequence of market shocks. For an individual portfolio simulate uses the same batch engine. Across cases, the price frame must include every held security and candidate. Return order follows the supplied cases. Cash and fees are separate per case.

With Rust enabled the valuation kernel takes one contiguous asset-by-path factor matrix and a portfolio-by-allocation matrix ending in cash. The kernel never modifies those inputs. Terminal buffers require eight bytes per path per distinct case, up to 32 MB for four million-path cases, plus working matrices. Prefer the standard path count unless a larger sample is useful. For local CPU comparisons use engine.bench_cpu with the same BLAS thread settings on each run.

## Live interactive 2D HTML charts (no PNG/PDF)

Use the reference session date in ISO format. For a portfolio pass the existing snapshot's analysis or one result from what_if.compare. For a positive-EPS stock use the dated reference close, trailing per-share earnings and three justified increasing P/E assumptions. Do not pass stale evidence as current or infer missing valuations. Explain the assumptions and cite their sources separately.

```python
from engine.reporting import visual_brief

# Synthetic examples only
stock = dict(symbol="DEMO", price=100, eps=10, multiples=(8, 10, 12))
view = visual_brief("2026-01-01", stock=stock, synthetic=True)
print(view["brief"], view["chart"])
risk = visual_brief("2026-01-01", scenario={"invested_value": 500}, synthetic=True, fmt="html")
```

The valuation surface covers EPS changes from −30% to +20%. Markers assume a 20% EPS cut at the low multiple, then flat EPS at the middle and high multiples. Stress markers use 100% of the invested value and 10%, 20% and 30% price shocks. They exclude cash, taxes and fees. Each result includes exact numeric scenarios. Changes to the date, inputs, synthetic flag or output type produce a different file. Cache hits do not refresh market evidence. Remove obsolete charts from reports when no longer required.

## Matched sector comparisons

For the offline example use the following calls. Real research starts with sourced rows, never the demo.

```python
from engine.demo import peer_demo
from engine.peers import markdown
from engine.visuals import peers

result = peer_demo()
print(markdown(result))
chart = peers(result)
```

1. ORACLE builds a candidate universe from available classifications and filings. Match the primary profit driver first. For NMDC check iron-ore sales exposure, captive consumption and processing mix. Keep integrated steel producers separate. Do not choose names based on attractive valuations.
2. Each row requires symbol (NSE: or BSE:), issuer (stable company ID shared across listings), sector, industry, model (company or lender), basis (consolidated or standalone), period (same end date and duration), as_of (common price session YYYY-MM-DD), published (latest disclosure date used), source (HTTPS), and metrics. Verify the issuer, financial period, publication time and price sources independently. Include all links in chat. The engine validates input consistency but cannot authenticate a URL or discover the universe alone.
3. Use engine.peers.annual_row(symbol, records, price, **metadata) with engine.fundamentals inputs or supply matching metric keys directly. Rates are fractions. Align earnings periods, corporate actions, multiples and currency. For trailing metrics label the full interval. Do not compare historical FY multiples against trailing multiples. Use negative or missing P/E as unavailable.
4. Run engine.peers.compare_sector(target, universe). Report excluded names with reasons. Each metric needs two usable peers for an unweighted median. The target is excluded. The premium equals target multiple divided by peer median minus one. A negative value indicates a discount. Use stats for valid counts and markdown(result) for the compact table. Never override freshness, suitability or risk checks.
5. Use engine.visuals.peers(result, fmt="html") for live interactive 2D HTML (static PNG/PDF disabled). The three axes use P/E, ROE and D/E for ordinary companies, or P/B, ROE and GNPA for lenders. If the axes lack data or there are more than five peers, use the table and disclose limitations.

## Local candlesticks

Use the following from the project root with an authorized data frame. The source is a short display label. Cite the full URL separately in chat.

```python
from engine.candles import candles
view = candles(symbol, bars, source=source_label, interval="1D", count=90, fmt="html")
print(view["brief"], view["chart"])
```

Supply ascending, unique completed bar timestamps in a pandas DatetimeIndex and lowercase open, high, low, close and volume columns. Naive timestamps are interpreted in IST. Use consistent split and bonus adjustments. Verify the symbol, period, exchange calendar, source, completeness and observation times independently. Interval is a label for the input frequency, with no resampling. Accepted values are 1m, 5m, 15m, 30m, 1h, 1D, 1W and 1M. Request enough history before the visible window for moving averages and RSI. Fewer than 15 closes leave RSI unavailable. The last bar is a historical observation, never evidence of a live connection. Static PNG/PDF exports are disabled; use fmt="html". The cache key includes timestamps, displayed candles, calculated indicators and labels. Keep real charts inside reports/.


## Automatic support and resistance

Use engine.technical_analysis.technical(bars) for text-only requests and engine.candles.candles for a chart. Both calculate levels on the full ordered history before cropping. Use level_brief(close, support, resistance) for concise text. For each timeframe verify at least 21 consecutive completed bars with consistent high and low adjustments. The previous 20 bars define the levels. Compare the latest close against those boundaries. Never treat a wick crossing as a closing breakout. The horizontal overlays describe the latest range only. Omit unreliable levels and explain missing history. They do not establish future execution prices.

## Developer setup

These commands are optional. Codex can perform the setup for you. From the project root on Linux or macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m engine.demo
python -m pytest -q
```

On Windows PowerShell use `py -m venv .venv` and `.\.venv\Scripts\Activate.ps1` for the first two steps. For Rust, use the following in the activated environment:

```bash
cargo test --manifest-path native/Cargo.toml --offline --locked
python -m engine.build_native
export ATLAS_RUST=1
python -m pytest -q
python -m engine.benchmark
python -m engine.bench_cpu
```

On PowerShell replace the export line with `$env:ATLAS_RUST="1"`. Set the value to `0` to disable automatic acceleration. Only load a library compiled from trusted source. Rebuild after upgrades and restart long-running Python sessions.

## Batch stock screening

Pass an iterable of dictionaries to `engine.screener.screen(candidates, limit=5, backend="auto")`. Each row needs an exchange-qualified `symbol`, `components` containing the configured opportunity grades from 0 to 100, an authorized `quote` with INR price, timestamp, source and verification status, plus boolean `complete` and `critical` review outcomes. Document the evidence behind every grade. Normalize valuation and growth against suitable peers before screening mixed industries. Use `backend="rust"` to require the native library. Results include the backend, eligible count, shortlist and excluded symbols with reasons. The scoring engine consumes supplied research and quotes.
