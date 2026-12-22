# Historical scenarios and one-second monitoring

Ask ATLAS **“Replay the largest rises and falls in Infosys, Nifty IT and the Sensex. What happened over the next five sessions? Did the model beat a simple baseline?”**

ATLAS reports actual coverage, historical cases, ranges of outcomes and errors on later dates. The daily study runs locally. The optional one-second monitor learns only from a separate, authorized quote session.

## Load historical prices

Use the [Python setup](../RUNBOOK.md#developer-setup) first. Each import replaces the saved study for that ticker in the private `data/history/` directory. Keep any originals separately. A study is limited to 25 calendar years ending at the last stored session. A later cutoff cannot add missing sessions.

### Your own adjusted data

Supply a CSV with a header of `date,stock,sector,market`. Use chronological, unique YYYY-MM-DD trading dates, positive corporate-action-adjusted stock closes, and comparable sector and broad market index levels. Prefer total return indexes for dividend-adjusted stocks. Include dates missing from one source and leave its cells blank. Check the exchange calendar, corporate actions and delistings yourself. Raw NSE bhavcopy closes from the daily dashboard are unsuitable for this import.

```bash
python -m engine.history_store NSE:INFY --adjusted-csv data/infy.csv \
  --sector NIFTY_IT --market SENSEX --source "Name and date of your licensed dataset"
```

### Optional personal research archive

Read [Aswin V's noncommercial license](https://github.com/aswinv90/indian-market-historical-data/blob/4edb5f4e72a9ef3817e5cf17824736c073d1be20/LICENSE) before opting in. The [archived snapshot](https://github.com/aswinv90/indian-market-historical-data/tree/4edb5f4e72a9ef3817e5cf17824736c073d1be20) is a third-party research source. Verify it before relying on results. The license restricts commercial use. The repository contains no copies of its price files.

```bash
python -m pip install -r requirements-history.txt
python -m engine.history_store NSE:INFY --personal-archive
```

The importer sends the requested public ticker and index names to GitHub, retrieves adjusted prices and saves the license alongside the local study. The [symbol map](../engine/history_store.py) covers selected NSE stocks in IT, banking and pharmaceuticals. The broad benchmark defaults to the Sensex for its longer history. Use `--market NIFTY_50` during archive import to change it. For other sectors, exchanges or mappings, use your own CSV. Classifications are fixed proxies and do not establish historical index membership.

Downloads use a pinned snapshot for reproducibility. Pass `--revision` with a reviewed full 40-character commit ID to import an updated snapshot. There is no automatic download or public redistribution. Adjusted histories may reflect later revisions. Historical cutoffs cannot reconstruct earlier versions of the source files.

## Run the study offline

```bash
python -m engine.history_store NSE:INFY --horizon 5
python -m engine.history_store NSE:INFY --as-of 2020-03-23 --horizon 20
```

In [MCP](mcp.md), call `historical_scenarios` with `symbol`, optional `horizon` (1, 5 or 20 sessions) and optional `as_of`. Desktop mode uses the local directory. In HTTP mode the operator must bind `"history": {"directory": "/private/user-a/history"}` separately for each authorized user. Only use data licensed for that deployment.

- **Coverage** gives first and last dates and observation counts for each series. A missing close or a gap exceeding five calendar days breaks affected return windows. Shorter gaps common to all sources can go undetected.
- **Events** show the prior-close move and subsequent return for selected Indian sessions, including election results and the COVID-19 sell-off. ATLAS also finds the three largest rises and falls per series. Dates provide context. The study does not establish causality.
- **Shocks** summarize sessions with a move of at least 2% in either direction. The same-day median uses all three series together. The subsequent stock distribution uses available stock outcomes after the trigger and requires ten samples. These windows may overlap.
- **Similar periods** compare one-day returns, five-session momentum and 20-session volatility for all three series. ATLAS scales features on earlier examples and selects the 30 nearest cases with non-overlapping outcomes. It needs at least 252 eligible past windows. The 10th, 50th and 90th percentiles describe observed returns. A return of 0.02 means 2%. The share of cases beating the sector or market is a historical frequency.
- **Walk-forward check** uses up to 60 non-overlapping test periods. For each prediction ATLAS uses only training outcomes already known at that close. It compares the mean absolute error of the median forecast with a no-change forecast, and compares up-probability Brier scores with the past frequency of gains. Lower is better. ATLAS requires at least 20 tests and improvement on both measures to report lower errors. This comparison cannot establish future profits or statistical significance. Check how often the central 80% range actually contained the outcome.

## Simulate a portfolio

Ask **“Simulate ₹50,000 in INFY and ₹50,000 in HDFCBANK with ₹10,000 cash over 12 months using saved history.”** Load both symbols first. The `historical_portfolio` MCP tool accepts 1–50 exchange-qualified `values` in rupees, optional `cash`, `months` and `as_of`. Only share amounts with trusted clients. It runs 10,000 trials over the common date range. It rejects interior missing stock closes.

```python
from engine.history_store import portfolio_prices
from engine.monte_carlo import simulate

values = {"NSE:INFY": 50000, "NSE:HDFCBANK": 50000}
prices = portfolio_prices(values)
report = simulate(values, prices, cash=10000, months=12, model="historical")
print(report["start"], report["end"], report["p5"], report["median"], report["p95"])
```

For each simulated month ATLAS samples a joint 21-session return from the observed dates. All holdings and purchase alternatives share the draw. This keeps historical co-movement, including sell-offs and rallies. It assumes static holdings, zero cash yield and independence between sampled blocks. Terminal values miss intramonth losses. See [risk conventions](../RISK.md).

## Monitor a single stock each second

Use the [direct Kite Connect setup](mcp.md#api-and-other-broker-connections) with an authorized quote subscription. The desktop command reads an alias from `ATLAS_ACCOUNTS`. Run only when requested and within the account's quote rate limits. Avoid other polling on the same account.

```bash
python -m engine.seconds NSE:INFY --account personal --seconds 300
```

This requests at most one quote per second for up to 1,800 attempts during normal weekday hours in IST. Provider delays, exchange holidays and connection latency can prevent updates. The loop stops on broker errors or timeout. It measures the price in quote snapshots and cannot reconstruct intervening trades. For an existing authorized one-second feed, call `engine.seconds.SecondMonitor(symbol).update(quote)` on a persistent instance and check `snapshot()` on silence.

The monitor learns up, flat and down transition frequencies over the last 1,800 consecutive-second pairs, conditional on the previous move. It adds one observation per class for smoothing and requires 30 matching transitions. It scores each forecast before learning the result, checks up to 600 recent predictions against the overall frequency and always-flat baselines, and needs 60 scores before reporting lower errors. Missing seconds break the sequence. Late, duplicate and out-of-order samples yield **WAIT FOR DATA**. Probabilities expire one second after observation. No ticks or credentials are written to disk. Daily scenarios do not train the second model.
