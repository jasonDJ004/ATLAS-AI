"""Independent decision assessor (JUDGE) for ATLAS-AI.

Audits any proposed `AtlasDecision` against ORACLE and SENTINEL evidence,
deterministic safety gates, completeness checks, confidence calibration, and
optional Support/Resistance reward-to-risk sanity.

Pure standard library (zero external dependencies). Research only — never
executes trades or silently alters protected holdings.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from math import isfinite
from typing import Any

from .contracts import AtlasDecision, OracleReport, SentinelReport, enforce_gates

VERDICTS = frozenset({"APPROVE", "APPROVE_WITH_WARNINGS", "REVISE", "BLOCK"})


@dataclass(frozen=True)
class JudgeVerdict:
    """Structured verdict returned by the ATLAS Judge assessor."""

    symbol: str
    verdict: str  # APPROVE | APPROVE_WITH_WARNINGS | REVISE | BLOCK
    score: int  # 0..100 deterministic quality score
    original_action: str
    final_action: str
    original_confidence: float
    adjusted_confidence: float
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    passed_checks: list[str] = field(default_factory=list)
    reward_risk: float | None = None
    channel_pct: float | None = None
    decision: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _compute_rr(
    current_price: float | None,
    support: float | None,
    resistance: float | None,
) -> tuple[float | None, float | None]:
    vals = (current_price, support, resistance)
    if any(v is None or not isfinite(float(v)) for v in vals):
        return None, None
    p, s, r = float(current_price), float(support), float(resistance)  # type: ignore[arg-type]
    if r <= s or p <= 0:
        return None, None
    channel_pct = max(0.0, min(100.0, ((p - s) / (r - s)) * 100.0))
    risk = p - s
    reward = r - p
    if risk <= 0:
        return None, round(channel_pct, 1)
    rr = max(0.0, reward) / risk
    return round(rr, 2), round(channel_pct, 1)


def assess_decision(
    decision: AtlasDecision,
    sentinel: SentinelReport,
    oracle: OracleReport,
    *,
    protected_symbols: set[str] | frozenset[str] = frozenset(),
    current_price: float | None = None,
    support: float | None = None,
    resistance: float | None = None,
    min_buy_rr: float = 1.2,
    delayed_data: bool = False,
) -> JudgeVerdict:
    """Audit a proposed ATLAS decision and return a deterministic verdict.

    Scoring starts at 100 and deducts explicit penalties for missing evidence,
    one-sided theses, overconfidence, poor R:R on buys, or gate overrides.
    """
    gated = enforce_gates(
        decision,
        sentinel,
        oracle,
        protected_symbols=protected_symbols,
    )

    score = 100
    blockers: list[str] = []
    warnings: list[str] = []
    passed: list[str] = []
    adj_conf = float(gated.confidence)

    # 1. Hard safety / policy gate overrides
    if gated.gate_overrides:
        for ov in gated.gate_overrides:
            blockers.append(f"gate_override:{ov}")
        score -= 40
    else:
        passed.append("hard_safety_gates_clear")

    # 2. Evidence freshness / delay disclosure
    if oracle.stale_flags:
        if f"stale_data:{','.join(oracle.stale_flags)}" not in " ".join(blockers):
            blockers.append(f"stale_data:{','.join(oracle.stale_flags)}")
    elif delayed_data or oracle.provenance == "public_delayed":
        warnings.append("delayed_public_data: disclose delay vs broker-verified quotes")
        score -= 5
        adj_conf = min(adj_conf, 0.78)
    else:
        passed.append("data_freshness_verified")

    # 3. Rationale & invalidation completeness
    if not gated.rationale or len(gated.rationale.strip()) < 12:
        warnings.append("weak_rationale: provide concise dated evidence-backed rationale")
        score -= 15
    else:
        passed.append("rationale_present")

    if not gated.invalidation or not gated.invalidation.strip():
        if gated.action != "WAIT FOR DATA":
            warnings.append("missing_invalidation: define exact condition that invalidates this call")
            score -= 15
    else:
        passed.append("invalidation_defined")

    # 4. Two-sided thesis (counter-evidence) check
    is_bullish_entry = decision.action in {"BUY", "ACCUMULATE"}
    if is_bullish_entry:
        if not gated.bull_case.strip() or not gated.bear_case.strip():
            warnings.append("missing_counter_case: BUY/ACCUMULATE requires both bull_case and bear_case")
            score -= 18
        else:
            passed.append("two_sided_thesis_present")
    elif gated.bull_case.strip() or gated.bear_case.strip():
        passed.append("thesis_documented")

    # 5. Automatic 20-bar S/R levels check
    if not oracle.levels_20:
        warnings.append("missing_levels_20: include prior 20-bar support/resistance (excl. latest bar)")
        score -= 10
    else:
        passed.append("levels_20_present")

    # 6. Peer comparison sample size check
    if isinstance(oracle.peer_stats, dict):
        valid_peers = oracle.peer_stats.get("valid_count")
        if isinstance(valid_peers, int) and valid_peers < 2:
            warnings.append(f"thin_peer_set: only {valid_peers} usable direct peer(s)")
            score -= 6
        elif isinstance(valid_peers, int) and valid_peers >= 2:
            passed.append(f"direct_peers_ok:{valid_peers}")

    # 7. Confidence calibration vs open gaps (check against original confidence so delay cap doesn't mask it)
    all_gaps = list(oracle.gaps) + list(sentinel.gaps)
    if all_gaps and float(gated.confidence) >= 0.80:
        warnings.append(
            f"overconfident_with_gaps: confidence {float(gated.confidence):.2f} capped to 0.72 due to {len(all_gaps)} open gap(s)"
        )
        adj_conf = min(adj_conf, 0.72)
        score -= 12
    else:
        passed.append("confidence_calibrated")

    # 8. Optional Reward/Risk & S/R channel sanity check
    lv = oracle.levels_20 or {}
    eff_sup = support if support is not None else lv.get("support")
    eff_res = resistance if resistance is not None else lv.get("resistance")
    eff_px = current_price if current_price is not None else lv.get("close")
    rr, ch_pct = _compute_rr(eff_px, eff_sup, eff_res)

    if is_bullish_entry and rr is not None:
        if rr < min_buy_rr:
            warnings.append(f"weak_reward_risk: R:R {rr:.2f}× below minimum {min_buy_rr:.2f}×")
            score -= 12
        else:
            passed.append(f"reward_risk_ok:{rr:.2f}x")
    if is_bullish_entry and ch_pct is not None and ch_pct >= 85.0:
        warnings.append(f"near_resistance: price at {ch_pct:.0f}% of S1->R1 channel")
        score -= 8

    # 9. Review date sanity for actionable calls
    if gated.action in {"BUY", "ACCUMULATE", "REDUCE", "SELL"} and not gated.review_date.strip():
        warnings.append("missing_review_date: attach maturity date for decision calibration")
        score -= 5

    score = max(0, min(100, score))
    adj_conf = round(max(0.0, min(1.0, adj_conf)), 3)

    if blockers:
        verdict = "BLOCK"
    elif any(
        w.startswith(("missing_invalidation", "missing_counter_case", "weak_rationale"))
        for w in warnings
    ) or score < 50:
        verdict = "REVISE"
    elif warnings or score < 75:
        verdict = "APPROVE_WITH_WARNINGS"
    else:
        verdict = "APPROVE"

    return JudgeVerdict(
        symbol=gated.symbol,
        verdict=verdict,
        score=score,
        original_action=decision.action,
        final_action=gated.action,
        original_confidence=round(float(decision.confidence), 3),
        adjusted_confidence=adj_conf,
        blockers=blockers,
        warnings=warnings,
        passed_checks=passed,
        reward_risk=rr,
        channel_pct=ch_pct,
        decision=gated.to_dict(),
    )
