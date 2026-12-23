---
trigger: always_on
---

# Plain-Language Dashboards & Clear Interactive Graphs

Applies to every ATLAS-AI HTML dashboard, live 2D chart, and equity explanation. **Optimize clarity — never trim analytical depth, exact INR figures, risks, or data-delay warnings.**

## 1. Plain-English First (Learn-While-Reading Labels)
Lead every card, table row, and chart label with an everyday name beginners understand immediately. Keep the standard finance term beside it as a muted sub-label or hover tooltip (`title="..."`) so readers learn the vocabulary naturally.

| Technical Term | Plain-English Primary Label | Short Tooltip / Explanation |
| :--- | :--- | :--- |
| Support / Resistance (`S1`/`R1`) | Price Floor / Price Ceiling | Zones where buyers often step in / sellers often take profit |
| Reward/Risk (`R:R`) | Potential Gain vs Drop | Rupees gained to ceiling for every ₹1 risked to floor |
| Annualized Volatility | Yearly Price Swing | Typical up/down range over a year |
| Max Drawdown (`MaxDD`) | Biggest Past Drop | Worst peak-to-bottom fall in the period |
| Gaussian GBM | Normal-Market Model | Standard bell-curve forecast (misses sudden crashes) |
| Student-t + Jump-Diffusion | Crash-Aware Model | Allows sudden gaps and bad-news drops |
| `VaR 95%` / `ES 95%` / `ES 99%` | Bad-Year Loss / Worst-Case Avg Loss | Avg loss inside the worst 5% or 1% of simulated years |
| Dilution / Warrants / Swap | Extra Shares Effect | How new shares shrink each existing share's profit slice |
| `OCF` / `FCF` | Real Cash Earned / Leftover Cash | Actual bank cash after bills and factory spending |
| `EBITDA` Margin | Operating Profit % | Profit earned from core business before debt & tax |
| `P/E` Multiple | Years of Profit Paid | Share price divided by yearly profit per share |
| `ADV` / Exit Days | Days to Sell Safely | Estimated sessions to sell without crashing the price |
| `PIT` Backtest / Sharpe | Past Strategy Test / Return per Risk | Historical rule test with real fees (no peeking ahead) |
| `RSI(14)` | Speed / Stretch Meter | Above 70 = stretched high · Below 30 = stretched low |

## 2. Two-Sided Decision Story ("Optimize, Don't Trim")
Include a concise top card on every full stock view:
1. **What Matters Most to You (Investor View):** Current price vs floor/ceiling, main upside drivers, biggest ways you could lose money, and exact conditions to wait or act.
2. **What the Company Is Trying to Do (Business View):** Revenue/profit goals, expansion or fundraising plans (e.g., debt, warrants, acquisitions), and the key execution risk.
3. **Key Price-Moving Triggers:** Ranked 3–5 concrete events (earnings, cash flow, margins, debt/dilution, regulation) showing *why* each moves the stock up or down — never claiming guaranteed predictions.
4. **Full Details Kept:** Retain all stress rows, valuation grids, exact `₹` numbers, backtests, timestamps, and delayed-data caveats in clean scannable tables or `<details>` sections right below the summary.

## 3. Clear, Neat, Interactive 2D HTML Graphs
Live 2D HTML only (no PNG/JPG/SVG/PDF, no 3D). Every graph must include:
- **Plain-English title + subtitle** explaining *what question the chart answers* in one line.
- **Hover tooltips / crosshair** showing exact `₹` / `%` values and a one-line meaning at the pointer.
- **Clean axes, units & whitespace:** labeled axes (`₹`, `%`, `Days`), zero overlapping text, generous padding, readable font size (≥11px), high-contrast colors in both dark & light themes.
- **Interactive controls:** mode toggles / clickable legend items (e.g., turn Normal vs Crash-Aware overlay on/off, filter Up vs Down scenarios), sliders where portfolio size/weight applies, and direct on-chart callout markers (e.g., `"Today"`, `"Worst 1-in-20 loss"`, `"Floor"`, `"Ceiling"`).
