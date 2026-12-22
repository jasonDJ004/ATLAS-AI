"""Deterministic, bounded Bull vs Bear debate engine reconciling ORACLE and SENTINEL.

Inspired by TradingAgents' debate pattern: forces counterevidence before decisioning,
hard-capped at 2 rounds, zero external dependencies, pure evidence synthesis.
"""

from __future__ import annotations

from typing import Any

from .contracts import AtlasDecision, OracleReport, SentinelReport, enforce_gates


def run_debate(
    symbol: str,
    oracle: OracleReport,
    sentinel: SentinelReport,
    *,
    max_rounds: int = 2,
    protected_symbols: set[str] | frozenset[str] = frozenset(),
    review_date: str = "",
) -> dict[str, Any]:
    """Run a bounded Bull vs Bear structured debate from ORACLE and SENTINEL reports."""
    if not 1 <= max_rounds <= 2:
        raise ValueError("max_rounds must be 1 or 2")
    oracle.validate()
    sentinel.validate()

    bull_points: list[dict[str, Any]] = []
    bear_points: list[dict[str, Any]] = []
    disagreements: list[dict[str, Any]] = []

    # Round 1: Extract grounded evidence for each side
    for ev in oracle.events:
        direction = str(ev.get("direction", "")).lower()
        item = {
            "point": ev.get("summary") or ev.get("title") or str(ev),
            "date": ev.get("date", oracle.as_of),
            "severity": ev.get("severity", "medium"),
            "source": ev.get("link") or ev.get("source") or "oracle",
        }
        if direction in ("positive", "bullish", "up"):
            bull_points.append(item)
        elif direction in ("negative", "bearish", "down"):
            bear_points.append(item)

    if oracle.peer_stats and oracle.peer_stats.get("premium") is not None:
        prem = float(oracle.peer_stats["premium"])
        if prem < -0.05:
            bull_points.append(
                {
                    "point": f"Trades at {abs(prem)*100:.1f}% discount to matched peer median",
                    "date": oracle.as_of,
                    "severity": "medium",
                    "source": "peer_stats",
                }
            )
        elif prem > 0.15:
            bear_points.append(
                {
                    "point": f"Trades at {prem*100:.1f}% premium to matched peer median",
                    "date": oracle.as_of,
                    "severity": "medium",
                    "source": "peer_stats",
                }
            )

    if oracle.valuation_models and oracle.valuation_models.get("dcf_margin_of_safety") is not None:
        mos = float(oracle.valuation_models["dcf_margin_of_safety"])
        if mos > 0.10:
            bull_points.append(
                {
                    "point": f"DCF indicates +{mos*100:.1f}% margin of safety",
                    "date": oracle.as_of,
                    "severity": "high",
                    "source": "code_computed:dcf",
                }
            )
        elif mos < -0.10:
            bear_points.append(
                {
                    "point": f"DCF indicates {mos*100:.1f}% overvaluation vs price",
                    "date": oracle.as_of,
                    "severity": "high",
                    "source": "code_computed:dcf",
                }
            )

    for threat in sentinel.threats:
        bear_points.append(
            {
                "point": threat.get("title") or threat.get("description") or str(threat),
                "date": sentinel.as_of,
                "severity": threat.get("severity", "high"),
                "source": "sentinel",
            }
        )
    for flag in sentinel.forensic_flags:
        bear_points.append(
            {
                "point": flag,
                "date": sentinel.as_of,
                "severity": "high",
                "source": "code_computed:forensics",
            }
        )

    # Round 2: Reconcile explicit tension / disagreements
    sev_w = {"low": 1.0, "medium": 2.0, "high": 3.0, "critical": 4.0}
    bull_score = sum(sev_w.get(str(p["severity"]).lower(), 1.5) for p in bull_points) * max(
        0.2, oracle.confidence
    )
    bear_score = sum(sev_w.get(str(p["severity"]).lower(), 2.0) for p in bear_points) * max(
        0.2, sentinel.confidence
    )
    if sentinel.vetoes:
        bear_score += 5.0 * len(sentinel.vetoes)

    if max_rounds == 2 and bull_points and bear_points:
        disagreements.append(
            {
                "topic": "Catalyst vs Risk Balance",
                "bull_claim": bull_points[0]["point"],
                "bear_claim": bear_points[0]["point"],
                "resolution": (
                    "Bear risk dominates — avoid chasing until risk resolves"
                    if bear_score >= bull_score
                    else "Bull evidence outweighs risks with defined invalidation"
                ),
            }
        )
    if oracle.gaps or sentinel.gaps:
        disagreements.append(
            {
                "topic": "Evidence Gaps",
                "bull_claim": f"ORACLE gaps: {len(oracle.gaps)}",
                "bear_claim": f"SENTINEL gaps: {len(sentinel.gaps)}",
                "resolution": "Disclose gaps explicitly; do not extrapolate missing data",
            }
        )

    # Preliminary action before hard guardrail enforcement
    if oracle.stale_flags:
        prelim = "WAIT FOR DATA"
    elif sentinel.vetoes:
        prelim = "AVOID"
    elif bull_score >= bear_score * 1.4 and bull_score >= 2.0:
        prelim = "ACCUMULATE"
    elif bull_score >= bear_score * 0.9:
        prelim = "WATCHLIST"
    elif bear_score > bull_score * 1.8:
        prelim = "AVOID"
    else:
        prelim = "HOLD"

    net_conf = round(
        min(0.95, max(0.1, (oracle.confidence + sentinel.confidence) / 2.0)), 3
    )
    bull_summary = "; ".join(p["point"] for p in bull_points[:3]) or "No verified upside catalyst"
    bear_summary = "; ".join(p["point"] for p in bear_points[:3]) or "No ranked risk threat"
    invalidation = (
        f"Thesis breaks if: {sentinel.vetoes[0]}"
        if sentinel.vetoes
        else (f"Monitor: {bear_points[0]['point']}" if bear_points else "Define price/fundamental stop before entry")
    )

    raw_decision = AtlasDecision(
        symbol=symbol,
        action=prelim,
        confidence=net_conf,
        rationale=f"Bull score {bull_score:.2f} vs Bear score {bear_score:.2f} across {max_rounds} round(s).",
        bull_case=bull_summary,
        bear_case=bear_summary,
        disagreements=disagreements,
        invalidation=invalidation,
        review_date=review_date,
        provenance_summary={
            "oracle": oracle.provenance,
            "sentinel": sentinel.provenance,
            "synthesis": "code_computed",
        },
    )
    final_decision = enforce_gates(
        raw_decision, sentinel, oracle, protected_symbols=protected_symbols
    )
    return {
        "rounds": max_rounds,
        "bull_score": round(bull_score, 3),
        "bear_score": round(bear_score, 3),
        "bull_points": bull_points,
        "bear_points": bear_points,
        "disagreements": disagreements,
        "decision": final_decision.to_dict(),
    }
