"""Plain-language institutional research memo builder for ATLAS-AI.

Transforms any `engine.fast_pipeline.analyze_fast()` report dict (plus optional
`fundamentals`, `corporate_actions`, and `filing_signals` inputs) into a
strictly JSON-serializable, beginner-learnable research brief and full-depth
Markdown memo.

Pure standard library only: zero network calls, zero secrets, zero invented
financial figures. Missing inputs remain `None` and are flagged explicitly as
data gaps. Research only — never places orders or gives guaranteed forecasts.
"""

from __future__ import annotations

from decimal import Decimal
import json
import math
from pathlib import Path
from typing import Any

from .reader import stock_summary, warning_text

__all__ = ["build_research_brief", "render_research_markdown"]

RESEARCH_DISCLAIMER = (
    "Research only — not investment advice or a trade order. Public quotes and "
    "external filings/news may be delayed or unverified; verify official NSE/BSE "
    "disclosures and broker-verified prices before making any decision. "
    "Scenarios and triggers are not guarantees."
)

_HIGH_SEVERITY_FILING_CATS = (
    "dilution_warrants",
    "promoter_pledge",
    "auditor_governance",
    "debt_covenants",
    "regulatory_litigation",
)

_POSITION_PLAIN: dict[str, str] = {
    "below_support": "Below Price Floor (weak zone)",
    "at_support": "Right at Price Floor (buyers tested)",
    "inside_range": "Inside recent 20-day range",
    "at_resistance": "Right at Price Ceiling (sellers tested)",
    "above_resistance": "Above Price Ceiling (breakout zone)",
    "flat_range": "Flat 20-day range",
    "insufficient_bars": "Not enough daily history (<21 bars)",
}

_DIRECTION_PLAIN: dict[str, str] = {
    "up": "Up (↑)",
    "down": "Down (↓)",
    "both": "Up or Down (↕)",
}

_VERDICT_PLAIN: dict[str, str] = {
    "APPROVE": "Checks passed — research call is complete and consistent.",
    "APPROVE_WITH_WARNINGS": "Usable with cautions — review the flagged notes before relying on it.",
    "REVISE": "Incomplete — strengthen rationale, counter-case, or invalidation rules first.",
    "BLOCK": "Blocked — do not act yet. Resolve the safety or stale-data blocker(s) first.",
}


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _round_opt(val: Any, ndigits: int = 2) -> float | None:
    num = _finite(val)
    return round(num, ndigits) if num is not None else None


def _clamp_score(val: float) -> int:
    return int(round(max(0.0, min(100.0, val))))


def _interp_score(val: float, anchors: list[tuple[float, float]]) -> float:
    """Piecewise-linear monotonic score mapping from sorted (input, score) anchors."""
    if val <= anchors[0][0]:
        return anchors[0][1]
    if val >= anchors[-1][0]:
        return anchors[-1][1]
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x0 <= val <= x1:
            if x1 == x0:
                return y1
            t = (val - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)
    return anchors[-1][1]


def _score_status(score: int | None) -> str:
    if score is None:
        return "missing"
    if score >= 70:
        return "strong"
    if score >= 45:
        return "mixed"
    return "caution"


def _fmt_inr(val: float | None, decimals: int = 2) -> str:
    num = _finite(val)
    if num is None:
        return "n/a"
    sign = "−" if num < 0 else ""
    return f"{sign}₹{abs(num):,.{decimals}f}"


def _fmt_pct(val: float | None, decimals: int = 1, signed: bool = False) -> str:
    num = _finite(val)
    if num is None:
        return "n/a"
    if signed:
        sign = "+" if num > 0 else ("−" if num < 0 else "")
        return f"{sign}{abs(num):.{decimals}f}%"
    return f"{num:.{decimals}f}%"


def _sanitize_json(obj: Any) -> Any:
    """Recursively convert values into strict RFC 8259 JSON (no NaN/Inf)."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, (float, Decimal)):
        try:
            num = float(obj)
        except (TypeError, ValueError, ArithmeticError):
            return None
        return num if math.isfinite(num) else None
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_sanitize_json(v) for v in obj]
    return str(obj)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        text = str(raw).strip()
        if not text:
            continue
        norm = text.lower()
        if norm in seen:
            continue
        seen.add(norm)
        out.append(text)
    return out


def _pick_pct(fund: dict[str, Any], pct_keys: tuple[str, ...], frac_keys: tuple[str, ...]) -> float | None:
    """Read an explicit percentage key, or convert an explicit fraction key (* 100)."""
    for k in pct_keys:
        num = _finite(fund.get(k))
        if num is not None:
            return num
    for k in frac_keys:
        num = _finite(fund.get(k))
        if num is not None:
            return num * 100.0
    return None


def _pick_num(data: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for k in keys:
        num = _finite(data.get(k))
        if num is not None:
            return num
    return None


def _friendly_flag(text: str) -> str:
    """Attach a brief plain-English prefix for well-known judge flag codes."""
    raw = warning_text(str(text).strip())
    prefixes = {
        "gate_override:": "Safety gate forced action — ",
        "stale_data:": "Outdated or missing price time — ",
        "delayed_public_data:": "Delayed public quote — ",
        "weak_rationale:": "Reason too thin — ",
        "missing_invalidation:": "Missing exit/re-check rule — ",
        "missing_counter_case:": "Missing opposing risk case — ",
        "missing_levels_20:": "Missing 20-day Price Floor/Ceiling — ",
        "thin_peer_set:": "Too few peer stocks — ",
        "overconfident_with_gaps:": "Confidence trimmed for open gaps — ",
        "weak_reward_risk:": "Low Potential Gain vs Drop — ",
        "near_resistance:": "Price close to Ceiling — ",
        "missing_review_date:": "Missing next review date — ",
    }
    for prefix, label in prefixes.items():
        if raw.startswith(prefix):
            detail = raw[len(prefix) :].strip()
            return f"{label}{detail}"
    return raw


def _matched_filing_entries(filings: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(filings, dict):
        return []
    sigs = filings.get("signals")
    if not isinstance(sigs, dict):
        return []
    matched = filings.get("matched_categories")
    keys = [str(k) for k in matched] if isinstance(matched, list) else list(sigs.keys())
    out: list[dict[str, Any]] = []
    for key in keys:
        info = sigs.get(key)
        if not isinstance(info, dict):
            continue
        count = int(_finite(info.get("count")) or 0)
        if count <= 0:
            continue
        citations = info.get("citations") if isinstance(info.get("citations"), list) else []
        first_cit = citations[0] if citations and isinstance(citations[0], dict) else {}
        out.append(
            {
                "key": key,
                "plain_label": str(info.get("plain_label") or key),
                "technical_term": str(info.get("technical_term") or key),
                "severity": str(info.get("severity") or "watch"),
                "count": count,
                "excerpt": str(first_cit.get("excerpt") or "").strip(),
                "doc_date": str(first_cit.get("doc_date") or "").strip(),
                "title": str(first_cit.get("title") or "").strip(),
                "injection_flags": list(first_cit.get("injection_flags") or []),
            }
        )
    return out


def _normalize_corp_actions(actions: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not isinstance(actions, list):
        return []
    out: list[dict[str, Any]] = []
    for row in actions:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind") or "").strip().lower()
        ex_date = str(row.get("ex_date") or row.get("date") or "").strip()
        plain = str(row.get("plain_label") or kind.title() or "Corporate Action").strip()
        note = str(row.get("note") or "").strip()
        factor = _finite(row.get("factor"))
        source = str(row.get("source") or "").strip()
        out.append(
            {
                "kind": kind or "other",
                "ex_date": ex_date or "date unknown",
                "plain_label": plain,
                "factor": round(factor, 4) if factor is not None else None,
                "note": note,
                "source": source,
            }
        )
    return out


def _build_scorecard(
    report: dict[str, Any],
    fund: dict[str, Any] | None,
    filing_hits: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Build the 5-Factor Institutional Scorecard (0-100 or None when missing)."""
    levels = report.get("levels") if isinstance(report.get("levels"), dict) else {}
    judge = report.get("judge") if isinstance(report.get("judge"), dict) else {}
    oracle = report.get("oracle") if isinstance(report.get("oracle"), dict) else {}
    stress = report.get("stress") if isinstance(report.get("stress"), dict) else {}
    mc = report.get("mc") if isinstance(report.get("mc"), dict) else {}
    regime = report.get("regime") if isinstance(report.get("regime"), dict) else {}
    corp_guard = report.get("corporate_action_guard") if isinstance(report.get("corporate_action_guard"), dict) else {}
    completed_close = _finite(report.get("completed_close"))
    f = fund if isinstance(fund, dict) else {}

    # 1. Sales & Growth
    growth_parts: list[tuple[float, float]] = []
    growth_ev: list[str] = []
    rev_g = _pick_pct(f, ("revenue_growth_pct", "sales_growth_pct"), ("revenue_cagr", "revenue_growth"))
    if rev_g is not None:
        growth_parts.append((_interp_score(rev_g, [(-10, 10), (0, 35), (10, 60), (20, 80), (35, 95)]), 0.40))
        growth_ev.append(f"Sales growth/CAGR: {_fmt_pct(rev_g, signed=True)}")
    pat_g = _pick_pct(
        f,
        ("pat_growth_pct", "profit_growth_pct", "eps_growth_pct"),
        ("profit_cagr", "eps_growth"),
    )
    if pat_g is not None:
        growth_parts.append((_interp_score(pat_g, [(-15, 10), (0, 35), (12, 60), (25, 82), (40, 95)]), 0.35))
        growth_ev.append(f"Profit/EPS growth: {_fmt_pct(pat_g, signed=True)}")
    mg = _pick_pct(f, ("ebitda_margin_pct", "operating_margin_pct", "margin_pct"), ("margin",))
    mg_chg = _pick_pct(f, ("margin_change_pct",), ("margin_change",))
    if mg is not None:
        mg_score = _interp_score(mg, [(0, 20), (8, 45), (15, 68), (25, 88)])
        if mg_chg is not None:
            mg_score += max(-10.0, min(10.0, mg_chg * 2.0))
            growth_ev.append(f"Operating Profit % (margin): {_fmt_pct(mg)} ({_fmt_pct(mg_chg, signed=True)} YoY)")
        else:
            growth_ev.append(f"Operating Profit % (margin): {_fmt_pct(mg)}")
        growth_parts.append((mg_score, 0.25))

    if growth_parts:
        w_sum = sum(w for _, w in growth_parts)
        g_score = _clamp_score(sum(s * w for s, w in growth_parts) / w_sum)
        partial_note = " (partial inputs)" if len(growth_parts) < 3 else ""
        g_reason = (
            f"Strong sales and profit momentum{partial_note}."
            if g_score >= 70
            else (
                f"Mixed growth or margin picture{partial_note} — confirm sustainability next quarter."
                if g_score >= 45
                else f"Weak or shrinking growth/margins{partial_note}."
            )
        )
    else:
        g_score = None
        g_reason = "Sales and profit growth data were not supplied, so this factor is intentionally unscored."
    growth_card = {
        "label": "Sales & Growth",
        "tech_term": "Revenue / PAT CAGR & Margin",
        "score": g_score,
        "status": _score_status(g_score),
        "plain_reason": g_reason,
        "evidence": growth_ev,
    }

    # 2. Real Cash & Safety
    safety_parts: list[tuple[float, float]] = []
    safety_ev: list[str] = []
    ocf = _pick_num(f, ("ocf", "ocf_cr"))
    fcf = _pick_num(f, ("fcf", "fcf_cr"))
    pat_val = _pick_num(f, ("pat_cr", "net_income", "profit"))
    ocf_pat = _pick_num(f, ("ocf_pat_ratio", "ocf_pat"))
    if ocf_pat is None and ocf is not None and pat_val is not None and pat_val > 0:
        ocf_pat = ocf / pat_val
    unit = str(f.get("currency_unit") or "cr").strip()
    if ocf_pat is not None:
        c_score = _interp_score(ocf_pat, [(-0.2, 15), (0.3, 35), (0.6, 55), (0.9, 78), (1.2, 92)])
        if fcf is not None:
            c_score += 8.0 if fcf > 0 else -8.0
        safety_parts.append((max(5.0, min(98.0, c_score)), 0.30))
        safety_ev.append(f"Cash vs profit (OCF/PAT): {ocf_pat:.2f}×")
    elif ocf is not None:
        c_score = 72.0 if ocf > 0 else (45.0 if ocf == 0 else 20.0)
        if fcf is not None:
            c_score += 8.0 if fcf > 0 else -8.0
        safety_parts.append((max(5.0, min(98.0, c_score)), 0.25))
        safety_ev.append(f"Real cash earned (OCF): {ocf:,.2f} {unit}")
    if fcf is not None:
        safety_ev.append(f"Leftover cash (FCF): {fcf:,.2f} {unit}")
        if ocf is None and ocf_pat is None:
            safety_parts.append((72.0 if fcf > 0 else 28.0, 0.15))

    de = _pick_num(f, ("debt_equity", "debt_to_equity"))
    if de is not None:
        safety_parts.append((_interp_score(de, [(0.0, 92), (0.3, 78), (0.7, 60), (1.2, 38), (2.0, 18)]), 0.20))
        safety_ev.append(f"Debt/Equity: {de:.2f}×")
    ic = _pick_num(f, ("interest_coverage",))
    if ic is not None:
        safety_parts.append((_interp_score(ic, [(1.0, 15), (2.0, 42), (4.0, 70), (8.0, 90)]), 0.15))
        safety_ev.append(f"Interest cover: {ic:.2f}×")
    pledge = _pick_pct(f, ("promoter_pledge_pct", "pledge_pct"), ("pledge",))
    if pledge is not None:
        safety_parts.append((_interp_score(pledge, [(0.0, 92), (5.0, 70), (15.0, 42), (30.0, 15)]), 0.15))
        safety_ev.append(f"Owner pledged shares: {_fmt_pct(pledge)}")
    dil = _pick_pct(f, ("dilution_pct",), ("dilution",))
    if dil is not None:
        safety_parts.append((_interp_score(dil, [(0.0, 88), (2.0, 72), (5.0, 55), (10.0, 35), (20.0, 14)]), 0.15))
        safety_ev.append(f"Extra shares dilution: {_fmt_pct(dil, signed=True)}")
    pio = _pick_num(f, ("piotroski_f",))
    if pio is not None:
        pio_clamped = max(0.0, min(9.0, pio))
        safety_parts.append(((pio_clamped / 9.0) * 100.0, 0.15))
        safety_ev.append(f"Piotroski F-Score: {pio_clamped:.0f}/9")
    alt_z = _pick_num(f, ("altman_z",))
    if alt_z is not None:
        safety_parts.append((85.0 if alt_z > 2.99 else (55.0 if alt_z >= 1.81 else 20.0), 0.10))
        safety_ev.append(f"Altman Z-Score: {alt_z:.2f}")
    ben_m = _pick_num(f, ("beneish_m",))
    if ben_m is not None:
        safety_parts.append((22.0 if ben_m > -1.78 else 80.0, 0.10))
        safety_ev.append(f"Beneish M-Score: {ben_m:.2f}" + (" (red flag)" if ben_m > -1.78 else " (clean screen)"))
    # Bank / NBFC ratios when present
    gnpa = _pick_pct(f, ("gnpa_pct",), ("gnpa",))
    if gnpa is not None:
        safety_parts.append((_interp_score(gnpa, [(1.0, 90), (2.5, 76), (5.0, 50), (8.0, 22)]), 0.20))
        safety_ev.append(f"Gross NPAs: {_fmt_pct(gnpa)}")
    car = _pick_pct(f, ("car_pct",), ("car",))
    if car is not None:
        safety_parts.append((_interp_score(car, [(10.0, 25), (12.5, 65), (15.0, 86), (18.0, 92)]), 0.15))
        safety_ev.append(f"Capital ratio (CAR): {_fmt_pct(car)}")

    high_filing_hits = [h for h in filing_hits if h["severity"] == "high" and h["key"] in _HIGH_SEVERITY_FILING_CATS]
    if safety_parts:
        w_sum = sum(w for _, w in safety_parts)
        raw_s = sum(s * w for s, w in safety_parts) / w_sum
        if high_filing_hits:
            penalty = min(18.0, 6.0 * len(high_filing_hits))
            raw_s -= penalty
            labels = ", ".join(h["plain_label"] for h in high_filing_hits[:3])
            safety_ev.append(f"High-severity filing cues ({len(high_filing_hits)}): {labels}")
        s_score = _clamp_score(raw_s)
        s_reason = (
            "Balance sheet, cash generation, and dilution look healthy based on supplied figures."
            if s_score >= 70
            else (
                "Mixed cash/debt/dilution safety profile — watch cash conversion and extra shares."
                if s_score >= 45
                else "Caution: weak cash conversion, leverage, dilution, or filing red flags need scrutiny."
            )
        )
    else:
        s_score = None
        if high_filing_hits:
            safety_ev.append(
                f"{len(high_filing_hits)} filing risk category hit(s) found, but numeric cash/debt figures are missing."
            )
        s_reason = "Cash flow, debt, and pledge numbers were not supplied, so safety cannot be scored quantitatively."
    safety_card = {
        "label": "Real Cash & Safety",
        "tech_term": "OCF / FCF, Debt, Pledge & Dilution",
        "score": s_score,
        "status": _score_status(s_score),
        "plain_reason": s_reason,
        "evidence": safety_ev,
    }

    # 3. Fair Price vs History/Peers
    peer_stats = oracle.get("peer_stats") if isinstance(oracle.get("peer_stats"), dict) else {}
    pe = _pick_num(f, ("pe", "pe_ratio")) or _pick_num(peer_stats, ("target_pe",))
    peer_pe = _pick_num(f, ("peer_median_pe", "peer_pe")) or _pick_num(peer_stats, ("median_pe",))
    hist_pe = _pick_num(f, ("hist_median_pe", "historical_pe"))
    pb = _pick_num(f, ("pb", "pb_ratio"))
    ev_ebitda = _pick_num(f, ("ev_ebitda",))
    ps = _pick_num(f, ("ps_ratio", "ps"))
    peg = _pick_num(f, ("peg",))
    div_y = _pick_pct(f, ("dividend_yield_pct",), ("dividend_yield",))

    val_parts: list[tuple[float, float]] = []
    val_ev: list[str] = []
    if pe is not None and pe > 0:
        if peer_pe is not None and peer_pe > 0:
            ratio_p = pe / peer_pe
            val_parts.append((_interp_score(ratio_p, [(0.7, 88), (0.9, 76), (1.0, 65), (1.25, 45), (1.6, 20)]), 0.45))
            val_ev.append(f"Years of Profit Paid (P/E): {pe:.1f}× vs peer median {peer_pe:.1f}×")
        elif hist_pe is not None and hist_pe > 0:
            ratio_h = pe / hist_pe
            val_parts.append((_interp_score(ratio_h, [(0.7, 88), (0.9, 76), (1.0, 65), (1.25, 45), (1.6, 20)]), 0.45))
            val_ev.append(f"Years of Profit Paid (P/E): {pe:.1f}× vs own history {hist_pe:.1f}×")
        else:
            val_parts.append((_interp_score(pe, [(10, 82), (18, 68), (25, 55), (38, 35), (55, 18)]), 0.35))
            val_ev.append(f"Years of Profit Paid (P/E): {pe:.1f}× (no peer/history median supplied)")
    if peg is not None and peg > 0:
        val_parts.append((_interp_score(peg, [(0.6, 88), (1.0, 74), (1.5, 58), (2.5, 32), (3.5, 18)]), 0.25))
        val_ev.append(f"PEG ratio: {peg:.2f}×")
    if ev_ebitda is not None and ev_ebitda > 0:
        val_parts.append((_interp_score(ev_ebitda, [(7, 84), (14, 65), (22, 42), (32, 20)]), 0.25))
        val_ev.append(f"EV/EBITDA: {ev_ebitda:.1f}×")
    if pb is not None and pb > 0:
        val_parts.append((_interp_score(pb, [(1.2, 82), (2.5, 68), (4.5, 48), (8.0, 22)]), 0.20))
        val_ev.append(f"Price/Book (P/B): {pb:.2f}×")
    if ps is not None and ps > 0:
        val_parts.append((_interp_score(ps, [(1.5, 80), (3.5, 60), (6.0, 40), (10.0, 20)]), 0.20))
        val_ev.append(f"Price/Sales (P/S): {ps:.2f}×")
    if div_y is not None and div_y > 0:
        val_ev.append(f"Dividend yield: {_fmt_pct(div_y, decimals=2)}")

    if val_parts:
        w_sum = sum(w for _, w in val_parts)
        v_score = _clamp_score(sum(s * w for s, w in val_parts) / w_sum)
        bench_note = "" if (peer_pe or hist_pe) else " (no peer/history median provided)"
        v_reason = (
            f"Valuation looks reasonable against supplied benchmarks{bench_note}."
            if v_score >= 70
            else (
                f"Valuation sits in a middle zone — verify growth justifies the price{bench_note}."
                if v_score >= 45
                else f"Expensive multiple leaves little margin for disappointment{bench_note}."
            )
        )
    else:
        v_score = None
        v_reason = "No P/E, P/B, EV/EBITDA, or peer multiples were supplied, so fair price is unscored."
    fair_card = {
        "label": "Fair Price vs History/Peers",
        "tech_term": "P/E, P/B, EV/EBITDA & Peer Gap",
        "score": v_score,
        "status": _score_status(v_score),
        "plain_reason": v_reason,
        "evidence": val_ev,
    }

    # 4. Price Trend & Position
    s1 = _finite(levels.get("s1") if levels.get("s1") is not None else levels.get("support"))
    r1 = _finite(levels.get("r1") if levels.get("r1") is not None else levels.get("resistance"))
    sufficient_bars = bool(levels.get("sufficient_bars")) or (s1 is not None and r1 is not None)
    rsi14 = _finite(levels.get("rsi14"))
    sma20 = _finite(levels.get("sma20"))
    sma50 = _finite(levels.get("sma50"))
    sma200 = _finite(levels.get("sma200"))
    rr = _finite(judge.get("reward_risk"))
    ch_pct = _finite(judge.get("channel_pct"))
    if ch_pct is None and completed_close is not None and s1 is not None and r1 is not None and r1 > s1:
        ch_pct = max(0.0, min(100.0, ((completed_close - s1) / (r1 - s1)) * 100.0))

    trend_parts: list[tuple[float, float]] = []
    trend_ev: list[str] = []
    if completed_close is not None and sufficient_bars and s1 is not None and r1 is not None:
        pos = str(levels.get("position") or "")
        if pos == "above_resistance":
            pos_score = 72.0
        elif pos == "below_support":
            pos_score = 26.0
        elif ch_pct is not None:
            pos_score = _interp_score(ch_pct, [(0, 62), (35, 76), (65, 68), (90, 48), (100, 42)])
        else:
            pos_score = 55.0
        trend_parts.append((pos_score, 0.35))
        trend_ev.append(
            f"Close {_fmt_inr(completed_close)} vs Floor {_fmt_inr(s1)} / Ceiling {_fmt_inr(r1)}"
            + (f" ({ch_pct:.0f}% up channel)" if ch_pct is not None else "")
        )
        if rr is not None:
            trend_parts.append((_interp_score(rr, [(0.3, 22), (0.8, 45), (1.2, 65), (2.0, 84), (3.0, 92)]), 0.25))
            trend_ev.append(f"Potential Gain vs Drop (R:R): {rr:.2f}×")
        if sma20 is not None:
            trend_parts.append((74.0 if completed_close >= sma20 else 36.0, 0.15))
            trend_ev.append(f"20-day avg (SMA20): {_fmt_inr(sma20)}")
        if sma50 is not None:
            trend_parts.append((78.0 if completed_close >= sma50 else 34.0, 0.15))
            trend_ev.append(f"50-day avg (SMA50): {_fmt_inr(sma50)}")
        if sma200 is not None:
            trend_ev.append(f"200-day avg (SMA200): {_fmt_inr(sma200)}")
        if rsi14 is not None:
            if 40.0 <= rsi14 <= 62.0:
                rsi_score = 74.0
            elif 62.0 < rsi14 <= 70.0:
                rsi_score = 62.0
            elif rsi14 > 70.0:
                rsi_score = 42.0
            elif 30.0 <= rsi14 < 40.0:
                rsi_score = 48.0
            else:
                rsi_score = 34.0
            trend_parts.append((rsi_score, 0.15))
            trend_ev.append(f"Speed/Stretch Meter (RSI14): {rsi14:.1f}")

    if trend_parts:
        w_sum = sum(w for _, w in trend_parts)
        t_score = _clamp_score(sum(s * w for s, w in trend_parts) / w_sum)
        t_reason = (
            "Price sits constructively relative to its recent 20-day zone and averages."
            if t_score >= 70
            else (
                "Mixed trend or tight room to the Price Ceiling — technicals alone never justify a trade."
                if t_score >= 45
                else "Weak or stretched price position; wait for stabilization and fundamental confirmation."
            )
        )
    else:
        t_score = None
        bars_n = int(_finite(report.get("bars_completed")) or _finite(levels.get("bars_used")) or 0)
        t_reason = (
            f"Only {bars_n} completed daily bar(s) available; need at least 21 bars before scoring Price Floor/Ceiling."
        )
    trend_card = {
        "label": "Price Trend & Position",
        "tech_term": "20D Channel, SMA & RSI(14)",
        "score": t_score,
        "status": _score_status(t_score),
        "plain_reason": t_reason,
        "evidence": trend_ev,
    }

    # 5. Smoothness & Risk
    ann_vol_pct = _finite(levels.get("ann_vol_pct"))
    max_dd_pct = _finite(levels.get("max_drawdown_pct"))
    pos_val = _finite(stress.get("position_value_inr")) or _finite(mc.get("position_value_inr"))
    fat_mc = mc.get("fat_tail_jump") if isinstance(mc.get("fat_tail_jump"), dict) else {}
    es99 = _finite(fat_mc.get("es99_loss"))
    regime_code = str(regime.get("regime") or "").strip().lower()
    suspect_cliff = bool(corp_guard.get("suspect_corporate_action"))
    is_stale = bool(report.get("stale"))

    risk_parts: list[tuple[float, float]] = []
    risk_ev: list[str] = []
    if ann_vol_pct is not None:
        risk_parts.append((_interp_score(ann_vol_pct, [(15, 88), (25, 72), (35, 55), (50, 35), (70, 14)]), 0.40))
        risk_ev.append(f"Yearly Price Swing: {_fmt_pct(ann_vol_pct)}")
    if max_dd_pct is not None:
        dd_abs = abs(max_dd_pct)
        risk_parts.append((_interp_score(dd_abs, [(10, 88), (20, 70), (33.5, 48), (50, 25), (65, 12)]), 0.35))
        risk_ev.append(f"Biggest Past Drop (MaxDD): {_fmt_pct(-dd_abs)}")
    if es99 is not None and pos_val is not None and pos_val > 0:
        es99_pct = (abs(es99) / pos_val) * 100.0
        risk_parts.append((_interp_score(es99_pct, [(20, 86), (35, 68), (50, 48), (65, 30), (80, 14)]), 0.25))
        risk_ev.append(f"Crash-Aware Worst-Case Avg Loss (ES 99%): {_fmt_inr(abs(es99), 0)} ({es99_pct:.1f}%)")
    if regime_code:
        reg_score = {"risk_on": 78.0, "range_bound": 60.0, "risk_off": 40.0, "stress": 22.0}.get(regime_code)
        if reg_score is not None:
            risk_parts.append((reg_score, 0.15))
            risk_ev.append(f"Market Mood: {regime.get('plain_label') or regime_code}")

    if risk_parts:
        w_sum = sum(w for _, w in risk_parts)
        raw_r = sum(s * w for s, w in risk_parts) / w_sum
        if suspect_cliff:
            raw_r -= 12.0
            risk_ev.append("Unadjusted split/bonus cliff detected in price history")
        if is_stale:
            raw_r -= 10.0
            risk_ev.append("Price timestamp is stale — risk numbers may be outdated")
        r_score = _clamp_score(raw_r)
        r_reason = (
            "Relatively steady price behavior with contained past drops."
            if r_score >= 70
            else (
                "Moderate swings and drawdown risk — size positions cautiously."
                if r_score >= 45
                else "High price swings, deep past drop, or data/regime stress — protect downside first."
            )
        )
    else:
        r_score = None
        r_reason = "Price swings and past drawdown could not be measured due to missing history."
    risk_card = {
        "label": "Smoothness & Risk",
        "tech_term": "Volatility, MaxDD, ES 99% & Regime",
        "score": r_score,
        "status": _score_status(r_score),
        "plain_reason": r_reason,
        "evidence": risk_ev,
    }

    return {
        "growth_sales": growth_card,
        "cash_safety": safety_card,
        "fair_price": fair_card,
        "price_trend": trend_card,
        "risk_stability": risk_card,
    }


def _build_investor_view(
    report: dict[str, Any],
    fund: dict[str, Any] | None,
    filing_hits: list[dict[str, Any]],
    watch_levels: dict[str, Any],
    judge_summary: dict[str, Any],
) -> dict[str, Any]:
    levels = report.get("levels") if isinstance(report.get("levels"), dict) else {}
    decision = report.get("decision") if isinstance(report.get("decision"), dict) else {}
    stress = report.get("stress") if isinstance(report.get("stress"), dict) else {}
    mc = report.get("mc") if isinstance(report.get("mc"), dict) else {}
    regime = report.get("regime") if isinstance(report.get("regime"), dict) else {}
    sentinel = report.get("sentinel") if isinstance(report.get("sentinel"), dict) else {}
    corp_guard = report.get("corporate_action_guard") if isinstance(report.get("corporate_action_guard"), dict) else {}
    f = fund if isinstance(fund, dict) else {}

    close = watch_levels["completed_close_inr"]
    s1 = watch_levels["s1_floor_inr"]
    r1 = watch_levels["r1_ceiling_inr"]
    lo52 = watch_levels["low_52w_inr"]
    hi52 = watch_levels["high_52w_inr"]
    rr = watch_levels["reward_risk"]
    intraday = watch_levels["intraday_ref_inr"]

    if close is not None and s1 is not None and r1 is not None:
        rr_txt = f"Potential Gain vs Drop (R:R) is {rr:.2f}×." if rr is not None else "Potential Gain vs Drop (R:R) is unavailable at/below floor."
        zone_parts = [
            f"Completed close {_fmt_inr(close)} ({report.get('completed_date') or 'date n/a'}) sits {watch_levels['position_plain'].lower()} — "
            f"Price Floor (S1) {_fmt_inr(s1)} to Price Ceiling (R1) {_fmt_inr(r1)}. {rr_txt}"
        ]
    elif close is not None:
        zone_parts = [
            f"Completed close {_fmt_inr(close)} ({report.get('completed_date') or 'date n/a'}), "
            f"but only {watch_levels['bars_completed']} completed daily bar(s) exist so 20-day Price Floor/Ceiling (S1/R1) are withheld."
        ]
    else:
        zone_parts = ["No usable completed daily close is available yet — Price Floor and Ceiling cannot be assessed."]

    if lo52 is not None and hi52 is not None:
        zone_parts.append(f"Observed 52-week range: {_fmt_inr(lo52)} to {_fmt_inr(hi52)}.")
    if intraday is not None:
        zone_parts.append(f"Separate intraday reference: {_fmt_inr(intraday)} (excluded from Floor/Ceiling).")

    upside: list[str] = []
    if decision.get("bull_case"):
        upside.append(str(decision["bull_case"]).strip())
    rev_g = _pick_pct(f, ("revenue_growth_pct", "sales_growth_pct"), ("revenue_cagr", "revenue_growth"))
    if rev_g is not None and rev_g > 0:
        upside.append(f"Reported sales growth/CAGR of {_fmt_pct(rev_g, signed=True)} supports operating scale if sustained.")
    pat_g = _pick_pct(f, ("pat_growth_pct", "profit_growth_pct", "eps_growth_pct"), ("profit_cagr", "eps_growth"))
    if pat_g is not None and pat_g > 0:
        upside.append(f"Profit/EPS growth of {_fmt_pct(pat_g, signed=True)} expands per-share earnings power if cash follows.")
    ocf = _pick_num(f, ("ocf", "ocf_cr"))
    fcf = _pick_num(f, ("fcf", "fcf_cr"))
    unit = str(f.get("currency_unit") or "cr").strip()
    if fcf is not None and fcf > 0:
        upside.append(f"Positive leftover cash (FCF) of {fcf:,.2f} {unit} gives flexibility without extra borrowing.")
    elif ocf is not None and ocf > 0:
        upside.append(f"Positive real cash earned (OCF) of {ocf:,.2f} {unit} backs reported profits.")
    if hi52 is not None and close is not None and hi52 > close:
        up_pct = ((hi52 / close) - 1.0) * 100.0
        upside.append(f"Retesting the 52-week high {_fmt_inr(hi52)} would mean {_fmt_pct(up_pct, signed=True)} from completed close (not guaranteed).")
    if str(regime.get("regime") or "").lower() == "risk_on":
        upside.append(f"Broad Market Mood is supportive: {regime.get('plain_label') or 'Risk-On'}.")
    if not upside:
        upside.append("Verify earnings growth, cash flow, and official filings before assuming any upside case.")

    risks: list[str] = []
    if report.get("stale"):
        risks.append("Price timestamp is stale or missing — acting on outdated quotes risks bad entry prices.")
    if corp_guard.get("suspect_corporate_action"):
        risks.append("Possible unadjusted split/bonus price cliff detected — historical levels and drops may be distorted.")
    worst_loss = _finite(stress.get("worst_case_loss_inr"))
    if worst_loss is not None:
        risks.append(
            f"Worst modeled crash scenario ({stress.get('worst_case_id') or 'tail_shock'}): "
            f"{_fmt_inr(-abs(worst_loss), 0)} on this position size."
        )
    fat_mc = mc.get("fat_tail_jump") if isinstance(mc.get("fat_tail_jump"), dict) else {}
    es99 = _finite(fat_mc.get("es99_loss"))
    if es99 is not None:
        risks.append(
            f"Crash-Aware Worst-Case Avg Loss (ES 99%): {_fmt_inr(abs(es99), 0)} inside the worst 1% of simulated years."
        )
    dil = _pick_pct(f, ("dilution_pct",), ("dilution",))
    if dil is not None and dil > 0:
        risks.append(f"Extra shares effect (dilution) of {_fmt_pct(dil)} shrinks each existing share's profit slice.")
    pledge = _pick_pct(f, ("promoter_pledge_pct", "pledge_pct"), ("pledge",))
    if pledge is not None and pledge > 0:
        risks.append(f"Owner share loans (promoter pledge) of {_fmt_pct(pledge)} can spark forced selling in drops.")
    if ocf is not None and ocf < 0:
        risks.append(f"Negative real cash earned (OCF {ocf:,.2f} {unit}) raises working-capital or funding strain.")
    max_dd = _finite(levels.get("max_drawdown_pct"))
    if max_dd is not None and abs(max_dd) >= 20.0:
        risks.append(f"Biggest past drop (MaxDD) reached {_fmt_pct(-abs(max_dd))}, showing sharp downside swings.")
    ann_vol = _finite(levels.get("ann_vol_pct"))
    if ann_vol is not None and ann_vol >= 40.0:
        risks.append(f"High Yearly Price Swing ({_fmt_pct(ann_vol)}) can shake out impatient holders.")
    for hit in filing_hits:
        if hit["severity"] == "high":
            risks.append(f"Filing cue — {hit['plain_label']} ({hit['count']} hit(s); untrusted text — verify full filing).")
    for threat in sentinel.get("threats") or []:
        if isinstance(threat, dict) and threat.get("summary"):
            risks.append(str(threat["summary"]).strip())
    if decision.get("bear_case"):
        risks.append(str(decision["bear_case"]).strip())

    conditions: list[str] = []
    for blk in judge_summary["blockers"]:
        conditions.append(f"STOP / Resolve first: {blk}")
    if watch_levels["invalidation_rule"]:
        conditions.append(f"Re-check / invalidation trigger: {watch_levels['invalidation_rule']}")
    if not watch_levels["sufficient_bars"]:
        conditions.append("Wait until at least 21 completed daily bars accumulate before using Price Floor/Ceiling levels.")
    if report.get("delayed", True) or not report.get("verified", False):
        conditions.append("Confirm a broker-verified live price and official NSE/BSE filings before making any capital decision.")
    if f == {}:
        conditions.append("Load verified annual/quarterly statements (sales, cash flow, debt, P/E) before moving past WATCHLIST.")
    if watch_levels["next_review_date"]:
        conditions.append(f"Scheduled review date: {watch_levels['next_review_date']}.")

    return {
        "plain_title": "What Matters Most to You (Investor View)",
        "price_vs_zone": " ".join(zone_parts),
        "upside_drivers": _dedupe(upside)[:5],
        "main_risks": _dedupe(risks)[:6],
        "wait_or_act_conditions": _dedupe(conditions)[:5],
    }


def _build_company_view(
    report: dict[str, Any],
    fund: dict[str, Any] | None,
    corp_actions: list[dict[str, Any]],
    filings: dict[str, Any] | None,
    filing_hits: list[dict[str, Any]],
) -> dict[str, Any]:
    f = fund if isinstance(fund, dict) else {}
    sym = str(report.get("symbol") or "UNKNOWN")
    unit = str(f.get("currency_unit") or "cr").strip()

    # Business goal
    goal_parts: list[str] = []
    explicit_goal = str(f.get("business_goal") or f.get("guidance") or "").strip()
    if explicit_goal:
        goal_parts.append(explicit_goal)
    g_lo = _pick_num(f, ("guided_revenue_low_cr", "fy27_guided_rev_low_cr"))
    g_hi = _pick_num(f, ("guided_revenue_high_cr", "fy27_guided_rev_high_cr"))
    rev_cur = _pick_num(f, ("revenue_cr", "fy26_total_income_cr"))
    pat_cur = _pick_num(f, ("pat_cr", "fy26_pat_cr"))
    period_label = str(f.get("period") or f.get("fy_label") or (f"FY{f['year']}" if f.get("year") else "")).strip()
    if rev_cur is not None:
        base_txt = f"Latest supplied revenue ({period_label or 'reported period'}): ₹{rev_cur:,.2f} {unit}"
        if pat_cur is not None:
            base_txt += f", profit (PAT): ₹{pat_cur:,.2f} {unit}"
        goal_parts.append(base_txt + ".")
    if g_lo is not None and g_hi is not None:
        goal_parts.append(f"Management revenue target range (not guaranteed): ₹{g_lo:,.1f}–₹{g_hi:,.1f} {unit}.")
    elif g_lo is not None:
        goal_parts.append(f"Management revenue target (not guaranteed): ₹{g_lo:,.1f} {unit}.")

    guidance_hits = [h for h in filing_hits if h["key"] == "guidance_targets"]
    if guidance_hits and not goal_parts:
        gh = guidance_hits[0]
        exc = f" Excerpt: \"{gh['excerpt'][:180]}\"" if gh["excerpt"] else ""
        goal_parts.append(
            f"Indexed filing mentions management targets/outlook ({gh['doc_date'] or 'undated'}, untrusted text — verify source).{exc}"
        )

    business_goal = (
        " ".join(goal_parts)
        if goal_parts
        else (
            f"No verified management targets or revenue guidance were supplied for {sym} — "
            "ingest official NSE/BSE results and investor presentations before judging business goals."
        )
    )

    # Expansion or funding plans
    plans: list[str] = []
    for key in ("expansion_plans", "funding_plans"):
        val = f.get(key)
        if isinstance(val, list):
            plans.extend(str(x).strip() for x in val if str(x).strip())
        elif isinstance(val, str) and val.strip():
            plans.append(val.strip())
    warrants_cr = _pick_num(f, ("warrants_cr",))
    if warrants_cr is not None and warrants_cr > 0:
        plans.append(f"Fundraising / warrant overhang: ₹{warrants_cr:,.2f} {unit} (watch Extra Shares Effect).")
    swap_note = str(f.get("swap_shares_note") or "").strip()
    if swap_note:
        plans.append(f"Share-swap / acquisition note: {swap_note}")
    dil = _pick_pct(f, ("dilution_pct",), ("dilution",))
    if dil is not None and dil != 0:
        plans.append(f"Share-count change (Extra Shares Effect): {_fmt_pct(dil, signed=True)}.")
    de = _pick_num(f, ("debt_equity", "debt_to_equity"))
    debt_cr = _pick_num(f, ("debt_cr", "debt_sep26_cr"))
    if debt_cr is not None:
        plans.append(
            f"Reported debt: ₹{debt_cr:,.2f} {unit}"
            + (f" (Debt/Equity {de:.2f}×)." if de is not None else ".")
        )
    elif de is not None:
        plans.append(f"Balance-sheet leverage (Debt/Equity): {de:.2f}×.")

    for act in corp_actions[:5]:
        fac_txt = f" ({act['factor']:g}× share count)" if act["factor"] and act["factor"] != 1.0 else ""
        note_txt = f" — {act['note']}" if act["note"] else ""
        plans.append(f"Corporate action: {act['plain_label']} on {act['ex_date']}{fac_txt}{note_txt}.")

    for hit in filing_hits:
        if hit["key"] in {"dilution_warrants", "debt_covenants"}:
            exc = f" — \"{hit['excerpt'][:140]}\"" if hit["excerpt"] else ""
            plans.append(f"Filing mention ({hit['plain_label']}, {hit['count']} hit(s), untrusted text){exc}")

    if not plans:
        plans.append("No verified expansion, fundraising, debt-raise, or corporate-action disclosures were supplied in this run.")

    # Key execution risk
    explicit_exec = str(f.get("execution_risk") or "").strip()
    ocf = _pick_num(f, ("ocf", "ocf_cr"))
    if explicit_exec:
        exec_risk = explicit_exec
    elif dil is not None and dil >= 5.0:
        exec_risk = (
            f"New share dilution ({_fmt_pct(dil)}) requires profits to grow fast enough just to protect earnings per share."
        )
    elif ocf is not None and ocf < 0:
        exec_risk = (
            f"Turning sales into bank cash: negative real cash earned (OCF {ocf:,.2f} {unit}) can slow expansion or force extra borrowing."
        )
    elif any(h["severity"] == "high" for h in filing_hits):
        first_hi = next(h for h in filing_hits if h["severity"] == "high")
        exec_risk = (
            f"Filing risk cue in {first_hi['plain_label']} ({first_hi['count']} citation(s)) — verify impact directly in the official filing."
        )
    elif bool((report.get("corporate_action_guard") or {}).get("suspect_corporate_action")):
        exec_risk = "Unadjusted split/bonus cliff in price history makes past execution trends unreliable until verified."
    else:
        exec_risk = "Missing fundamental statements and/or local filings leave execution risk unverified."

    # Company data gaps
    gaps: list[str] = []
    if not f:
        gaps.append("Structured fundamental statements (sales, profit, cash flow, debt, P/E) were not provided.")
    else:
        if rev_cur is None and _pick_pct(f, ("revenue_growth_pct", "sales_growth_pct"), ("revenue_cagr",)) is None:
            gaps.append("Sales growth / revenue total missing from fundamentals.")
        if ocf is None and _pick_num(f, ("ocf_pat_ratio", "ocf_pat")) is None:
            gaps.append("Operating cash flow (OCF) missing — cannot confirm profit turns into cash.")
        if _pick_num(f, ("pe", "pe_ratio")) is None:
            gaps.append("Valuation multiple (P/E) missing.")
        if _pick_num(f, ("peer_median_pe", "peer_pe")) is None:
            gaps.append("Direct peer median valuation missing.")
    indexed_docs = int(_finite((filings or {}).get("indexed_documents")) or 0)
    if indexed_docs == 0:
        gaps.append(f"No local NSE/BSE filings indexed for {sym}; absence of matches is NOT proof of zero risk.")
    if isinstance(filings, dict):
        for g in filings.get("gaps") or []:
            gaps.append(str(g))
        if filings.get("injection_warnings"):
            gaps.append("Indexed filing text triggered prompt-injection alerts — treated strictly as untrusted data.")
    if not corp_actions:
        gaps.append("No verified corporate-action ledger passed (splits, bonuses, rights, dividends).")

    return {
        "plain_title": "What the Company Is Trying to Do (Business View)",
        "business_goal": business_goal,
        "expansion_or_funding": _dedupe(plans)[:6],
        "key_execution_risk": exec_risk,
        "data_gaps": _dedupe(gaps)[:8],
    }


def _build_catalysts(
    report: dict[str, Any],
    fund: dict[str, Any] | None,
    corp_actions: list[dict[str, Any]],
    filing_hits: list[dict[str, Any]],
    watch_levels: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return top 3-5 ranked concrete, non-guaranteed price-moving triggers."""
    candidates: list[tuple[int, dict[str, Any]]] = []
    f = fund if isinstance(fund, dict) else {}
    regime = report.get("regime") if isinstance(report.get("regime"), dict) else {}
    news = report.get("news") if isinstance(report.get("news"), list) else []
    stress = report.get("stress") if isinstance(report.get("stress"), dict) else {}
    corp_guard = report.get("corporate_action_guard") if isinstance(report.get("corporate_action_guard"), dict) else {}

    # Priority 1: Stale/missing data resolution
    if report.get("stale"):
        candidates.append(
            (
                100,
                {
                    "title": "Fresh Verified Quote & Timestamp Check",
                    "direction": "both",
                    "timeframe": "Immediate (before acting)",
                    "plain_why": "Current price data is stale or missing its timestamp. Fresh verified prices can re-set entry risk up or down — not a guaranteed move.",
                    "source_tag": "data_freshness",
                    "guaranteed": False,
                },
            )
        )

    # Priority 2: Corporate-action cliff / verified split/bonus
    if corp_guard.get("suspect_corporate_action"):
        candidates.append(
            (
                95,
                {
                    "title": "Verify Unadjusted Split / Bonus Price Cliff",
                    "direction": "both",
                    "timeframe": "Immediate (before relying on levels)",
                    "plain_why": "A sharp one-day drop flagged a possible unadjusted split or bonus; adjusting prices correctly can move historical support and drawdown reads.",
                    "source_tag": "corporate_action_guard",
                    "guaranteed": False,
                },
            )
        )
    elif corp_actions:
        act = corp_actions[0]
        candidates.append(
            (
                74,
                {
                    "title": f"{act['plain_label']} ({act['ex_date']})",
                    "direction": "both",
                    "timeframe": f"Around {act['ex_date']}",
                    "plain_why": f"{act['plain_label']} changes share count/payout mechanics and liquidity; confirm adjusted EPS and price history (not a guaranteed return).",
                    "source_tag": "corporate_actions",
                    "guaranteed": False,
                },
            )
        )

    # Priority 3: Dilution / Warrants / Debt filings or fundamentals
    dil_hit = next((h for h in filing_hits if h["key"] == "dilution_warrants"), None)
    dil_pct = _pick_pct(f, ("dilution_pct",), ("dilution",))
    if dil_hit or (dil_pct is not None and dil_pct > 0):
        detail = f"extra shares of {_fmt_pct(dil_pct)}" if dil_pct is not None else f"{dil_hit['count']} filing hit(s)"
        candidates.append(
            (
                90,
                {
                    "title": "Extra Shares / Fundraising Dilution Update",
                    "direction": "down",
                    "timeframe": "Next 1–4 quarters",
                    "plain_why": f"Signals show {detail}. If new shares issue faster than profits grow, profit per share shrinks and weighs on price (scenario only, not guaranteed).",
                    "source_tag": "filings:dilution_warrants" if dil_hit else "fundamentals:dilution",
                    "guaranteed": False,
                },
            )
        )

    # Priority 4: Cash flow & earnings results
    ocf = _pick_num(f, ("ocf", "ocf_cr"))
    g_lo = _pick_num(f, ("guided_revenue_low_cr", "fy27_guided_rev_low_cr"))
    g_hi = _pick_num(f, ("guided_revenue_high_cr", "fy27_guided_rev_high_cr"))
    if g_lo is not None or g_hi is not None or ocf is not None:
        parts = []
        if g_lo is not None and g_hi is not None:
            parts.append(f"delivery vs ₹{g_lo:,.1f}–₹{g_hi:,.1f} cr sales goal")
        if ocf is not None:
            parts.append("positive real bank cash (OCF)" if ocf < 0 else "keeping real bank cash (OCF) positive")
        why_body = " and ".join(parts)
        candidates.append(
            (
                86,
                {
                    "title": "Next Quarterly Earnings & Cash Conversion",
                    "direction": "both",
                    "timeframe": "Next quarterly result",
                    "plain_why": f"Investors will watch {why_body}. Beats support higher multiples; misses risk sharp drops — not guaranteed.",
                    "source_tag": "fundamentals:earnings_cash",
                    "guaranteed": False,
                },
            )
        )
    else:
        candidates.append(
            (
                62,
                {
                    "title": "Next Quarterly Earnings & Cash Flow Filing",
                    "direction": "both",
                    "timeframe": "Next quarterly result (approx. 1–90 days)",
                    "plain_why": "Actual sales, operating profit %, and real cash earned (OCF) drive long-term re-rating up or down — outcomes are never guaranteed.",
                    "source_tag": "filings:pending_results",
                    "guaranteed": False,
                },
            )
        )

    # Priority 5: Other high-severity filing red flags (promoter pledge, debt, governance, regulatory)
    for hit in filing_hits:
        if hit["key"] in {"promoter_pledge", "auditor_governance", "debt_covenants", "regulatory_litigation"}:
            candidates.append(
                (
                    84 if hit["severity"] == "high" else 70,
                    {
                        "title": f"{hit['plain_label']} Disclosure Check",
                        "direction": "down",
                        "timeframe": "Next 1–30 days",
                        "plain_why": f"{hit['count']} filing hit(s) on {hit['technical_term']}. Adverse updates can trigger rapid re-pricing; clean resolution eases overhang (not guaranteed).",
                        "source_tag": f"filings:{hit['key']}",
                        "guaranteed": False,
                    },
                )
            )
            break

    # Priority 6: Technical Floor/Ceiling test
    s1 = watch_levels["s1_floor_inr"]
    r1 = watch_levels["r1_ceiling_inr"]
    if s1 is not None and r1 is not None:
        candidates.append(
            (
                78,
                {
                    "title": f"Test of Price Floor {_fmt_inr(s1)} or Ceiling {_fmt_inr(r1)}",
                    "direction": "both",
                    "timeframe": "Next 1–20 trading sessions",
                    "plain_why": f"A close above Ceiling {_fmt_inr(r1)} signals fresh buyer strength; a close below Floor {_fmt_inr(s1)} flags broken support — levels are zones, not guarantees.",
                    "source_tag": "levels:S1_R1",
                    "guaranteed": False,
                },
            )
        )

    # Priority 7: Broad India Market Mood shift
    reg_code = str(regime.get("regime") or "").lower()
    if reg_code:
        reg_dir = "down" if reg_code in {"stress", "risk_off"} else ("up" if reg_code == "risk_on" else "both")
        candidates.append(
            (
                72 if reg_code in {"stress", "risk_off"} else 56,
                {
                    "title": f"Broad Market Mood Shift ({regime.get('plain_label') or reg_code})",
                    "direction": reg_dir,
                    "timeframe": "Next 1–30 days",
                    "plain_why": f"India VIX, Nifty, oil, and rupee swings currently read '{regime.get('plain_label') or reg_code}'. Macro shifts lift or drag most stocks together (not guaranteed).",
                    "source_tag": "regime:macro",
                    "guaranteed": False,
                },
            )
        )

    # Priority 8: Latest news headline (clearly marked untrusted)
    if news and isinstance(news[0], dict) and news[0].get("title"):
        n0 = news[0]
        candidates.append(
            (
                58,
                {
                    "title": f"Follow-Through on Recent Headline ({n0.get('source') or 'news'})",
                    "direction": "both",
                    "timeframe": "Next 1–7 days",
                    "plain_why": f"Unverified public headline: \"{str(n0['title'])[:110]}\". Verify via official NSE/BSE exchange filing before reacting (not guaranteed).",
                    "source_tag": "news:untrusted",
                    "guaranteed": False,
                },
            )
        )

    # Priority 9: Tail-risk liquidity / drawdown check
    if stress.get("worst_case_loss_inr") is not None:
        candidates.append(
            (
                52,
                {
                    "title": "Liquidity & Panic-Selling Stress Test",
                    "direction": "down",
                    "timeframe": "Stress events",
                    "plain_why": f"Worst modeled drop reaches {_fmt_inr(-abs(float(stress['worst_case_loss_inr'])), 0)}; thin trading days can amplify losses — illustrative scenario, not guaranteed.",
                    "source_tag": "stress:tail_risk",
                    "guaranteed": False,
                },
            )
        )

    # Ensure 3-5 concrete, grounded, non-guaranteed triggers even on barebones reports
    fallbacks: list[tuple[int, dict[str, Any]]] = [
        (
            44,
            {
                "title": "Peer Valuation & Sector Comparison",
                "direction": "both",
                "timeframe": "Before moving past WATCHLIST",
                "plain_why": "Comparing direct Indian peers helps show whether the price is cheap or rich relative to rivals — not a guaranteed buy signal.",
                "source_tag": "peers:pending",
                "guaranteed": False,
            },
        ),
        (
            42,
            {
                "title": (
                    f"20-Day Price Floor/Ceiling Formation ({watch_levels['bars_completed']}/21 bars)"
                    if not watch_levels["sufficient_bars"]
                    else "Official Debt, Pledge & Ownership Filing Review"
                ),
                "direction": "both",
                "timeframe": "Next 1–30 trading sessions" if not watch_levels["sufficient_bars"] else "Next quarterly filing",
                "plain_why": (
                    "Once 21 completed daily bars exist, prior 20-bar Floor and Ceiling zones become testable — levels are not guarantees."
                    if not watch_levels["sufficient_bars"]
                    else "Updated promoter pledges, debt levels, or share-count filings can shift risk perception up or down — not guaranteed."
                ),
                "source_tag": "levels:pending_history" if not watch_levels["sufficient_bars"] else "filings:ownership_debt",
                "guaranteed": False,
            },
        ),
        (
            38,
            {
                "title": "Official NSE/BSE Filing & Disclosure Check",
                "direction": "both",
                "timeframe": "Ongoing (next 30 days)",
                "plain_why": "New exchange announcements (contracts, dividends, governance, or litigation) can move prices sharply either way — not guaranteed.",
                "source_tag": "filings:nse_bse_pending",
                "guaranteed": False,
            },
        ),
    ]
    for fb in fallbacks:
        if len(candidates) >= 3:
            break
        candidates.append(fb)

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    seen_titles: set[str] = set()
    ranked: list[dict[str, Any]] = []
    for _, item in candidates:
        t_norm = item["title"].lower()
        if t_norm in seen_titles:
            continue
        seen_titles.add(t_norm)
        ranked.append({"rank": len(ranked) + 1, **item})
        if len(ranked) >= 5:
            break
    return ranked


def build_research_brief(
    report: dict[str, Any],
    *,
    fundamentals: dict[str, Any] | None = None,
    corporate_actions: list[dict[str, Any]] | None = None,
    filing_signals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a plain-language institutional research brief from an `analyze_fast` report."""
    if not isinstance(report, dict):
        raise ValueError("report must be a dict returned by engine.fast_pipeline.analyze_fast")

    sym = str(report.get("symbol") or "UNKNOWN").strip() or "UNKNOWN"
    mode = str(report.get("mode") or "quick").strip().lower()
    backend = str(report.get("backend") or "python").strip().lower()
    levels = report.get("levels") if isinstance(report.get("levels"), dict) else {}
    judge = report.get("judge") if isinstance(report.get("judge"), dict) else {}
    decision = report.get("decision") if isinstance(report.get("decision"), dict) else {}
    oracle = report.get("oracle") if isinstance(report.get("oracle"), dict) else {}
    sentinel = report.get("sentinel") if isinstance(report.get("sentinel"), dict) else {}

    eff_filings = filing_signals if filing_signals is not None else (
        report.get("filings") if isinstance(report.get("filings"), dict) else None
    )
    filing_hits = _matched_filing_entries(eff_filings)
    corp_list = _normalize_corp_actions(corporate_actions)
    fund = fundamentals if isinstance(fundamentals, dict) else None

    # Watch levels (strictly keep None when unavailable — never guess!)
    close = _round_opt(report.get("completed_close"))
    intraday = _round_opt(report.get("intraday_ref"))
    s1 = _round_opt(levels.get("s1") if levels.get("s1") is not None else levels.get("support"))
    r1 = _round_opt(levels.get("r1") if levels.get("r1") is not None else levels.get("resistance"))
    lo52 = _round_opt(levels.get("lo52"))
    hi52 = _round_opt(levels.get("hi52"))
    bars_completed = int(_finite(report.get("bars_completed")) or _finite(levels.get("bars_used")) or 0)
    sufficient_bars = bool(levels.get("sufficient_bars")) if "sufficient_bars" in levels else (
        bars_completed >= 21 and s1 is not None and r1 is not None
    )
    if s1 is None or r1 is None:
        sufficient_bars = False
    pos_code = str(levels.get("position") or ("insufficient_bars" if not sufficient_bars else "inside_range"))
    pos_plain = _POSITION_PLAIN.get(pos_code, pos_code.replace("_", " ").title())
    rr = _round_opt(judge.get("reward_risk"))
    ch_pct = _round_opt(judge.get("channel_pct"), 1)
    if ch_pct is None and close is not None and s1 is not None and r1 is not None and r1 > s1:
        ch_pct = round(max(0.0, min(100.0, ((close - s1) / (r1 - s1)) * 100.0)), 1)

    invalidation_rule = str(decision.get("invalidation") or "").strip()
    if not invalidation_rule:
        invalidation_rule = (
            f"Re-evaluate if completed close drops below Price Floor (S1) {_fmt_inr(s1)}, "
            "new filings flag debt/dilution risk, or quotes stay stale."
            if s1 is not None
            else "Re-evaluate once at least 21 completed daily bars and a verified current quote are available."
        )
    next_review_date = str(decision.get("review_date") or "").strip() or None

    if close is not None and s1 is not None and r1 is not None:
        wl_note = f"Prior 20-bar range (excluding latest bar): Floor {_fmt_inr(s1)} to Ceiling {_fmt_inr(r1)}; close {_fmt_inr(close)}."
    elif close is not None:
        wl_note = f"Only {bars_completed} completed bar(s); Floor/Ceiling withheld until >=21 completed bars exist."
    else:
        wl_note = "No completed daily bars available — Price Floor/Ceiling unavailable."

    watch_levels: dict[str, Any] = {
        "completed_close_inr": close,
        "intraday_ref_inr": intraday,
        "s1_floor_inr": s1,
        "r1_ceiling_inr": r1,
        "low_52w_inr": lo52,
        "high_52w_inr": hi52,
        "reward_risk": rr,
        "channel_pct": ch_pct,
        "position": pos_code,
        "position_plain": pos_plain,
        "bars_completed": bars_completed,
        "sufficient_bars": sufficient_bars,
        "invalidation_rule": invalidation_rule,
        "next_review_date": next_review_date,
        "plain_note": wl_note,
    }

    # Judge summary
    verdict = str(judge.get("verdict") or "UNAVAILABLE").upper()
    j_score_raw = _finite(judge.get("score"))
    j_score = int(round(max(0.0, min(100.0, j_score_raw)))) if j_score_raw is not None else None
    final_action = str(judge.get("final_action") or decision.get("action") or "WAIT FOR DATA").upper()
    adj_conf = _finite(judge.get("adjusted_confidence"))
    adj_conf_pct = int(round(max(0.0, min(100.0, adj_conf * 100.0)))) if adj_conf is not None else None
    blockers = [_friendly_flag(b) for b in (judge.get("blockers") or [])]
    warnings = [_friendly_flag(w) for w in (judge.get("warnings") or [])]
    base_vp = _VERDICT_PLAIN.get(verdict, "Judge verdict unavailable — treat this note as incomplete.")
    score_txt = f" ({j_score}/100)" if j_score is not None else ""
    conf_txt = f" Confidence capped at {adj_conf_pct}%." if adj_conf_pct is not None else ""
    issue_txt = (
        f" {len(blockers)} blocker(s) and {len(warnings)} caution(s)."
        if blockers
        else (f" {len(warnings)} caution(s) flagged." if warnings else "")
    )
    judge_summary: dict[str, Any] = {
        "verdict": verdict,
        "score": j_score,
        "final_action": final_action,
        "adjusted_confidence_pct": adj_conf_pct,
        "plain_verdict": f"{base_vp} Verdict: {verdict}{score_txt} · Action: {final_action}.{conf_txt}{issue_txt}",
        "warnings": warnings,
        "blockers": blockers,
    }

    # Scorecard, Views, Catalysts
    scorecard = _build_scorecard(report, fund, filing_hits)
    investor_view = _build_investor_view(report, fund, filing_hits, watch_levels, judge_summary)
    company_view = _build_company_view(report, fund, corp_list, eff_filings, filing_hits)
    catalysts = _build_catalysts(report, fund, corp_list, filing_hits, watch_levels)

    # Provenance & consolidated gaps
    all_gaps: list[str] = []
    for src in (
        oracle.get("gaps") or [],
        sentinel.get("gaps") or [],
        company_view.get("data_gaps") or [],
        [f"Pipeline warning: {e}" for e in (report.get("errors") or [])],
    ):
        all_gaps.extend(str(g) for g in src if str(g).strip())
    if oracle.get("stale_flags"):
        all_gaps.append("Stale/missing data flags: " + ", ".join(str(x) for x in oracle["stale_flags"]))
    if report.get("delayed", True) or not report.get("verified", False):
        all_gaps.append("Quote is delayed or unverified public data — confirm on broker/NSE before acting.")
    gaps_clean = _dedupe(all_gaps)

    # Concise one-line headline: decision + single decisive metric + top uncertainty
    if close is not None and s1 is not None and r1 is not None:
        metric_txt = f"Close {_fmt_inr(close)} (Floor {_fmt_inr(s1)} · Ceiling {_fmt_inr(r1)})"
    elif close is not None:
        metric_txt = f"Close {_fmt_inr(close)} ({bars_completed} bar(s); <21 for Floor/Ceiling)"
    else:
        metric_txt = "No completed daily close available"

    if blockers:
        top_unc = blockers[0]
    elif report.get("stale"):
        top_unc = "Stale or missing price timestamp — wait for fresh data"
    elif not sufficient_bars:
        top_unc = f"Insufficient daily history ({bars_completed}/21 bars)"
    elif bool((report.get("corporate_action_guard") or {}).get("suspect_corporate_action")):
        top_unc = "Possible unadjusted split/bonus cliff in price history"
    elif not fund:
        top_unc = "Fundamentals missing — verify earnings, cash flow, debt & peers"
    elif report.get("delayed", True):
        top_unc = "Delayed public quote — verify official NSE/BSE disclosures"
    elif warnings:
        top_unc = warnings[0]
    else:
        top_unc = "Research only — confirm broker-verified quote before acting"

    verdict_badge = f"{verdict} {j_score}/100" if j_score is not None else verdict
    headline = f"{sym} — {final_action} (Judge: {verdict_badge}) · {metric_txt} · Top uncertainty: {top_unc}."

    provenance: dict[str, Any] = {
        "symbol": sym,
        "mode": mode,
        "backend": backend,
        "observed_at": str(report.get("observed_at")).strip() if report.get("observed_at") else None,
        "completed_date": str(report.get("completed_date")).strip() if report.get("completed_date") else None,
        "provider": str(report.get("provider") or "none").strip(),
        "delayed": bool(report.get("delayed", True)),
        "verified": bool(report.get("verified", False)),
        "stale": bool(report.get("stale", False)),
        "quote_age_hours": _round_opt(report.get("quote_age_hours"), 1),
        "gaps": gaps_clean,
        "disclaimer": RESEARCH_DISCLAIMER,
    }

    brief: dict[str, Any] = {
        "headline": headline,
        "reader": stock_summary(report, fund),
        "investor_view": investor_view,
        "company_view": company_view,
        "scorecard": scorecard,
        "catalysts": catalysts,
        "watch_levels": watch_levels,
        "judge_summary": judge_summary,
        "provenance": provenance,
        "research_only": True,
    }
    clean = _sanitize_json(brief)
    json.dumps(clean, allow_nan=False)
    return clean


def render_research_markdown(brief: dict[str, Any]) -> str:
    """Render a full-depth, beginner-learnable Markdown research memo."""
    if not isinstance(brief, dict):
        raise ValueError("brief must be a dict returned by build_research_brief")

    prov = brief.get("provenance") if isinstance(brief.get("provenance"), dict) else {}
    inv = brief.get("investor_view") if isinstance(brief.get("investor_view"), dict) else {}
    comp = brief.get("company_view") if isinstance(brief.get("company_view"), dict) else {}
    sc = brief.get("scorecard") if isinstance(brief.get("scorecard"), dict) else {}
    wl = brief.get("watch_levels") if isinstance(brief.get("watch_levels"), dict) else {}
    js = brief.get("judge_summary") if isinstance(brief.get("judge_summary"), dict) else {}
    cats = brief.get("catalysts") if isinstance(brief.get("catalysts"), list) else []

    sym = str(prov.get("symbol") or "UNKNOWN")
    rr_txt = f"{wl['reward_risk']:.2f}×" if _finite(wl.get("reward_risk")) is not None else "n/a"
    reader = brief.get("reader") or {}
    intro = []
    if reader:
        intro = [
            f'## {reader["headline"]}',
            reader["price"],
            (f'**{reader["period"]}** · ' if reader["period"] else "") + reader["business"],
            reader["risk"],
            "",
            "**What to check next**",
            *[f"- {point}" for point in reader["checks"]],
            "",
        ]
    lines: list[str] = [
        f"# ATLAS-AI Research Brief — {sym}",
        "",
        *intro,
        f"> **{brief.get('headline') or sym}**",
        "",
        "## At a Glance (Exact Price Levels & Guardrails)",
        "",
        "| Plain Label | Finance Term | Value |",
        "| :--- | :--- | :--- |",
        f"| Last Completed Close | Daily Close ({prov.get('completed_date') or 'n/a'}) | {_fmt_inr(wl.get('completed_close_inr'))} |",
        f"| Live / Intraday Reference | Delayed Quote Ref | {_fmt_inr(wl.get('intraday_ref_inr'))} |",
        f"| Price Floor | Support (`S1`, prior 20 bars) | {_fmt_inr(wl.get('s1_floor_inr'))} |",
        f"| Price Ceiling | Resistance (`R1`, prior 20 bars) | {_fmt_inr(wl.get('r1_ceiling_inr'))} |",
        f"| 52-Week Low / High | 1Y Range | {_fmt_inr(wl.get('low_52w_inr'))} / {_fmt_inr(wl.get('high_52w_inr'))} |",
        f"| Potential Gain vs Drop | Reward/Risk (`R:R`) | {rr_txt} |",
        f"| Position in Zone | 20D Channel | {wl.get('position_plain') or 'n/a'} |",
        f"| Next Review Date | Maturity Date | {wl.get('next_review_date') or 'not set'} |",
        "",
        f"*{wl.get('plain_note') or ''}*",
        "",
        f"## {inv.get('plain_title') or 'What Matters Most to You (Investor View)'}",
        "",
        f"**Price vs Zone:** {inv.get('price_vs_zone') or 'n/a'}",
        "",
        "**Main Upside Drivers:**",
    ]
    for item in inv.get("upside_drivers") or ["None supplied."]:
        lines.append(f"- {item}")
    lines.extend(["", "**Biggest Ways You Could Lose Money:**"])
    for item in inv.get("main_risks") or ["None supplied."]:
        lines.append(f"- {item}")
    lines.extend(["", "**Conditions to Wait or Act:**"])
    for item in inv.get("wait_or_act_conditions") or ["Wait for complete, verified data."]:
        lines.append(f"- {item}")

    lines.extend(
        [
            "",
            f"## {comp.get('plain_title') or 'What the Company Is Trying to Do (Business View)'}",
            "",
            f"**Business Goal / Scale:** {comp.get('business_goal') or 'Not supplied.'}",
            "",
            "**Expansion, Fundraising & Corporate Actions:**",
        ]
    )
    for item in comp.get("expansion_or_funding") or ["Not supplied."]:
        lines.append(f"- {item}")
    lines.extend(
        [
            "",
            f"**Key Execution Risk:** {comp.get('key_execution_risk') or 'Unverified.'}",
            "",
            "## 5-Factor Institutional Scorecard",
            "",
            "| Plain Factor | Finance Term | Score | Status | Why | Key Evidence |",
            "| :--- | :--- | :---: | :---: | :--- | :--- |",
        ]
    )
    factor_order = ("growth_sales", "cash_safety", "fair_price", "price_trend", "risk_stability")
    for key in factor_order:
        card = sc.get(key) if isinstance(sc.get(key), dict) else {}
        sc_val = card.get("score")
        sc_txt = f"{int(sc_val)}/100" if _finite(sc_val) is not None else "n/a (missing)"
        ev_list = card.get("evidence") or []
        ev_txt = "; ".join(str(x) for x in ev_list) if ev_list else "—"
        lines.append(
            f"| {card.get('label') or key} | {card.get('tech_term') or ''} | "
            f"{sc_txt} | `{card.get('status') or 'missing'}` | "
            f"{card.get('plain_reason') or ''} | {ev_txt} |"
        )

    lines.extend(
        [
            "",
            "## Key Price-Moving Triggers (Non-Guaranteed Scenarios)",
            "",
            "| # | Trigger | Direction | Timeframe | Why It Moves the Stock | Source |",
            "| :-: | :--- | :---: | :--- | :--- | :--- |",
        ]
    )
    for cat in cats:
        if not isinstance(cat, dict):
            continue
        dir_lbl = _DIRECTION_PLAIN.get(str(cat.get("direction") or "both"), "Up or Down (↕)")
        lines.append(
            f"| {cat.get('rank') or ''} | {cat.get('title') or ''} | {dir_lbl} | "
            f"{cat.get('timeframe') or ''} | {cat.get('plain_why') or ''} | `{cat.get('source_tag') or ''}` |"
        )

    lines.extend(
        [
            "",
            "## Watch Triggers & Invalidation Rule",
            "",
            f"- **Invalidation / Re-Check Rule:** {wl.get('invalidation_rule') or 'n/a'}",
            f"- **Next Review Date:** {wl.get('next_review_date') or 'not set'}",
            f"- **Bars Used:** {wl.get('bars_completed', 0)} completed daily bar(s)",
            "",
            "## Independent Safety Check (Judge Summary)",
            "",
            f"**{js.get('plain_verdict') or 'Judge summary unavailable.'}**",
        ]
    )
    blockers = js.get("blockers") or []
    if blockers:
        lines.extend(["", "**Blockers (Resolve Before Acting):**"])
        for blk in blockers:
            lines.append(f"- {blk}")
    warnings = js.get("warnings") or []
    if warnings:
        lines.extend(["", "**Cautions & Warnings:**"])
        for warn in warnings:
            lines.append(f"- {warn}")

    delayed_label = "YES — delayed / unverified" if prov.get("delayed", True) else "No (broker-verified)"
    stale_label = "YES — STALE" if prov.get("stale") else "No"
    age_txt = f"{prov['quote_age_hours']:.1f}h" if _finite(prov.get("quote_age_hours")) is not None else "unknown"
    lines.extend(
        [
            "",
            "## Data Freshness, Gaps & Disclaimer",
            "",
            f"- **Symbol / Mode / Backend:** `{sym}` · `{prov.get('mode') or 'quick'}` · `{prov.get('backend') or 'python'}`",
            f"- **Provider:** `{prov.get('provider') or 'none'}` · **Delayed:** {delayed_label} · **Stale:** {stale_label}",
            f"- **Observed At:** `{prov.get('observed_at') or 'unknown'}` (age: {age_txt}) · **Completed Bar:** `{prov.get('completed_date') or 'none'}`",
            "",
            "**Open Data Gaps:**",
        ]
    )
    for gap in prov.get("gaps") or ["None reported."]:
        lines.append(f"- {gap}")
    lines.extend(["", f"*{prov.get('disclaimer') or RESEARCH_DISCLAIMER}*", ""])
    return "\n".join(lines)
