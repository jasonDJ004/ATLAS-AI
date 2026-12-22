---
name: atlas-judge
description: Independent decision assessor (JUDGE) that audits every proposed ATLAS decision before delivery. Runs engine.judge.assess_decision to enforce hard safety gates, invalidation, counter-case, S/R levels, peer count, confidence calibration, and Reward/Risk checks, returning APPROVE, APPROVE_WITH_WARNINGS, REVISE, or BLOCK with a 0-100 score.
---

# ATLAS Decision Judge

Use this skill **before finalizing any stock, buy/hold/sell, rebalance, or watchlist action**. It is strictly read-only, deterministic, and independent of narrative optimism.

## 1. Run Deterministic Audit
From `/home/antigravity/jasonDJ004/ATLAS-AI` using `ATLAS_RUST=1 .venv/bin/python`:

```python
from engine.contracts import AtlasDecision, OracleReport, SentinelReport
from engine.judge import assess_decision

verdict = assess_decision(
    decision,
    sentinel,
    oracle,
    protected_symbols=protected_symbols,
    current_price=current_price,
    support=support_20,
    resistance=resistance_20,
    delayed_data=is_delayed,
)
print(verdict.to_dict())
```

## 2. What the Judge Checks (Score 0–100)
1. **Hard Safety Gates (`BLOCK` if overridden):**
   - `oracle.stale_flags` non-empty → forces `WAIT FOR DATA`
   - `sentinel.vetoes` non-empty → blocks `BUY` / `ACCUMULATE` → `AVOID`
   - Protected holding → blocks `SELL` / `REDUCE` → `HOLD`
2. **Freshness & Delay Disclosure:** Caps confidence at `0.78` and warns on `public_delayed` data.
3. **Rationale & Invalidation (`REVISE` if missing):** Requires evidence-backed rationale (≥12 chars) and explicit invalidation condition.
4. **Two-Sided Thesis (`REVISE` if missing on entries):** `BUY` / `ACCUMULATE` must supply both `bull_case` and `bear_case`.
5. **Automatic 20-Bar S/R & Peer Count:** Flags missing `levels_20` or `<2` usable direct peers.
6. **Confidence Calibration:** Caps confidence at `0.72` when open `gaps[]` exist and original confidence is `≥0.80`.
7. **Reward/Risk Sanity:** Flags `BUY` / `ACCUMULATE` if `R:R < 1.2×` or price sits `≥85%` inside the `S1 → R1` channel.
8. **Review Date:** Flags actionable calls missing a maturity date for calibration memory.

## 3. Verdict Rules
- **`APPROVE`** (score ≥ 75, 0 blockers, 0 warnings) — Safe to present as-is.
- **`APPROVE_WITH_WARNINGS`** (score ≥ 50, 0 blockers) — Present with explicit warnings and `adjusted_confidence`.
- **`REVISE`** (missing rationale/invalidation/counter-case or score < 50) — Fix gaps before recommending an action.
- **`BLOCK`** (hard gate override triggered) — Report the `final_action` (e.g. `WAIT FOR DATA`, `AVOID`, `HOLD`) and exact override reason; never bypass the Judge.

## 4. Compact Output Line
Always include one concise line in the reply:
`Judge Verdict: <VERDICT> (<score>/100) · Action: <final_action> · Adj. Conf: <pct>% · R:R: <rr>×` followed by any `blockers` or `warnings`.
