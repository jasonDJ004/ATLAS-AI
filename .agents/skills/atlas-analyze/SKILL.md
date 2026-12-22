---
name: atlas-analyze
description: Fast, research-only Indian equity analysis combining parallel ORACLE and SENTINEL reviews, Rust technical/valuation kernels, real OHLCV, gate enforcement, and a live 2D HTML chart. Use for stock analysis, buy/hold/sell questions, quick scans, or peer comparisons.
---

# ATLAS Equity Analysis (Fast Path)

Research only. Never place/modify/cancel orders, request secrets, or pass private holdings to public searches. Always run Python via `ATLAS_RUST=1 .venv/bin/python` from repo root.

## 1. Parallel Specialist Launch
Launch **only** `oracle` and `sentinel` in parallel using `.codex/agents/oracle.toml` and `.codex/agents/sentinel.toml` (or state explicitly if native delegation is unavailable and run two separate local passes). Share only symbol, snapshot path, scope, and concise metrics.

- **ORACLE** returns: `as_of`, `events[]`, `peer_stats` (3–5 direct Indian peers, valid count, median gap), `levels_20` (prior 20-bar low/high **excluding latest bar**), `stale_flags[]`, `gaps[]`, `confidence`.
- **SENTINEL** returns: `as_of`, `threats[5]`, `exposure`, `vetoes[]` (critical blockers + protected flags), `gaps[]`, `confidence`, `mitigations[]`.

## 2. One-Shot Data & Rust Quant Pass
Fetch `1D`–`5Y` bars once via `engine.market_router.fetch_ohlcv(symbol, tf)` and reuse the snapshot across specialists. Keep `provider`, `delayed`, and `observed_at` timestamps explicit (never treat download time as trade time, never label delayed public Yahoo Finance data as live broker-verified).

```bash
ATLAS_RUST=1 .venv/bin/python - <<'PY'
from engine.market_router import fetch_ohlcv
from engine.native_stats import technical_metrics, dcf, reverse_dcf, piotroski_f, altman_z, beneish_m

res = fetch_ohlcv("NSE:SYMBOL", "1Y")
bars = res["bars"]
closes = [float(b["close"]) for b in bars]
highs = [float(b["high"]) for b in bars]
lows = [float(b["low"]) for b in bars]
tm = technical_metrics(closes, highs, lows)  # sma20/50/200, rsi14, macd, bb, atr14, support, resistance, max_drawdown
print("meta:", {k: res.get(k) for k in ("provider", "delayed", "observed_at", "current_price")})
print("prior_20_excl_last:", min(lows[-21:-1]), max(highs[-21:-1]))
print("tech:", tm)
PY
```

## 3. Reconcile, Gate & Debate
- Run `engine.contracts.enforce_gates(decision, sentinel, oracle, protected_symbols=...)` — critical vetoes block buys; stale/missing evidence forces `WAIT FOR DATA`.
- For `STANDARD`/`DEEP` calls with conflicting views, run `engine.debate.run_debate(symbol, oracle, sentinel, max_rounds=..., protected_symbols=..., review_date=...)`.
- Check direct peer median gap (`engine.peers`) and automatic S/R levels (`levels_20`) on every individual equity reply.

## 4. Output Contract
- Lead with action (`BUY`, `ACCUMULATE`, `HOLD`, `REDUCE`, `SELL`, `AVOID`, `WATCHLIST`, `WAIT FOR DATA`), one decisive metric, and the top uncertainty.
- Include exact **INR** values, exchange-qualified ticker (`NSE:SYMBOL`), observation timestamp, delay disclosure, and source links.
- For `STANDARD`/`DEEP` or explicit visual requests, emit a live 2D HTML chart using the `atlas-chart` skill (never PNG/JPG/SVG/PDF or 3D).
