# ATLAS AI

## Description

ATLAS AI is a research-only workspace agent for Codex, Claude Code and Google Antigravity for Indian stocks and ETFs. It combines dated market evidence, technical charts, sector comparisons and portfolio simulations in one answer. It supports NSE and BSE securities, reports in INR and IST, and uses an optional local Rust accelerator for large simulations.

[Download the latest release](https://github.com/jasonDJ004/ATLAS-AI/releases/latest) · [Setup and optional Rust](RUNBOOK.md#developer-setup) · [Privacy](SECURITY.md)

## Get started

1. Download **Source code (zip)** and extract it into a private folder.
2. Open the folder containing `AGENTS.md` in your preferred client. Use Python 3.11+.
3. Paste this request into chat.

> Read AGENTS.md, set up a virtual environment with requirements.txt and show the offline candlestick demo.

## Daily portfolio brief

Ask **“Atlas, give me my daily brief.”** See unrealized gains and losses, which positions drove the latest move, sector weights and potential loss under a market drop. Check watchlist alerts, market movers, unusual volume and your upcoming events in the same view. Use `python -m engine.daily`, the `daily_brief` MCP tool or the authenticated `/daily` dashboard. [Set up holdings and alerts](docs/daily.md).

## Choose a client

| Client | How to start | Specialist reviews |
| --- | --- | --- |
| Codex | Open the repository root and start a chat | Native agents in `.codex/agents/` |
| Claude Code | Start `claude` from the repository root. `CLAUDE.md` imports the shared instructions | Native project subagents in `.claude/agents/` |
| Google Antigravity | Open the repository as a workspace. The rule in `.agents/rules/atlas.md` directs the assistant to the shared instructions | Native delegation when available. Otherwise ATLAS runs the two reviews in the main conversation and discloses the fallback |

All three use the same Python engine, optional Rust acceleration and local reports. Data and broker tools depend on the client and its permissions. [Claude Code subagents](https://code.claude.com/docs/en/sub-agents) · [Antigravity rules](https://antigravity.google/docs/rules-workflows)

## How the agents work

| Agent | Role |
| --- | --- |
| ATLAS | Runs the conversation, checks portfolio constraints, delegates research, runs calculations and writes the final answer |
| ORACLE | Verifies prices, history, filings and announcements, selects comparable companies and explains business developments |
| SENTINEL | Challenges the investment case and checks leverage, concentration, liquidity, downside and portfolio fit |

1. **Build one dated snapshot.** ATLAS identifies the security and timeframe, checks available market sources and reads relevant holdings, cash, budget, horizon, risk tolerance and protected positions.
2. **Research in parallel.** ORACLE checks sources and business relevance. SENTINEL independently reviews downside and portfolio exposure. Simple questions stay in the main conversation.
3. **Compare.** Match companies by industry, reporting period and accounting basis. Discuss why a stock trades above or below its peers and identify missing evidence.
4. **Simulate.** WHAT-IF compares the proposed purchase, an eligible alternative and cash against the current portfolio. It accounts for whole shares, estimated charges and contributions. It uses shared market paths across choices and checks cash limits and protected holdings.
5. **Report.** ATLAS leads with the decision, dated prices, key risks and source links. It includes live interactive 2D TradingView-style HTML charts (no PNG/PDF exports). Critical evidence gaps lead to **WAIT FOR DATA**.

| Mode | Scope |
| --- | --- |
| Quick | Prices, recent developments, support and resistance, and major risks |
| Standard (default) | Both specialist reviews, valuation, portfolio risk and 10,000 simulation paths when relevant |
| Deep | More extensive research and stress scenarios, typically 100,000 paths when relevant, with up to one million on request when feasible |

## Automatic support and resistance

![Synthetic daily candles showing support at ₹122.85 and resistance at ₹135.37](docs/candles-demo.png)

Ask **“Atlas, analyze NMDC.”** ATLAS includes the latest dated close and two reference levels in the answer and on the chart.

| Level | Calculation | Chart |
| --- | --- | --- |
| Support | Lowest low of the previous 20 bars | Green dashed line |
| Resistance | Highest high of the previous 20 bars | Red dotted line |

In the fictional example above, ₹129.40 closed inside the ₹122.85–₹135.37 range. ATLAS excludes the latest bar when setting the levels so a close outside the range is visible. It needs 21 completed bars. Daily bars are the default. These levels are reference points, not trade signals.

## What to ask

| Request | Result |
| --- | --- |
| “Compare NMDC with other iron-ore miners.” | Matched peers, valuation differences and risks |
| “Show a 15-minute chart with RSI.” | Candles, levels, moving averages and volume when matching data is available |
| “What if I buy five shares?” | Costs and portfolio changes versus an alternative and cash |
| “Show a 30% market crash heatmap.” | Estimated loss in rupees with cash held flat |

## Data, portfolio and privacy

- **Market data** comes from available authorized sources or user-provided files. Check each quote's timestamp and exchange. The offline demo uses synthetic prices and holdings.
- **Portfolio setup** accepts a redacted Zerodha holdings CSV or manually entered positions. Confirm quantities and average cost, then specify available cash separately from your budget. Provide your horizon and risk preferences so ATLAS can personalize comparisons. Say “Atlas, protect TATASILVER from suggested selling” if appropriate.
- **Kite MCP** can supply authorized read-only holdings, positions, funds, quotes and history when the tools are available. The agent runs in research-only mode. Live feeds depend on the connection and available permissions.
- **Private state** lives in `data/`, `memory/`, `reports/` and `config/watchlist.json`. These files can contain plaintext financial records and are excluded from Git. Keep your workspace private and credentials out of chat and project files. [Privacy guide](SECURITY.md)

## Local engine and verification

Python handles finance calculations. Optional Rust code accelerates portfolio valuation and statistics in Monte Carlo runs. Python remains available as a fallback. Candlesticks, sensitivity heatmaps, peer bars, and multi-agent benchmarks render as live interactive 2D HTML (PNG/PDF exports are disabled). [Developer setup and Rust build](RUNBOOK.md#developer-setup)

The workspace validation passed **384 Python tests with Rust and MCP enabled and 135 Rust tests**, including **201 synthetic trading cases** for buys and sells, fees, contributions, crash exposure, cash and position limits, protected holdings and quote freshness. These cases exercise calculation and decision logic using known inputs. [Trading simulation tests](tests/test_trading_simulation.py)

Run tests from the project folder after installing the dependencies.

```bash
python -m pytest -q tests/test_trading_simulation.py
python -m pytest -q
```

[Research sources](RESEARCH.md) · [Risk models](RISK.md) · [Agent instructions](AGENTS.md) · [Technical guide](RUNBOOK.md)

## Screen a list of stocks

> Atlas, shortlist the top three from NMDC, Coal India, Tata Steel, JSW Steel and Vedanta. Explain the ranking and show any exclusions.

The screener ranks a supplied universe using the configured opportunity weights for fundamentals, valuation, growth, technicals, intelligence and suitability. ATLAS gathers and grades evidence first. The Rust backend scores eligible rows and sorts them in one call. Stale or unverified quotes, incomplete reviews and critical risk flags exclude a candidate. The result is a research shortlist. [Screener input format](RUNBOOK.md#batch-stock-screening)

Build the local Rust library with `python -m engine.build_native`. Screening uses it automatically when available and otherwise uses Python.

## Rust stock intelligence

[Stock intelligence guide](docs/intelligence.md) covers automatic shortlists, manual review, sector and peer comparisons, investor disclosures, news reactions and historical scenarios. Requires the native build. On Codex Cloud x86-64 use [installation](docs/cloud-install.sh) and [session activation](docs/cloud-start.md).

## Connect via MCP

[Set up the ATLAS MCP server](docs/mcp.md) for desktop Kite OAuth, direct Kite Connect reads or authenticated multi-user HTTP. Get on-demand quotes, daily candles, holdings, positions and funds, then run Rust-backed stock research. No orders are exposed. Live access requires an authorized broker connection.

## International stock quotes

[Connect Google Finance through Sheets](docs/google-finance.md) to read a watchlist or request up to 25 supported exchange-qualified symbols at a time. Quotes include local currency, trade time and reported delay when available. These are indicative data. The NSE/BSE screener still requires verified quotes.

## Interactive charts

Use [market_chart in chat or the ATLAS web page](docs/charts.md) for interactive 2D comparisons. Choose Session, 1D, 5D, 1M, 6M, 1Y, 3Y, 5Y or MAX and compare up to three benchmarks. The chart checks the Google watchlist or broker for quotes every minute while visible. Longer histories require authorized daily candles or imported closes.

## Historical stock database and Google setup

[Install market data](docs/market-data.md) with `bash setup-market.sh`. Load official NSE equity reports, opt into a community archive, or import authorized CSVs. The desktop MCP server reads local history through stored_prices and market_chart. A separate Google sign-in helper creates a personal watchlist. Each user supplies their own Google authorization.
