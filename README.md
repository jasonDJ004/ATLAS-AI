# ATLAS AI

Research Indian stocks and ETFs in Codex chat. ATLAS combines company research, technical charts and portfolio risk in one answer. It uses INR and IST and never places orders.

[Download the latest release](https://github.com/jasonDJ004/ATLAS-AI/releases/latest) · [Setup and optional Rust](RUNBOOK.md#developer-setup) · [Privacy](SECURITY.md)

## Get started

1. Download **Source code (zip)** and extract it into a private folder.
2. Open the folder containing `AGENTS.md` in Codex. Use Python 3.11+ and a Codex client with native subagents.
3. Paste this request into chat.

> Read AGENTS.md, set up a virtual environment with requirements.txt and show the offline candlestick demo.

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
| “Show a 30% market crash in 3D.” | Estimated loss in rupees with cash held flat |

**ATLAS** leads the analysis. **ORACLE** checks filings, news and price history. **SENTINEL** challenges the investment case and measures downside.

For personal analysis, import a redacted Zerodha CSV or use an authorized read-only connection. Live data is not bundled. Personal records are stored in plaintext. Keep your workspace private and never share credentials.

[Research sources](RESEARCH.md) · [Risk models](RISK.md) · [Technical guide](RUNBOOK.md)
