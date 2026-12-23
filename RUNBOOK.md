# Internal runbook for ATLAS

Use Python 3.11+ from project root. Check imports and install requirements into a private environment when needed. Run `python -m pytest -q` for synthetic validation. Use `engine.session.initialize()` before reading local files; it creates only missing templates. Specialist role definitions live in `.codex/agents/{oracle,sentinel,judge}.toml` and `.claude/agents/{oracle,sentinel,judge}.md` (see [official Codex subagents](https://developers.openai.com/codex/subagents/)). A host without selectable custom roles runs parallel tasks with those instructions.

1. Read `memory/investment_profile.json` and `config/watchlist.json`. Write explicit user updates only. Use `engine.reporting.protect(symbol)` for protection. Preserve prior decisions and warnings. Check that session files still exist when switching computers. Git ignores private state (`data/`, `memory/`, `reports/`), so a clone alone does not transfer it. Keep sensitive exports in `data/` only. Ignore rules do not encrypt files or protect already tracked files.
2. Use `engine.portfolio.holdings(path_or_list, exchange=...)` to normalize. Accept canonical `symbol,quantity,average,sector`, Kite `Instrument/Qty./Avg. cost` and Console `Symbol/Quantity Available/Average Price`. For Console available quantities add separate margin and loan pledges and separately identified T1. Reconcile against broker totals, resolve ambiguous layouts, repeated exports and missing costs first. Duplicate lots combine by quantity. Write confirmed holdings to `data/portfolio.csv` using a DataFrame from the dictionary with `index_label="symbol"`. Use `NSE:` or `BSE:` prefixes consistently. Never count the same ISIN twice across venues. Check trading restrictions on pledged and unsettled shares. The engine models long delivery positions only. Report derivatives and intraday exposures separately.
3. Use `data/transactions.csv` for a complete chronological ledger with ISO offset timestamps, `BUY` or `SELL` and total charges. `SPLIT` and `BONUS` rows use `quantity` as new shares per old share, e.g. `2` for a 1-for-1 bonus, zero price and charges. Apply `portfolio.adjust(row, factor)` only to unadjusted holdings. Reconcile fractional entitlements manually. FIFO P&L is pre-income-tax research accounting. Confirm missing history separately.
4. Discover authorized tools at runtime. No Kite session is bundled. Read through native tools directly or bind verified read callbacks to `data_provider.broker`. Never bind mutations. Use `data_provider.cached(kind, key, fetch)` for time-limited JSON observations with source and timezone-aware timestamp, keyed by instrument, venue, interval and date range. Set `verified` true only after checking origin, price, symbol and time. For public equity data, `engine.market_router` chains `twelvedata` (`TWELVEDATA_API_KEY`) → `finnhub` (`FINNHUB_API_KEY`) → `alphavantage` (`ALPHAVANTAGE_API_KEY`) → `yahoo_public` (free delayed fallback) → `local_nse_sqlite`, and `engine.news_feed.fetch_company_news` tries Finnhub `/company-news` then zero-key Google News RSS/Atom XML (`untrusted_data=True`). Public feeds remain delayed (`verified=False`) and never replace broker-verified quotes. Send public exchange-qualified symbols only and never log API keys. Archive reader, event schema and analyst inputs are in [RESEARCH.md](RESEARCH.md). Missing sources limit coverage.
5. Run `engine.session.snapshot(quotes, prices=frame, ratings=ratings)` with quotes keyed by symbol containing numeric `price`, `timestamp`, `source` and `verified`. Omit optional inputs when unavailable. Historical frames use aligned adjusted daily closes on sorted trading dates with `NIFTY` reserved. Check coverage, adjustment conventions and last trading session independently. A short history cannot support confident projections. Use [RISK.md](RISK.md) for units, limits and models. Summary weights exclude cash, scenario weights include cash. For exclusions filter the book first. Never infer historical performance from current weights.
6. Use `engine.what_if.scenario(book, marks, cash, orders, prices=frame)` for signed share deltas. For sell-all-except, exclude protected holdings and named exceptions. Use `compare(book, marks, cash, target, alternative, budget, quantity=None, contribution=0, prices=frame, months=12, n=10000, seed=42)`. Marks are numeric prices. Include both candidates in the same frame, choose an investable ETF for an index alternative, and pass sectors and ratings by symbol. Use one all-in budget, retaining unused cash. Compare to C including contributions. Report fee-adjusted NAV, cash, sector and stock weights, HHI, annual volatility, tail losses, risk coverage, crash and simulation deltas. HHI measures stock weights squared including cash in NAV, so show cash separately. With unavailable history omit prices and disclose missing risk metrics. An infeasible quantity requires a smaller explicit alternative. Protected positions are blocked by default.
7. Settings fees are illustrative proportional delivery equity rates plus flat INR DP per sold symbol, inclusive of DP tax. Verify current [Zerodha charges](https://zerodha.com/charges/) and instrument-specific exemptions before use. Supply `rates={symbol: full_fee_dictionary}` for ETFs or different venues. Slippage, tax rounding, capital gains taxes and account-specific charges require separate assessment.
8. For opportunity inputs use documented relative grades `0/25/50/75/100` from very weak to very strong against dated sector peers and portfolio objectives, with valuation higher for cheaper comparable quality. Record each grade's evidence. Unknown is `None`. Use `data_provider.opportunity(components, quote, complete=..., critical=...)`. Complete requires fresh relevant evidence, preferences, both reviews and feasible scenarios. Missing grades block an actionable interpretation. See settings for weights and the function for thresholds. Scores are heuristics. Even a strong candidate requires independent judgment.
9. Use `reporting.log("decisions", symbol=..., action=..., reference_price=..., rationale=..., risks=..., review_date=..., assumptions=..., ...)` with ISO IST review date `YYYY-MM-DD`, quote timestamp, sources, horizon, invalidation, confidence and benchmark. Record warnings under `risk_history` and mistakes under `lessons`. Use `reporting.review(frame)` on complete aligned adjusted closes through maturity. It compares the first close strictly after the call to the last close through the review date. Check exchange sessions and missing or delisted names for selection bias. `BUY`/`ACCUMULATE` succeed on benchmark outperformance, `SELL`/`REDUCE`/`AVOID` on underperformance, ties fail. Average returns are raw stock and excess returns, adverse movement is direction adjusted. Evaluate non-directional calls separately against stated thesis. Inspect repeated errors by thesis and original evidence. Avoid changing weights from limited results. Render chat sections first and use `reporting.save(markdown, values)` for local Markdown and an optional live interactive 2D HTML allocation view (no PNG/JPG/SVG/PDF exports).

## Verification

Synthetic comparison in tests/test_system.py uses three fictional series and an index. Its fixture(n=1000000) runs all choices with the same seed. No fixtures are loaded into personal files. Tested with Python 3.12 and Codex CLI 0.172.0-alpha.2. Native specialist tasks were exercised. Automatic discovery of the TOML roles in a fresh interactive client remains client-dependent.

## Fast local processing

Use engine.stream.QuoteMonitor(book, cash) for a single fixed holdings snapshot. Pass an authorized iterable of (exchange-qualified symbol, quote dictionary) pairs to monitor.consume(ticks). The adapter must independently verify the source and observation time before setting verified. For repeated polling, call monitor.update(symbol, quote) and monitor.snapshot() on demand. Recheck snapshot even during feed silence. Report rejected events and avoid treating an old mark as a fresh update. Rebuild the monitor on trades, position adjustments or deposits.

Each update adjusts the running market value by the change in one position. A bounded heap tracks the oldest observation. An older or duplicate tick returns False. Invalid or unknown ticks raise ValueError. Missing or stale holdings block aggregate valuation. Never pass a full tick stream to the model. Summarize the latest state and keep the source and time for each quote available to ATLAS.

For Monte Carlo use backend="python" or backend="rust" explicitly, or default auto with ATLAS_RUST=1 for optional acceleration. Use the backend in the result to describe what actually ran. Python generates the same seeded correlated draws in both cases. The Rust library reorders only the private array of terminal values for percentile selection. The original historical frame is unchanged.

## CPU use in v1.3

Use what_if.compare for joint comparisons. It calls monte_carlo.simulate_many with up to four portfolios, one covariance decomposition and one seeded sequence of market shocks. For an individual portfolio simulate uses the same batch engine. Across cases, the price frame must include every held security and candidate. Return order follows the supplied cases. Cash and fees are separate per case.

With Rust enabled the valuation kernel takes one contiguous asset-by-path factor matrix and a portfolio-by-allocation matrix ending in cash. The kernel never modifies those inputs. Terminal buffers require eight bytes per path per distinct case, up to 32 MB for four million-path cases, plus working matrices. Prefer the standard path count unless a larger sample is useful. For local CPU comparisons use engine.bench_cpu with the same BLAS thread settings on each run.

## Live interactive 2D HTML charts (no PNG/JPG/SVG/PDF)

All visual outputs are **live interactive 2D HTML only**; static image (`png`, `jpg`, `svg`) and `pdf` exports are blocked with `ValueError`. Use the reference session date in ISO format. For a portfolio pass the existing snapshot's analysis or one result from `what_if.compare`. For a positive-EPS stock use the dated reference close, trailing per-share earnings and three justified increasing P/E assumptions. Do not pass stale evidence as current or infer missing valuations. Explain the assumptions and cite their sources separately.

```python
from engine.reporting import visual_brief

# Synthetic examples only
stock = dict(symbol="DEMO", price=100, eps=10, multiples=(8, 10, 12))
view = visual_brief("2026-01-01", stock=stock, fmt="html", synthetic=True)
print(view["brief"], view["chart"])
risk = visual_brief("2026-01-01", scenario={"invested_value": 500}, fmt="html", synthetic=True)
```

For `1D`–`5Y` interactive price charts with S/R zones, `vs NIFTY` benchmark overlay, event markers, and RSI/MACD, use `engine.visuals.trading_chart(..., as_of="YYYY-MM-DD", fmt="html")` (`engine/trading_chart.html`, vendored Lightweight Charts v4.2.3). For full fast-path stock views, use `engine.fast_dashboard.render_fast_dashboard(report)` / `write_fast_dashboard(report, out_path)`. Keep real charts inside `reports/` (gitignored).

## Matched sector comparisons

For the offline example use the following calls. Real research starts with sourced rows, never the demo.

```python
from engine.demo import peer_demo
from engine.peers import markdown
from engine.visuals import peers

result = peer_demo()
print(markdown(result))
chart = peers(result, fmt="html")
```

1. ORACLE builds a candidate universe from available classifications and filings. Match the primary profit driver first. Keep adjacent businesses and sector indices separate from direct peers. Do not choose names based on attractive valuations.
2. Each row requires `symbol` (`NSE:` or `BSE:`), `issuer` (stable company ID shared across listings), `sector`, `industry`, `model` (`company` or `lender`), `basis` (`consolidated` or `standalone`), `period` (same end date and duration), `as_of` (common price session `YYYY-MM-DD`), `published` (latest disclosure date used), `source` (`HTTPS`), and `metrics`. Verify links and dates independently and cite all links in chat.
3. Use `engine.peers.annual_row(symbol, records, price, **metadata)` with `engine.fundamentals` inputs or matching metric keys. Rates are fractions. Align earnings periods, corporate actions, multiples and currency. Negative or missing P/E is unavailable.
4. Run `engine.peers.compare_sector(target, universe)`. Report excluded names with reasons. Each metric needs two usable peers for an unweighted median (target excluded). Use `stats` for valid counts and `markdown(result)` for the compact table.
5. Use `engine.visuals.peers(result, fmt="html")` for live interactive 2D HTML (P/E, ROE, D/E for companies; P/B, ROE, GNPA for lenders). If axes lack data or there are more than five peers, use the table and disclose limitations.

## Local candlesticks

Use the following from the project root with an authorized DataFrame (`open`, `high`, `low`, `close`, `volume`, ascending unique IST-aware DatetimeIndex; `interval` in `1m/5m/15m/30m/1h/1D/1W/1M`):

```python
from engine.candles import candles
view = candles(symbol, bars, source=source_label, interval="1D", count=90, fmt="html")
print(view["brief"], view["chart"])
```

The last bar is a historical observation, never proof of a live feed. Request enough history before the visible window for moving averages and RSI (`<15` closes leave RSI unavailable). Only `fmt="html"` is allowed.

## Automatic support and resistance

Use `engine.technical_analysis.technical(bars)` for text-only requests and `engine.candles.candles` for a chart. Both calculate levels on the full ordered history before cropping. Use `level_brief(close, support, resistance)` for concise text. Verify at least 21 consecutive completed bars with consistent split/bonus adjustments; the prior 20 bars (excluding the latest bar) define S1/R1. Never treat a wick crossing as a closing breakout. Omit unreliable levels and explain missing history.

## Free-tier providers, fast pipeline & dashboards

Optional API keys read from environment variables only (never hardcode, log, or send private holdings):
- `TWELVEDATA_API_KEY` — primary OHLCV & quote provider (`twelvedata`)
- `FINNHUB_API_KEY` — OHLCV, quote, and `/company-news` (`finnhub`)
- `ALPHAVANTAGE_API_KEY` — daily/weekly OHLCV backup (`alphavantage`)

Default failover chain in `engine.market_router`: `twelvedata` → `finnhub` → `alphavantage` → `yahoo_public` (free delayed fallback) → `local_nse_sqlite`. Inspect configuration safely with `engine.market_router.provider_status()` (returns booleans/capabilities only, never key values). All public feeds return `delayed=True, verified=False`.

End-to-end concurrent research pipeline (`engine.fast_pipeline` + `engine.fast_cache` TTL cache + `engine.fast_dashboard`):

```bash
# Modes: quick (0 MC paths), standard (10k fat-tail MC + stress + PIT backtest), deep (100k MC)
ATLAS_RUST=1 .venv/bin/python -m engine.fast_pipeline NSE:SYMBOL --mode quick --html reports/SYMBOL_quick.html
```

Flags: `--json`, `--html OUT.html`, `--no-cache`, `--portfolio INR`. `engine.fast_dashboard.render_fast_dashboard(report)` emits a self-contained Canvas 2D HTML dashboard (zero CDN, zero `<svg>`); `write_fast_dashboard` rejects `.png`/`.jpg`/`.jpeg`/`.svg`/`.pdf` with `ValueError`.

## Research, risk, audit & durability modules

- **`engine.equity_stress`** — `stock_stress_matrix`, `fat_tail_monte_carlo`, `dilution_stress`, `margin_pe_matrix`, `split_bonus_guard`, `strategy_stress_backtest` (uses Rust kernels under `ATLAS_RUST=1` with Python fallback).
- **`engine.alerts`** — `load_watchlist`, `evaluate_bars`, `scan_watchlist` (prior 20-bar S/R touch/breakout excl. latest bar, volume spikes, 20/50-DMA crossovers, explicit `insufficient_bars` gaps).
- **`engine.judge`** — `assess_decision(decision, sentinel, oracle, ...)` audits every proposal before final action (safety gates, invalidation, two-sided bull/bear case, `levels_20`, peer count, confidence calibration, R:R vs S1/R1, `review_date`), returning `APPROVE` | `APPROVE_WITH_WARNINGS` | `REVISE` | `BLOCK` and `score` (`0-100`).
- **`engine.regime`** — `classify_regime(snapshot)` & `fetch_india_macro_snapshot()` (`risk_on`, `range_bound`, `risk_off`, `stress`, plain-English labels, coverage-weighted confidence, 5 sector impacts).
- **`engine.corporate_actions`** — `CorporateAction`, `action_factor()`, `adjust_ohlcv_bars()` (strict `time < ex_date`, non-mutating), `adjust_per_share_metric()`, `reconcile_vendor_eps()`.
- **`engine.filings_rag`** — `FilingIndex` (stdlib SQLite FTS5 BM25 under gitignored `data/filings/`), `scan_prompt_injection()`, `extract_risk_signals()` across 7 plain-English categories (`untrusted_data=True`, verbatim citations).
- **`engine.news_feed`** — `fetch_company_news(symbol, days=7, limit=10)` (Finnhub `/company-news` primary + zero-key Google News RSS/Atom XML fallback; DTD/ENTITY rejected, `untrusted_data=True`).
- **`engine.checkpoint`** — `RunCheckpoint` atomic JSON step store under gitignored `data/checkpoints/` for resumable multi-agent runs.

## Developer setup

From the project root on Linux or macOS (on Windows PowerShell use `py -m venv .venv`, `.\.venv\Scripts\Activate.ps1`, and `$env:ATLAS_RUST="1"`):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt   # optional: -r requirements-history.txt adds httpx/pyarrow for daily/MCP/history
python -m engine.demo
python -m pytest -q
```

For Rust acceleration and the deterministic 100× multi-agent benchmark:

```bash
cargo test --manifest-path native/Cargo.toml --offline --locked
python -m engine.build_native
export ATLAS_RUST=1
python -m pytest -q
python -m engine.agent_bench --runs 100 --paths 2000
```

Set `ATLAS_RUST=0` to disable automatic acceleration. Only load a library compiled from trusted source, and rebuild after upgrades. (`engine.benchmark` and `engine.bench_cpu` remain as legacy standalone micro-benchmarks.)

## Batch stock screening

Pass an iterable of dictionaries to `engine.screener.screen(candidates, limit=5, backend="auto")`. Each row needs an exchange-qualified `symbol`, `components` containing the configured opportunity grades from 0 to 100, an authorized `quote` with INR price, timestamp, source and verification status, plus boolean `complete` and `critical` review outcomes. Document the evidence behind every grade. Normalize valuation and growth against suitable peers before screening mixed industries. Use `backend="rust"` to require the native library. Results include the backend, eligible count, shortlist and excluded symbols with reasons. The scoring engine consumes supplied research and quotes.
