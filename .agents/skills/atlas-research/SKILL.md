---
name: atlas-research
description: Unified fast-path skill for Indian equity research and live interactive 2D HTML charts (replaces atlas-analyze + atlas-chart). Combines parallel ORACLE/SENTINEL reviews, one-shot market_router OHLCV, Rust quant/S/R kernels, TradingView Lightweight Charts v4.2.3 (vs NIFTY, S/R zones, event markers, RSI/MACD), verification, and chart auto-push.
---

# ATLAS Unified Research & Live 2D Chart Skill

Research only. Never place/modify/cancel orders, request secrets, or pass private holdings to public searches. Always run Python via `ATLAS_RUST=1 .venv/bin/python` from `/home/antigravity/jasonDJ004/ATLAS-AI`.

**Hard visual bans:** NO PNG, JPG, SVG, or PDF exports anywhere. NO 3D charts. Use live interactive 2D HTML only, embedded with `<agent-embed src="file:///...html"></agent-embed>`.

## 1. Parallel Specialists (Read-Only)
Launch `oracle` and `sentinel` in parallel using `.codex/agents/oracle.toml` and `.codex/agents/sentinel.toml` (if native delegation is unavailable, state it explicitly and run two separate local passes).
- **ORACLE** → `as_of`, `events[]`, `peer_stats` (3–5 direct Indian peers, valid count, median gap), `levels_20` (prior 20-bar low/high **excluding latest bar**), `stale_flags[]`, `gaps[]`, `confidence`.
- **SENTINEL** → `as_of`, `threats[5]`, `exposure`, `vetoes[]`, `gaps[]`, `confidence`, `mitigations[]`.

## 2. Fast-Path Pipeline, Rust Quant & Live 2D Chart
For end-to-end concurrent research (OHLCV + quote + news + macro regime + filings + Rust quant/alerts + Judge, TTL-cached via `engine.fast_cache`), run `engine.fast_pipeline`:

```bash
# Modes: quick (0 MC paths), standard (10k fat-tail MC + stress + PIT backtest), deep (100k MC)
ATLAS_RUST=1 .venv/bin/python -m engine.fast_pipeline NSE:SYMBOL --mode quick --html reports/SYMBOL_quick.html
```

Supports `--json`, `--html OUT.html` (rejects `.png`/`.pdf`/`.svg`/`.jpg`), `--no-cache`, and `--portfolio INR`.

Or fetch `1D`–`5Y` bars once via `engine.market_router.fetch_ohlcv(symbol, tf)` (reusing the snapshot across specialists), compute Rust `technical_metrics`, and render a targeted chart in one pass:

```bash
ATLAS_RUST=1 .venv/bin/python - <<'PY'
from engine.market_router import fetch_ohlcv
from engine.native_stats import technical_metrics
from engine.visuals import trading_chart

res = fetch_ohlcv("NSE:SYMBOL", "1Y")
bars = res["bars"]
closes = [float(b["close"]) for b in bars]
highs = [float(b["high"]) for b in bars]
lows = [float(b["low"]) for b in bars]
tm = technical_metrics(closes, highs, lows)
prior20_lo, prior20_hi = min(lows[-21:-1]), max(highs[-21:-1])
print("meta:", {k: res.get(k) for k in ("provider", "delayed", "observed_at", "current_price")})
print("prior_20_excl_last:", prior20_lo, prior20_hi, "tech:", tm)
PY
```

### Chart Picker
| Request | Helper | Template |
| :--- | :--- | :--- |
| Full fast-path plain-English stock dashboard (price map, sparkline, stress, MC histogram, latency) | `engine.fast_dashboard.render_fast_dashboard(report)` / `write_fast_dashboard(report, out_path)` | Self-contained Canvas 2D HTML (no CDN/SVG) |
| Stock price, `1D–5Y`, S/R zones, `vs NIFTY`, event markers, RSI/MACD | `engine.visuals.trading_chart(..., as_of="YYYY-MM-DD", benchmark=..., markers=..., fmt="html")` | `engine/trading_chart.html` (vendored LWC v4.2.3) |
| Valuation sensitivity (3 multiples: low/base/high) | `engine.visuals.valuation(..., fmt="html")` | `engine/visuals_2d.html` |
| Portfolio crash stress | `engine.visuals.stress(..., fmt="html")` | `engine/visuals_2d.html` |
| Direct-peer comparison | `engine.visuals.peers(..., fmt="html")` | `engine/visuals_2d.html` |
| Rust vs Python 100× benchmark | `engine.visuals.agents_compare(..., fmt="html")` | `engine/visuals_2d.html` |

### Supporting Research Modules
- **`engine.regime`** — `classify_regime(snapshot)` & `fetch_india_macro_snapshot()` for 4 plain-English macro regimes (`risk_on`, `range_bound`, `risk_off`, `stress`), coverage-weighted confidence, and 5 sector impacts.
- **`engine.corporate_actions`** — `CorporateAction`, `action_factor()`, `adjust_ohlcv_bars()` (strict `time < ex_date`, non-mutating), `adjust_per_share_metric()`, and `reconcile_vendor_eps()` for split/bonus mismatches.
- **`engine.filings_rag`** — `FilingIndex` (local SQLite FTS5 BM25 under gitignored `data/filings/`), `scan_prompt_injection()`, and `extract_risk_signals()` across 7 plain-English categories (`untrusted_data=True`, verbatim citations).
- **`engine.news_feed`** — `fetch_company_news(symbol, days=7, limit=10)` via Finnhub `/company-news` primary with zero-key Google News RSS/Atom XML fallback (all articles tagged `untrusted_data=True`).
- **`engine.fast_dashboard`** — zero-dependency Canvas 2D HTML dashboard writer (`write_fast_dashboard` rejects `.png`/`.jpg`/`.jpeg`/`.svg`/`.pdf`).

Keep `order_flow=None` unless a verified live broker WebSocket tick feed is connected (never fabricate per-second buy/sell counts). Put full IST timestamps in `source`, and an ISO `YYYY-MM-DD` string in `as_of`.

**Beginner-friendly UI & graph standard (`.agents/rules/plain-language-ui.md`):** On every HTML dashboard and report, lead with plain-English labels (keeping finance terms in muted sub-labels/tooltips), show **"What Matters to You"** vs **"What the Company Is Trying to Do"** plus top ranked price-moving drivers, keep all exact `₹` figures/scenarios (optimize, never trim), and ensure every 2D Canvas chart has clear units, hover tooltips, clickable legend/mode toggles, direct callout markers, and spacious dark/light readability.

For historical events, run `historical_scenarios` on the saved stock, sector and market series. Report the walk-forward baselines, gaps and realized reactions separately from scenarios. Use `engine.seconds` only for explicitly requested one-second monitoring with an authorized feed. See `docs/historical-scenarios.md`.

## 3. Debate & Mandatory Judge Audit
- For conflicting views in `STANDARD`/`DEEP`, run `engine.debate.run_debate(symbol, oracle, sentinel, ...)`.
- Before giving any final action, **always invoke the `atlas-judge` skill** (`engine.judge.assess_decision(...)`) so every decision is audited for safety gates, invalidation, two-sided thesis, confidence calibration, and R:R sanity.

## 4. Chart Edits Verification & Auto-Push (`.agents/rules/chart-auto-push.md`)
Whenever modifying chart templates, Python renderers, or chart tests:
1. Run `node --check` on the final inline `<script>` of `engine/trading_chart.html`.
2. Run `ATLAS_RUST=1 .venv/bin/python -m pytest -q tests/test_visuals.py tests/test_chart.py tests/test_candles.py tests/test_alerts_checkpoint.py`.
3. Stage **only** chart files, `git commit`, and `git push origin main` without asking. Never force-push.
