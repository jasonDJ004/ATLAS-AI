---
name: atlas-chart
description: Render, verify, embed, and auto-push live interactive 2D HTML charts (TradingView Lightweight Charts v4.2.3, valuation, stress, peers, agents_compare). Use for any chart request or edits to engine/trading_chart.html, engine/visuals_2d.html, engine/visuals.py, engine/chart.html, or engine/candles.py.
---

# ATLAS Live 2D HTML Charts

**Hard bans:** NO PNG, JPG, SVG, or PDF exports anywhere. NO 3D charts. Use self-contained HTML5 / TradingView Lightweight Charts v4.2.3 only, embedded with `<agent-embed src="file:///...html"></agent-embed>`.

## 1. Choose the Right View
| Request | Helper | Output |
| :--- | :--- | :--- |
| Stock price, `1D–5Y`, S/R zones, RSI/MACD, zoom | `engine.visuals.trading_chart(..., fmt="html")` | `engine/trading_chart.html` + vendored LWC v4.2.3 |
| Valuation sensitivity | `engine.visuals.valuation(..., fmt="html")` (3 multiples: low/base/high) | `engine/visuals_2d.html` |
| Portfolio crash stress | `engine.visuals.stress(..., fmt="html")` | `engine/visuals_2d.html` |
| Direct-peer comparison | `engine.visuals.peers(..., fmt="html")` | `engine/visuals_2d.html` |
| Rust vs Python 100× bench | `engine.visuals.agents_compare(..., fmt="html")` | `engine/visuals_2d.html` |

Note: `trading_chart(..., as_of="YYYY-MM-DD", ...)` requires an ISO date string (put the full IST timestamp inside `source`). Pass `order_flow=None` unless a verified live broker WebSocket tick feed is connected — never fabricate per-second buy/sell counts.

## 2. Fast Verification Checklist (Always Run After Chart Edits)
```bash
# 1. JS syntax check on the final inline <script> of the template
python3 - <<'PY'
import re, subprocess, tempfile, pathlib
html = pathlib.Path("engine/trading_chart.html").read_text(encoding="utf-8")
js = re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.S)[-1].replace("__ATLAS_PAYLOAD__", "{}")
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
    f.write(js); p = f.name
rc = subprocess.run(["node", "--check", p]).returncode
pathlib.Path(p).unlink(missing_ok=True)
raise SystemExit(rc)
PY

# 2. Chart test suite
ATLAS_RUST=1 .venv/bin/python -m pytest -q tests/test_visuals.py tests/test_chart.py tests/test_candles.py
```

## 3. Auto-Commit & Push (Per `.agents/rules/chart-auto-push.md`)
When chart source/template/test files pass verification:
1. Stage **only** the modified chart files (never private data, exports, or scratch files).
2. `git commit -m "<concise summary>"` and `git push origin main` without asking.
3. Report the pushed commit SHA and branch concisely. Never force-push.
