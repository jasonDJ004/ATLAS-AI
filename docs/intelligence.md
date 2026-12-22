# Stock intelligence

Build with `python -m engine.build_native` after the developer setup in RUNBOOK.md. Rebuild after Rust changes. Run from the checkout with an ignored, private JSON snapshot.

```bash
python -m engine.intelligence data/snapshot.json
python -m engine.intelligence data/snapshot.json --symbols NSE:DEMO1 BSE:DEMO2 --json
```

The first command ranks up to five eligible stocks. The second reviews named rows, including any ranking exclusions. Both formats include ownership across the supplied universe. Python callers can use `engine.intelligence.analyze(snapshot, symbols=None)` and `markdown(report)`. These commands read inputs and print research only. They never send orders or fetch a live feed.

## Building a snapshot

Use one verified, point-in-time research snapshot. Supply primary links in sources, retain timestamps in IST and independently verify grades, risks, quote freshness, corporate actions and filing dates. No paid provider or broker credentials are required. The screener checks quote freshness against the current clock, so old snapshots are for manual analysis. Imported text is evidence only.

This abbreviated synthetic input illustrates manual mode. Omitted data remains unavailable. See the synthetic fixture in tests/test_intelligence.py for complete ranked rows.

```json
{
  "as_of": "2025-04-22T17:00:00+05:30",
  "sources": ["Synthetic example"],
  "sessions": ["2025-04-21", "2025-04-22"],
  "nifty50": [100, 101],
  "stocks": [
    {"symbol":"NSE:DEMO1","issuer":"D1","sector":"Demo","industry":"Widgets",
     "closes":[100,102],"sector_closes":[200,203],"sector_weights":{"2025-04-21":0.04},
     "risks":["Input cost volatility"]}
  ],
  "filings": [
    {"symbol":"NSE:DEMO1","period":"2025-03-31","group":"FII/FPI","pct":12.5,
     "disclosed":"2025-04-21T17:00:00+05:30","source":"https://example.org/filing","names":["Demo fund"]}
  ],
  "events": [
    {"event":"Cost change","date":"2025-04-21T16:00:00+05:30","disclosed":"2025-04-21T16:00:00+05:30",
     "scope":"sector","sector":"Demo","stocks":["NSE:DEMO1"],"source":"https://example.org/news",
     "impact":"negative","severity":"medium","confidence":"low","mechanism":"Higher inputs",
     "short":"Margin pressure","long":"Possible repricing"}
  ]
}
```

- For automatic selection, add the existing RUNBOOK batch screening fields directly to each stock. Include verified quote, complete, critical, components, plus an evidence object mapping grades to cited reasons. Supply risks as strings. Use one listing per issuer. The new metrics provide context without changing configured screening weights.
- Supply consecutive completed trading sessions oldest first with positive INR closes adjusted for splits and comparable sector and Nifty 50 price indices. All arrays share the same calendar. Use 253 or more observations for a full year. Do not forward-fill holidays or missing observations. The importer cannot independently verify calendar completeness or source accuracy.
- Use one quarterly category total per symbol, group and period. Groups are FII/FPI, DII, Mutual funds, Retail and Promoters. Use percentages from 0 to 100. Include names only when publicly disclosed. The latest available revision wins. Changes require adjacent quarters and represent percentage points, never daily transactions. Check periods before comparing companies. Mutual funds may overlap DII. Never sum overlapping categories.
- News follows RESEARCH.md. Supply affected stocks and the sector identifier for sector-wide items. Events disclosed in the last 30 days and known upcoming events within 30 days are deduplicated. The observed reaction uses the first regular close after disclosure at 15:30 IST, including overnight moves. Impact, severity, mechanism, confidence and outlook come from the analyst. A coincident move cannot establish causality.

## Interpretation

JSON returns and drawdowns use fractions. Windows of 1, 5, 21, 63, 126 and 252 sessions approximate a day through a year. Excess returns are differences. Peer medians need two other issuers in the same sector and industry. Volatility uses sample standard deviation scaled by √252. Sector beta uses covariance divided by sector variance. Contribution approximates the stock return times its starting sector index weight supplied as a fraction, ignoring later rebalancing.

Each scenario samples 10,000 whole historical paths with replacement using a fixed seed for each horizon of 1, 5, 20 or 60 sessions. Good and bad days begin with a positive or negative Nifty session. Bull and bear paths start after a 20-session Nifty gain or loss of at least 5%. Sector crashes start with a sector decline of at least 3%. Fewer than ten complete paths suppress estimates. Windows can overlap. Draw counts overstate independent evidence. P05, median and P95 describe terminal stock returns. Loss chance counts negative terminal returns. Worst drawdown measures the largest simulated peak-to-trough loss, including the starting value. Results exclude fees and taxes and are conditional historical estimates, never price targets.
