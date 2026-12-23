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

## 2. One-Shot Data, Rust Quant & Live 2D Chart
Fetch `1D`–`5Y` bars once via `engine.market_router.fetch_ohlcv(symbol, tf)` (reusing the snapshot across specialists), compute Rust `technical_metrics`, and render the self-contained chart in one pass:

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
| Stock price, `1D–5Y`, S/R zones, `vs NIFTY`, event markers, RSI/MACD | `engine.visuals.trading_chart(..., as_of="YYYY-MM-DD", benchmark=..., markers=..., fmt="html")` | `engine/trading_chart.html` (vendored LWC v4.2.3) |
| Valuation sensitivity (3 multiples: low/base/high) | `engine.visuals.valuation(..., fmt="html")` | `engine/visuals_2d.html` |
| Portfolio crash stress | `engine.visuals.stress(..., fmt="html")` | `engine/visuals_2d.html` |
| Direct-peer comparison | `engine.visuals.peers(..., fmt="html")` | `engine/visuals_2d.html` |
| Rust vs Python 100× benchmark | `engine.visuals.agents_compare(..., fmt="html")` | `engine/visuals_2d.html` |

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
