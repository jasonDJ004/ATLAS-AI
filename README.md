# ATLAS AI

Research Indian stocks and ETFs in Codex chat. Ask about portfolio risk, compare purchases, or test a market crash. ATLAS reports in rupees and Indian Standard Time. It cannot place orders.

**[Download the latest version](https://github.com/jasonDJ004/ATLAS-AI/releases/latest)** · [Privacy](SECURITY.md) · [Risk models](RISK.md) · [Data sources](RESEARCH.md) · [Technical guide](RUNBOOK.md)

## Try it in five minutes

1. Download **Source code (zip)** from the release page. Extract it into a private folder. Each user needs a separate copy.
2. Open the folder containing `AGENTS.md` in Codex. Choose a local workspace to run calculations on your computer. A cloud workspace runs them on the cloud machine.
3. Review the project before trusting it. Use Python 3.11 or newer and a Codex client with native subagents. Paste this message into chat.

> Read AGENTS.md and act as ATLAS. Check Python, create a private virtual environment if needed, install requirements.txt and run the offline demo. Explain the three choices without using my personal data or connecting to a broker.

The fictional portfolio starts at ₹800, including ₹300 cash. A 30% fall costs ₹150 if the money stays in cash. Investing another ₹250 increases the crash loss to ₹225 before fees. If you see those numbers, the example worked.

The demo and financial calculations can run offline after setup. Codex chat needs Codex access. Current prices, news and filings need authorized sources. No separate LLM key, web server or paid market feed is included.

## Read a TradingView-style candlestick chart

> Atlas, show NMDC’s last 60 daily candles with volume, moving averages and RSI. Give me a two-sentence summary.

![Synthetic ATLAS candlestick chart with volume and RSI](docs/candles-demo.png)

Each candle shows the open, high, low and close of one completed bar. Teal means the close was at or above the open. Red means it was below. The header change compares the last two closes. The dotted line marks the latest close in the data.

- **Trend** — gold, blue and pink lines show the 20, 50 and 200-bar simple moving averages. Each appears only with enough history.
- **Activity** — the middle panel displays trading volume. The lower panel shows Wilder RSI over 14 bars with guides at 30 and 70. Neither threshold is a trade instruction.
- **Timeframes** — ask for 1, 5, 15 or 30 minutes, hourly, daily, weekly or monthly bars. Supply matching OHLCV history or connect an authorized data source. A single quote cannot produce candles.
- **Export** — ask for a PNG or PDF, or change the visible window between 2 and 300 bars. To try it offline, say “Atlas, show the synthetic candlestick demo.”

ATLAS draws static charts locally with Matplotlib. This independent implementation uses no TradingView account, embedded widget or live feed. The 3D views remain available for valuations, stress tests and peer comparisons.

## Ask for a short answer and a 3D graph

> Atlas, show the offline demo as a 3D risk graph and explain it in two sentences.

![Synthetic portfolio stress chart with three numbered losses](docs/stress-demo.png)

**Reading the graph** — The bottom axes show the share of invested exposure retained and the market decline. Height shows the rupee loss. Point 3 shows a ₹150 loss if the full ₹500 exposure falls by 30%. Cash stays unchanged.

| Ask ATLAS | What you get |
| --- | --- |
| “Analyze NMDC with a 3D valuation chart. Keep it brief.” | A dated reference price, an earnings and P/E surface, and three illustrative prices if the inputs are supported. |
| “Show my portfolio’s crash risk in 3D.” | A loss surface using the invested portion of your portfolio. |
| “Save the last chart as PDF.” | A printable copy using the same assumptions. |
| “Quick scan, text only.” | The main finding, evidence and uncertainty without a chart. |

ATLAS renders a static PNG or PDF in the private `reports/` folder on the machine running the project. The chart functions run offline and reuse matching files. No browser, GPU, server or new dependency is required. A chart can be historical. Always check its date before acting. For Python examples see the [technical guide](RUNBOOK.md#local-3d-graphs).

## Compare a stock with its sector

> Atlas, compare NMDC with other Indian iron-ore miners. Show the peer median and a 3D graph. Explain whether lower valuation comes with additional risks.

ATLAS includes a same-industry comparison in standard and deep stock research. ORACLE selects comparable businesses and gathers dated evidence. SENTINEL checks differences such as debt and exposure to commodity prices. ATLAS shows the numbers together and explains what could justify a premium or discount.

- **Operating companies** — compare P/E, return on equity, debt-to-equity, EPS growth and dividend yield.
- **Lenders** — focus on price-to-book value, return on equity and gross non-performing assets. Compare banks with similar banks.
- **Limited evidence** — if fewer than two comparable values exist, the median for that metric stays blank. A loss-making company is excluded from P/E calculations. Same-sector businesses with different economics are discussed separately.

![Synthetic example of a 3D comparison against three peers](docs/sector-demo.png)

The example uses fictional companies. The first trades at 8× earnings versus 11× for its three peers, a 27.3% discount. That gap alone cannot tell you whether it is a good purchase. Try “Atlas, run the offline sector comparison demo.” Actual comparisons require verified financial and price inputs from accessible sources.

## How the three agents work

```mermaid
flowchart TD
    U[Your question in Codex] --> A[ATLAS checks your profile and data]
    A --> S[SENTINEL checks risk]
    A --> O[ORACLE checks market evidence]
    S --> D[ATLAS compares both findings]
    O --> D
    D --> W[Python and optional Rust calculations]
    W --> R[One report in chat]
```

| Agent | What it does |
| --- | --- |
| **ATLAS** | Leads the conversation, checks holdings, cash and goals, delegates research, compares options and explains the decision. |
| **SENTINEL** | Checks concentration, financial distress, liquidity, volatility, and potential losses in a crash. Challenges the investment case. |
| **ORACLE** | Checks dated disclosures, news, results, valuation, institutional activity and price trends. Explains what changed and links sources. |

ATLAS sends focused research questions to both specialists in parallel. They return short findings and never hire more agents. ATLAS explains disagreements. A critical risk can block a purchase. Missing critical evidence produces **WAIT FOR DATA**. Simple definitions and arithmetic stay in the main chat.

For example, ask **“Atlas, what if I buy five NMDC shares?”** ATLAS checks the price timestamp and whether you can afford whole shares plus charges. It compares the purchase with a suitable holding or ETF and keeping the money in cash. All three choices use the same budget and simulated market moves. Your holdings stay unchanged.

## Use your own portfolio

1. **Import.** Attach a redacted Zerodha holdings CSV up to 10 MB. Ask “Atlas, preview my CSV, flag duplicates and show the totals before saving.” You can also provide symbol, quantity, average cost and sector in chat.
2. **Confirm.** Check symbols, exchange, quantities and costs against your broker. Provide available cash separately from your spending limit. Add your horizon, objectives and risk tolerance. Include a complete transaction ledger for realized gains.
3. **Set limits.** Say “Atlas, protect TATASILVER from selling” only if that matches your preference.
4. **Analyze.** Ask “Atlas, analyze my portfolio and list the prices and sources you could verify.” Continue in the same private workspace on your next visit.

Never send passwords, PINs, OTPs or access tokens. Personal files are plaintext. Use encrypted storage. Keep data, reports, watchlists and memory out of Git. Share the clean release ZIP only. Read [SECURITY.md](SECURITY.md) before importing.

## Choose how much work to run

| Request | What to expect |
| --- | --- |
| “Atlas, quick scan.” | Key quotes, important developments, major risks and a short conclusion. |
| “Atlas, analyze my portfolio.” | Standard research with both specialists and 10,000 simulation paths when relevant. |
| “Atlas, deep research on this holding.” | Statements, peers, stress tests and 100,000 paths when useful. Ask explicitly for up to one million. |
| “Atlas, simulate a 30% crash.” | Estimated loss in rupees and as a percentage, with cash shown separately. |
| “Atlas, review past calls.” | Matured recommendations compared with later prices and a benchmark, where history exists. |

## Real-time updates and data limits

The local quote monitor updates portfolio value and unrealized P&L when an authorized source supplies a new price. It ignores older or duplicate ticks and checks the oldest quote before showing a total. An incomplete or expired snapshot returns **WAIT FOR DATA**. A valuation alone cannot authorize a trade.

Ask “Atlas, check available quote sources and refresh my portfolio once.” ATLAS first inspects connected read-only tools. Kite capabilities vary by session. The package includes an NSE historical index reader and a local stream processor. It does not include a live exchange subscription, automatic WebSocket connection, or background monitoring service. CSV snapshots stay at their observation time. See [integration instructions](RUNBOOK.md#fast-local-processing).

## Optional Rust acceleration

Python works by itself. For large simulations, install stable Rust with Cargo 1.83 or newer from [rustup.rs](https://rustup.rs). Ask Codex in a trusted project folder:

> Build the optional Rust accelerator locally with python -m engine.build_native. Run the native tests and benchmark. Use ATLAS_RUST=1 for this session and report the backend that actually ran.

The Rust crate has no third-party dependencies. It values each portfolio inside the main simulation loop, then computes percentiles, expected shortfall and gain/loss probabilities. Python still handles historical data, random draws and covariance. This speeds up local math. It does not change model reasoning speed, market data latency or prediction quality.

### Measured example

Synthetic benchmark on one Linux x86-64 workspace with Python 3.12, NumPy 2.3.5, one OpenBLAS thread and the Rust release build. Median of five timed runs after warm-up, three assets, 504 price observations and one million paths.

| Median process CPU time | v1.2 Rust | v1.3 Python | v1.3 Rust |
| --- | ---: | ---: | ---: |
| One portfolio | 56.6 ms | 81.3 ms | 51.6 ms |
| WHAT-IF comparison | 247.3 ms | 195.1 ms | 88.1 ms |

The comparison used **64% less CPU time** than v1.2 with Rust enabled. Both v1.3 backends generate the correlated market paths once and reuse them for the current portfolio, two purchases and cash. When there is no contribution, keeping cash gives the same result as the current portfolio, so ATLAS reuses that calculation. Rust skips zero exposures and processes consecutive path values together. These improvements combine shared work and native acceleration.

Reproduce on your machine with `python -m engine.bench_cpu`. For a single OpenBLAS thread, set `OPENBLAS_NUM_THREADS=1` before launching Python. This setting applies to OpenBLAS only. The Rust loop does not start additional worker threads. CPU time measures processor work, while elapsed time measures how long you wait. Results depend on hardware, portfolio size and system load.

After upgrading, rerun `python -m engine.build_native` and restart Python. A v1.2 binary lacks the new valuation function. Automatic mode uses the Python fallback if that function is missing.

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

## Troubleshooting

- **No Rust compiler.** Use Python. Automatic mode falls back to Python when the library is unavailable. Explicit Rust mode reports a build error.
- **No specialists.** Open the project root and check native subagent support. ATLAS can use named native tasks if TOML role selection is unavailable. It must disclose unavailable reviews.
- **Missing or stale prices.** Check source, exchange and timestamp. The default quote freshness limit is 15 minutes. Historical prices can support a clearly dated scenario.
- **Empty profile after a new download.** Private state stays in the original workspace. Keep a separate protected backup and restore only your own verified files.
- **No expected return guarantee.** Historical simulations depend on assumptions. Verify expenses, taxes and individual suitability independently.
