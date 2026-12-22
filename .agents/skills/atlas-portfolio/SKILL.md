---
name: atlas-portfolio
description: Run private portfolio accounting, SENTINEL risk/stress tests, Monte Carlo simulation (10k STANDARD / 100k-1M DEEP), Indian tax estimates, transaction costs, and WHAT-IF checks. Use for portfolio reviews, crash scenarios, rebalancing, or tax-aware exit sizing.
---

# ATLAS Portfolio Risk & Tax Review

Research only. Keep all personal holdings, CSVs, and memory local and gitignored. Never upload private data to public searches or Sheets. Always use `ATLAS_RUST=1 .venv/bin/python`.

## 1. Pre-Flight Accounting
1. Run `engine.session.initialize()` on first use to ensure private templates exist.
2. Load latest holdings, transactions, watchlist, profile, original theses, and warnings.
3. Separate **cash** from investable budget; note **protected symbols** (cannot propose selling), horizon, and tolerance.
4. Reconcile unsettled positions without double counting.

## 2. Rust-Accelerated Simulation & Risk Checks
- **STANDARD**: `10,000` Monte Carlo paths; **DEEP**: `100,000` (up to `1M` when requested and feasible).
- Verify backend field (`rust` vs Python fallback) and disclose if fallback occurs.
- Use `engine.history_store.portfolio_prices` with approved adjusted data for all holdings and alternatives. Run `engine.what_if.compare(..., prices=prices, model="historical")` to share 21-session blocks across choices. Disclose coverage and model limits. See `docs/historical-scenarios.md`.
- Key entrypoints:
  - `engine.native_stats.concentration_metrics(values, cash=...)`
  - `engine.native_stats.stress_shocks(values, shocks, cash=...)`
  - `engine.native_stats.tail_metrics(losses, confidence=0.95)`
  - `engine.native_stats.mc_simulate(mean, root, weights, cash=..., paths=10000, seed=42)`
  - `engine.native_stats.tx_costs(quantity, price, rates)`
  - `engine.native_stats.position_size(...)`
  - `engine.tax_india.estimate_sale_tax(lots, sell_qty, sell_price, sell_date, prior_ltcg_ytd=..., stcg_rate=..., ltcg_rate=..., ltcg_exemption=..., fees=...)`

## 3. Mandatory Judge & Trade Gates
- Run **WHAT-IF** (including A/B/cash comparison for buys) before any trade proposal.
- Run **`atlas-judge`** (`engine.judge.assess_decision(...)`) on every proposed BUY/REDUCE/SELL/rebalance before delivery.
- Never propose selling protected holdings; critical SENTINEL warnings veto buys; missing/stale marks require `WAIT FOR DATA`.
- For full reports use the 9 numbered sections from `AGENTS.md` and embed `engine.visuals.stress(..., fmt="html")` as a live 2D HTML view (no static images/PDFs).
