# ATLAS AI

ATLAS is a research assistant for Indian stocks and exchange-traded funds (ETFs). It helps you **see what moved your portfolio, compare a stock with its sector, and estimate how a purchase would change your risk**.

Use ATLAS in Codex, Claude Code or Google Antigravity. Your chat client supplies the AI model. This repository supplies the research instructions, financial calculations and interactive charts. **ATLAS cannot place, change or cancel orders.**

[Try the demo](#try-atlas-without-a-broker-account) · [Set up your daily brief](docs/daily.md) · [Connect a broker](docs/mcp.md) · [Privacy](SECURITY.md)

## Read the dashboard

**ATLAS Reader** gives you the short version first. It uses the figures already in the report and needs no extra API key.

- **Daily portfolio** shows how much you gained or lost since the previous close and which holdings made the biggest difference. “Since purchase” compares the value with what you paid.
- **Stock research** starts with the closing price, business results, a risk and the next checks. Open a question to see the evidence, or choose **Show all details** for the full report.
- **Safety review** keeps the decision and warnings in view. The score measures the quality of the evidence. It cannot tell you how likely the stock is to rise.

You can also ask Reader to explain an existing report in chat. Reader has read-only access and cannot change the decision.

## What can I ask?

| Ask ATLAS | What you get |
| --- | --- |
| “Give me my daily brief.” | Gains and losses, the holdings behind the latest move, sector exposure and watchlist alerts. |
| “How did Infosys perform against Nifty IT over six months?” | An [interactive chart](docs/charts.md) comparing returns over the dates available for both. |
| “Where are the support and resistance levels for NMDC?” | The lowest low and highest high of the previous 20 completed price bars, compared with the latest close. |
| “Compare NMDC with other iron ore miners.” | A review of valuation, growth, debt and risks using comparable reporting periods. |
| “Shortlist three stocks from my list and explain why.” | A [ranking](RUNBOOK.md#batch-stock-screening) with supporting evidence, risks and reasons for excluding candidates. |
| “What if I buy five shares of TCS?” | Estimated costs, cash left and downside compared with another stock and keeping the cash. |
| “How much could I lose if the market fell 20%?” | A [stress test](RISK.md) showing the estimated loss in rupees if invested holdings fell together and cash stayed unchanged. |

## Try ATLAS without a broker account

1. Install Python 3.11 or newer. [Download the source](https://github.com/jasonDJ004/ATLAS-AI/archive/refs/heads/main.zip) and extract it into a private folder.
2. Open the folder containing `AGENTS.md` in your chat client.
3. Send the following message.

> Read AGENTS.md, set up a Python virtual environment with requirements.txt, run the offline demo and explain the three choices in plain English.

If you prefer the terminal, run these commands from that folder on macOS or Linux. [Windows setup](RUNBOOK.md#developer-setup) is also available.

> **Live 2D HTML charts only:** Static `docs/*-demo.png` screenshots have been removed; use `engine.demo.candle_demo(fmt="html")` or `engine.visuals.trading_chart(..., fmt="html")` for interactive TradingView Lightweight Charts v4.2.3 views.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m engine.demo
```

### What the demo shows

The fictional portfolio starts with ₹500 in shares and ₹300 in cash. ATLAS compares two ways to invest ₹250 with keeping the cash.

| Choice | Estimated charges | Cash left | Loss if all shares fall 30% |
| --- | ---: | ---: | ---: |
| A · Buy 5 shares of DEMO2 | ₹0.30 | ₹49.70 | ₹225 |
| B · Buy 10 shares of DEMO3 | ₹0.30 | ₹49.70 | ₹225 |
| C · Keep the cash | ₹0.00 | ₹300.00 | ₹150 |

Either purchase moves ₹250 from cash into shares. If all shares fall 30%, that adds **₹75** to the loss. Actual losses depend on how each stock performs.

## Use ATLAS Daily with your own data

In the same virtual environment, install the market data dependencies and initialize the local database. The offline demo needs only the basic installation above.

```bash
python -m pip install -r requirements-mcp.txt
python -m engine.market_data init
```

1. [Load NSE price history](docs/market-data.md) from an authorized source or import a supported CSV file.
2. [Add your holdings](docs/daily.md#start-locally) to `data/portfolio.csv` with the symbol, quantity, average cost and sector. Skip this step for a market-only brief.
3. Ask **“Atlas, give me my daily brief”** or run `python -m engine.daily`. To check a watchlist without reading holdings, run `python -m engine.daily --watch INFY TCS --no-portfolio`.

The brief compares the latest two stored closing prices using your current share quantities. **Since the previous close** estimates the change between those closes. **Since purchase** compares the latest value with what you paid. Trades, dividends and missing dates can make your actual account return different.

[Set watchlist alerts](docs/daily.md#personalize-the-brief) for price moves, unusual volume or a price crossing your chosen level. ATLAS checks alerts when you open or refresh the brief.

### What happens when I refresh?

Daily checks the local price archive on each refresh. It can reuse market calculations for up to a minute while the archive stays unchanged. It reads your holdings and watchlist again and rechecks alerts with your current settings.

When several people request the same stock from the same source at once, the fast research engine can share that fetch. It calculates each portfolio’s risk separately. If prices fail to refresh, ATLAS labels expired data and waits for fresh prices before making a decision.

## Learn from past market events

Ask **“How did Infosys, Nifty IT and the Sensex react to major sell-offs? What happened over the following five sessions?”** ATLAS can replay up to 25 years of available prices, compare similar periods and test forecasts against simple baselines. Portfolio simulations use shared historical months when enough dated history exists.

[Set up historical scenarios and one-second monitoring](docs/historical-scenarios.md). The optional one-second monitor requires fresh, authorized broker quotes. Neither historical results nor frequent updates guarantee the next price.

## Connect market data and charts

| To use | What to set up |
| --- | --- |
| Interactive charts and the daily dashboard | Connect a compatible chat client to the [ATLAS Model Context Protocol (MCP) server](docs/mcp.md), or use [authenticated HTTP mode](docs/mcp.md#hosted-access-for-multiple-users) for `/daily` and `/charts`. |
| Current NSE or BSE quotes and account data | Authorize [Kite or another supported broker](docs/mcp.md#desktop-kite-login) for read-only access. ATLAS Daily can request fresh quotes for the holdings in your CSV. |
| International quotes | Connect [Google Finance through Google Sheets](docs/google-finance.md) with your own authorization. Coverage varies by exchange and quotes may be delayed. |

The download includes no market database or shared credentials. Check the source and timestamp before using a price. A chart can refresh every minute and still show delayed quotes.

## How ATLAS reviews a stock

- **ORACLE** checks dated prices, filings and news, then compares the company with similar businesses.
- **SENTINEL** examines what could go wrong, including high debt and too much of your money in one stock or sector.
- **ATLAS** weighs both reviews and explains the conclusion. For a proposed purchase, it checks your available cash, budget, time horizon and risk tolerance.

If your client cannot run separate agents, ATLAS explains which checks it performed itself.

Choose **Quick** for a short review, **Standard** for the default research and risk checks, or **Deep** for more detailed comparisons and simulations. When essential evidence is missing or prices are stale, ATLAS reports **WAIT FOR DATA** and explains the gap.

## Privacy and development

Keep personal files in a private workspace. Git ignores `data/`, `memory/`, `reports/` and `config/watchlist.json`, but the files can contain unencrypted financial records. Redact account identifiers before importing a CSV. Never paste passwords or API keys into chat. Read the [security guide](SECURITY.md) before connecting a real account.

Python runs the offline demo and daily brief. [Build the Rust library](RUNBOOK.md#developer-setup) for faster simulations and the [stock intelligence module](docs/intelligence.md), which analyzes sector performance, investor disclosures and historical reactions to news from a supplied research snapshot.

[Developer setup and tests](RUNBOOK.md#developer-setup) · [Research sources](RESEARCH.md) · [Agent instructions](AGENTS.md) · [Cloud setup](docs/cloud-start.md) · [MIT license](LICENSE)
