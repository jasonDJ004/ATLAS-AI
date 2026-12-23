"""Self-contained live 2D HTML dashboard for `engine.fast_pipeline` reports.

Pure Python standard library (zero new pip dependencies, zero external CDN URLs,
zero ``<svg>``, zero PNG/JPG/JPEG/PDF/3D exports). Follows plain-language-first
UI rules: everyday labels first with muted technical terms and hover tooltips,
dark/light toggle, responsive HTML5 Canvas 2D charts, and strict XSS escaping.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import html
import json
import math
from pathlib import Path
import re
from typing import Any

from .reader import stock_summary, warning_text
import urllib.parse

BLOCKED_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".svg", ".pdf"})
DISABLED_EXPORT_MSG = (
    "Static image and PDF generation is disabled; write a live interactive 2D HTML (.html) file."
)
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")

_GLOSSARY_ROWS: tuple[tuple[str, str, str], ...] = (
    ("Price Floor / Price Ceiling", "Support / Resistance (S1 / R1)", "Recent 20-day price zones where buyers stepped in or sellers took profit (excludes today's bar)."),
    ("Potential Gain vs Drop", "Reward / Risk (R:R)", "Rupees of upside to the ceiling for every ₹1 risked down to the floor."),
    ("Yearly Price Swing", "Annualized Volatility", "Typical percentage up-or-down range over a full trading year."),
    ("Biggest Past Drop", "Max Drawdown (MaxDD)", "Worst peak-to-bottom fall observed in the historical window."),
    ("Speed / Stretch Meter", "RSI (14-day)", "Above 70 means the move looks stretched high; below 30 means stretched low."),
    ("Normal-Market Model", "Gaussian GBM", "Standard bell-curve simulation; often understates sudden crashes and gap-downs."),
    ("Crash-Aware Model", "Student-t + Jump-Diffusion", "Adds heavy tails and sudden bad-news gap drops for a safer stress check."),
    ("Bad-Year Loss (1 in 20)", "VaR 95%", "Loss threshold exceeded in the worst 5% of simulated 1-year outcomes."),
    ("Worst-Case Avg Loss", "ES 95% / ES 99%", "Average loss *inside* the worst 5% or worst 1% of simulated years."),
    ("Days to Sell Safely", "ADV / Exit Days", "Estimated trading sessions needed to sell at 10% of typical daily turnover."),
    ("Market Mood", "Macro Regime", "India macro backdrop from VIX, trend, currency, oil, yields, and institutional flows."),
    ("Past Strategy Test / Return per Risk", "PIT Backtest / Sharpe", "Historical rule test with trading fees and zero peeking into future bars."),
)


def _clean_text(value: Any, max_len: int = 500) -> str:
    text = _CTRL_RE.sub(" ", str(value if value is not None else ""))
    return " ".join(text.split())[:max_len]


def _safe_href(url: Any) -> str:
    raw = _clean_text(url, max_len=1000)
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return raw


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _sanitize_json(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, str):
        return obj
    if isinstance(obj, Mapping):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, Sequence):
        return [_sanitize_json(v) for v in obj]
    return str(obj)


def _safe_json(obj: Any) -> str:
    raw = json.dumps(_sanitize_json(obj), allow_nan=False, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _fmt_inr(value: Any, decimals: int = 2) -> str:
    num = _finite_float(value)
    if num is None:
        return "—"
    sign = "-" if num < 0 else ""
    abs_n = abs(num)
    if decimals == 0 or abs_n >= 10_000:
        whole = f"{round(abs_n):,d}"
        # Indian grouping for compact readability
        if len(whole.replace(",", "")) > 3:
            digits = whole.replace(",", "")
            last3 = digits[-3:]
            rest = digits[:-3]
            groups = []
            while len(rest) > 2:
                groups.insert(0, rest[-2:])
                rest = rest[:-2]
            if rest:
                groups.insert(0, rest)
            return f"{sign}₹{','.join(groups)},{last3}"
        return f"{sign}₹{whole}"
    return f"{sign}₹{abs_n:,.{decimals}f}"


def _fmt_pct(value: Any, decimals: int = 1, signed: bool = False) -> str:
    num = _finite_float(value)
    if num is None:
        return "—"
    if signed:
        return f"{num:+.{decimals}f}%"
    return f"{num:.{decimals}f}%"


def _fmt_ms(value: Any) -> str:
    num = _finite_float(value)
    if num is None:
        return "—"
    if num < 10:
        return f"{num:.1f} ms"
    return f"{num:,.0f} ms"


def _extract_list(container: Any, fallback_key: str) -> list[dict[str, Any]]:
    if isinstance(container, list):
        return [x for x in container if isinstance(x, dict)]
    if isinstance(container, dict):
        items = container.get(fallback_key)
        if isinstance(items, list):
            return [x for x in items if isinstance(x, dict)]
    return []


def _extract_stress(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    scenarios = _extract_list(raw.get("scenarios"), "scenarios")
    if not scenarios:
        return None
    clean_rows = []
    for row in scenarios:
        shock_pct = _finite_float(row.get("shock_pct"))
        if shock_pct is None:
            raw_shock = _finite_float(row.get("shock"))
            if raw_shock is not None:
                shock_pct = raw_shock * 100.0
        if shock_pct is None:
            continue
        clean_rows.append(
            {
                "id": _clean_text(row.get("id") or row.get("label") or "scenario", 64),
                "label": _clean_text(row.get("label") or row.get("id") or "Scenario", 120),
                "category": _clean_text(row.get("category") or ("upside" if shock_pct > 0 else "stress"), 32).lower(),
                "shock_pct": round(shock_pct, 2),
                "pnl_inr": _finite_float(row.get("pnl_inr")),
                "loss_inr": _finite_float(row.get("loss_inr")),
                "portfolio_after_inr": _finite_float(row.get("portfolio_after_inr")),
                "portfolio_impact_pct": _finite_float(row.get("portfolio_impact_pct")),
            }
        )
    if not clean_rows:
        return None
    pos = _finite_float(raw.get("position_value_inr"))
    if pos is None or pos <= 0:
        pos = 100_000.0
    cash = _finite_float(raw.get("cash_inr"))
    if cash is None or cash < 0:
        cash = 0.0
    return {
        "position_value_inr": pos,
        "cash_inr": cash,
        "exit_days_median": _finite_float(raw.get("exit_days_median")),
        "exit_days_worst_turnover": _finite_float(raw.get("exit_days_worst_turnover")),
        "participation_rate": _finite_float(raw.get("participation_rate")) or 0.10,
        "backend": _clean_text(raw.get("backend") or "python", 24),
        "scenarios": clean_rows,
    }


def _extract_mc(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    hist = raw.get("histogram")
    if not isinstance(hist, dict):
        return None
    edges = [_finite_float(x) for x in (hist.get("bin_edges_ratio") or [])]
    g_cnt = [_finite_float(x) for x in (hist.get("gaussian_counts") or [])]
    f_cnt = [_finite_float(x) for x in (hist.get("fat_tail_counts") or [])]
    if (
        len(edges) < 3
        or any(x is None for x in edges)
        or len(g_cnt) != len(edges) - 1
        or len(f_cnt) != len(edges) - 1
    ):
        return None
    pos = _finite_float(raw.get("position_value_inr"))
    if pos is None or pos <= 0:
        pos = 100_000.0
    return {
        "paths": int(_finite_float(raw.get("paths")) or 0),
        "months": int(_finite_float(raw.get("months")) or 12),
        "price_inr": _finite_float(raw.get("price_inr")),
        "position_value_inr": pos,
        "es99_tail_uplift_inr": _finite_float(raw.get("es99_tail_uplift_inr")),
        "backend": _clean_text(raw.get("backend") or "python", 24),
        "limitations": _clean_text(raw.get("limitations") or "Simulated range only — not a guarantee of future returns.", 320),
        "gaussian": raw.get("gaussian") if isinstance(raw.get("gaussian"), dict) else {},
        "fat_tail_jump": raw.get("fat_tail_jump") if isinstance(raw.get("fat_tail_jump"), dict) else {},
        "histogram": {
            "bin_edges_ratio": [float(x) for x in edges if x is not None],
            "gaussian_counts": [int(x or 0) for x in g_cnt],
            "fat_tail_counts": [int(x or 0) for x in f_cnt],
        },
    }


def _extract_spark(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw[-120:]:
        if not isinstance(item, dict):
            continue
        close = _finite_float(item.get("close"))
        if close is None:
            continue
        out.append(
            {
                "date": _clean_text(item.get("date") or item.get("time") or "", 32),
                "close": close,
            }
        )
    return out


def _normalize_report(report: Mapping[str, Any]) -> dict[str, Any]:
    levels = report.get("levels") if isinstance(report.get("levels"), dict) else {}
    regime = report.get("regime") if isinstance(report.get("regime"), dict) else {}
    judge = report.get("judge") if isinstance(report.get("judge"), dict) else {}
    plain = report.get("plain_summary") if isinstance(report.get("plain_summary"), dict) else {}
    timings = report.get("timings_ms") if isinstance(report.get("timings_ms"), dict) else {}
    backtest = report.get("backtest") if isinstance(report.get("backtest"), dict) else None

    clean_timings: dict[str, float] = {}
    for k, v in timings.items():
        fv = _finite_float(v)
        if fv is not None and fv >= 0:
            clean_timings[_clean_text(k, 40)] = round(fv, 2)

    raw_news = report.get("news")
    news_provided = raw_news is not None
    news_items = []
    for item in _extract_list(raw_news, "articles"):
        news_items.append(
            {
                "title": _clean_text(item.get("title") or item.get("headline") or "", 300),
                "source": _clean_text(item.get("source") or "External feed", 80),
                "published_at": _clean_text(item.get("published_at") or "", 64),
                "url": _safe_href(item.get("url")),
                "untrusted_data": bool(item.get("untrusted_data", True)),
            }
        )
    news_items = [n for n in news_items if n["title"]]

    alerts = []
    for item in _extract_list(report.get("alerts"), "alerts"):
        msg = _clean_text(item.get("message") or "", 260)
        if msg:
            alerts.append(
                {
                    "rule": _clean_text(item.get("rule") or "alert", 48),
                    "severity": _clean_text(item.get("severity") or "info", 24).lower(),
                    "message": msg,
                }
            )

    errors = [_clean_text(e, 260) for e in (report.get("errors") or []) if _clean_text(e, 260)]
    top_risks = [_clean_text(r, 200) for r in (plain.get("top_risks") or []) if _clean_text(r, 200)]

    return {
        "symbol": _clean_text(report.get("symbol") or "UNKNOWN", 40),
        "mode": _clean_text(report.get("mode") or "quick", 24).lower(),
        "observed_at": _clean_text(report.get("observed_at") or "", 64),
        "completed_date": _clean_text(report.get("completed_date") or "", 32),
        "completed_close": _finite_float(report.get("completed_close")),
        "intraday_ref": _finite_float(report.get("intraday_ref")),
        "provider": _clean_text(report.get("provider") or "unknown", 64),
        "delayed": bool(report.get("delayed", True)),
        "stale": bool(report.get("stale")),
        "bars_completed": int(_finite_float(report.get("bars_completed")) or 0),
        "spark": _extract_spark(report.get("spark")),
        "levels": {
            "s1": _finite_float(levels.get("s1")),
            "r1": _finite_float(levels.get("r1")),
            "lo52": _finite_float(levels.get("lo52")),
            "hi52": _finite_float(levels.get("hi52")),
            "sma20": _finite_float(levels.get("sma20")),
            "sma50": _finite_float(levels.get("sma50")),
            "rsi14": _finite_float(levels.get("rsi14")),
            "ann_vol_pct": _finite_float(levels.get("ann_vol_pct")),
        },
        "regime": {
            "plain_label": _clean_text(regime.get("plain_label") or "", 80),
            "regime": _clean_text(regime.get("regime") or "", 32),
            "score": _finite_float(regime.get("score")),
            "confidence": _finite_float(regime.get("confidence")),
            "signals": _extract_list(regime.get("signals"), "signals"),
        },
        "stress": _extract_stress(report.get("stress")),
        "mc": _extract_mc(report.get("mc")),
        "backtest": backtest,
        "news_provided": news_provided,
        "news": news_items,
        "alerts": alerts,
        "judge": {
            "verdict": _clean_text(judge.get("verdict") or "WAIT FOR DATA", 40),
            "score": _finite_float(judge.get("score")),
            "final_action": _clean_text(judge.get("final_action") or "WAIT FOR DATA", 40),
            "adjusted_confidence": _finite_float(judge.get("adjusted_confidence")),
            "reward_risk": _finite_float(judge.get("reward_risk")),
            "channel_pct": _finite_float(judge.get("channel_pct")),
            "warnings": [_clean_text(w, 220) for w in (judge.get("warnings") or []) if _clean_text(w, 220)],
            "blockers": [_clean_text(b, 220) for b in (judge.get("blockers") or []) if _clean_text(b, 220)],
            "passed_checks": [_clean_text(p, 160) for p in (judge.get("passed_checks") or []) if _clean_text(p, 160)],
        },
        "plain_summary": {
            "headline": _clean_text(plain.get("headline") or "", 240),
            "investor_view": _clean_text(plain.get("investor_view") or "", 500),
            "company_note": _clean_text(plain.get("company_note") or "", 500),
            "judge_line": _clean_text(plain.get("judge_line") or "", 320),
            "delay_note": _clean_text(plain.get("delay_note") or "", 320),
            "top_risks": top_risks,
        },
        "timings_ms": clean_timings,
        "errors": errors,
    }


def _verdict_tone(verdict: str) -> str:
    up = verdict.upper()
    if up == "BLOCK":
        return "danger"
    if up in ("REVISE", "APPROVE_WITH_WARNINGS"):
        return "warn"
    if up == "APPROVE":
        return "good"
    return "neutral"


def _regime_tone(regime_key: str) -> str:
    low = regime_key.lower()
    if low == "risk_on":
        return "good"
    if low in ("stress", "risk_off"):
        return "danger" if low == "stress" else "warn"
    return "neutral"


_JUDGE_PLAIN_LABELS: dict[str, str] = {
    "hard_safety_gates_clear": "Safety gates clear",
    "data_freshness_verified": "Fresh verified data",
    "rationale_present": "Evidence note present",
    "invalidation_defined": "Exit rule defined",
    "two_sided_thesis_present": "Both sides checked",
    "thesis_documented": "Thesis recorded",
    "levels_20_present": "20-day floor/ceiling set",
    "confidence_calibrated": "Confidence calibrated",
    "delayed_public_data": "Delayed public quote",
    "stale_data": "Stale price data",
    "gate_override": "Safety gate override",
    "weak_rationale": "Thin rationale",
    "missing_invalidation": "Missing exit rule",
    "missing_counter_case": "Missing downside case",
    "missing_levels_20": "Missing 20-day range",
    "thin_peer_set": "Few direct peers",
    "overconfident_with_gaps": "Confidence capped",
    "weak_reward_risk": "Low gain vs drop",
    "near_resistance": "Close to ceiling",
    "missing_review_date": "No review date",
}


def _plain_judge_label(item: str) -> str:
    head = item.split(":", 1)[0].strip().lower()
    tail = item.split(":", 1)[1].strip() if ":" in item else ""
    if head == "direct_peers_ok" and tail:
        return f"Peers ok ({tail})"
    if head == "reward_risk_ok" and tail:
        return f"Gain/drop ok ({tail})"
    if head in _JUDGE_PLAIN_LABELS:
        return _JUDGE_PLAIN_LABELS[head]
    cleaned = head.replace("_", " ").strip()
    if not cleaned:
        return item[:40]
    return cleaned[:1].upper() + cleaned[1:40]


def _render_judge_scorecard_html(jg: dict[str, Any]) -> str:
    score = _finite_float(jg.get("score"))
    score_clamped = max(0.0, min(100.0, score)) if score is not None else 0.0
    score_attr = f"{score_clamped:.0f}" if score is not None else "0"
    if score is None:
        meter_tone = "neutral"
    elif score >= 75 and not jg["blockers"]:
        meter_tone = "good"
    elif score >= 50 and not jg["blockers"]:
        meter_tone = "warn"
    else:
        meter_tone = "danger"

    passed = jg.get("passed_checks") or []
    warns = jg.get("warnings") or []
    blocks = jg.get("blockers") or []

    check_pills: list[str] = []
    for b in blocks:
        check_pills.append(
            f'<span class="pill danger mini" title="Blocker: {_esc(b)}">× {_esc(_plain_judge_label(b))}</span>'
        )
    for w in warns:
        check_pills.append(
            f'<span class="pill warn mini" title="Warning: {_esc(w)}">! {_esc(_plain_judge_label(w))}</span>'
        )
    for p in passed:
        check_pills.append(
            f'<span class="pill good mini" title="Passed: {_esc(p)}">✓ {_esc(_plain_judge_label(p))}</span>'
        )
    overflow = len(check_pills) - 8
    pills_markup = "".join(check_pills[:8])
    if overflow > 0:
        pills_markup += f'<span class="pill neutral mini">+{overflow} more</span>'
    if not pills_markup:
        pills_markup = '<span class="pill neutral mini">No detailed check items attached</span>'

    score_label = f"{score_clamped:.0f} out of 100" if score is not None else "Score unavailable"
    return (
        '<div class="score-meter-wrap" id="judge-scorecard">'
        f'<div class="score-meter-track" role="progressbar" aria-label="Judge readiness score" '
        f'aria-valuemin="0" aria-valuemax="100" aria-valuenow="{score_attr}" title="Readiness score: {_esc(score_label)}">'
        f'<div class="score-meter-fill {meter_tone}" style="width:{score_clamped:.0f}%"></div>'
        "</div>"
        '<div class="score-meter-scale">'
        "<span>0 · Blocked</span><span>50 · Revise</span><span>75 · Caution</span><span>100 · Ready</span>"
        "</div>"
        '<div class="judge-check-summary">'
        f'<span class="pill good mini" title="Checks passed by the Judge">✓ {len(passed)} Passed</span>'
        f'<span class="pill warn mini" title="Quality or data-delay warnings">! {len(warns)} Warnings</span>'
        f'<span class="pill danger mini" title="Hard safety blockers">× {len(blocks)} Blockers</span>'
        "</div>"
        f'<div class="judge-check-pills">{pills_markup}</div>'
        "</div>"
    )


def _calc_defaults(data: dict[str, Any]) -> dict[str, Any]:
    close = data["completed_close"]
    intra = data["intraday_ref"]
    has_price = False
    if close is not None and close > 0:
        entry = round(close, 2)
        entry_note = f"Default: Completed close ({_fmt_inr(entry)})"
        has_price = True
    elif intra is not None and intra > 0:
        entry = round(intra, 2)
        entry_note = f"Default: Delayed intraday ref ({_fmt_inr(entry)})"
        has_price = True
    else:
        entry = 100.0
        entry_note = "Sample ₹100 price — no verified close available"

    lv = data["levels"]
    s1 = lv["s1"]
    r1 = lv["r1"]
    if s1 is not None and 0 < s1 < entry:
        floor = round(s1, 2)
        floor_note = f"Default: 20-day Floor S1 ({_fmt_inr(s1)})"
    else:
        floor = round(entry * 0.92, 2)
        if s1 is not None and s1 >= entry:
            floor_note = "S1 at/above close — using -8% stop"
        else:
            floor_note = "Default: -8% safety stop"

    if r1 is not None and r1 > entry:
        target = round(r1, 2)
        target_note = f"Default: 20-day Ceiling R1 ({_fmt_inr(r1)})"
    else:
        target = round(entry * 1.15, 2)
        if r1 is not None and r1 <= entry:
            target_note = "R1 at/below close — using +15% target"
        else:
            target_note = "Default: +15% target"

    stress = data.get("stress")
    if isinstance(stress, dict) and (stress.get("position_value_inr") or 0) >= 5_000:
        budget = int(round(min(1_000_000.0, float(stress["position_value_inr"])) / 1_000.0) * 1_000)
    else:
        budget = 100_000
    slider_max = max(500_000, int(math.ceil((max(budget, 100_000) * 3.0) / 50_000.0) * 50_000))
    return {
        "budget": budget,
        "budget_max": slider_max,
        "entry": entry,
        "floor": floor,
        "target": target,
        "entry_note": entry_note,
        "floor_note": floor_note,
        "target_note": target_note,
        "has_price": has_price,
        "s1": s1,
        "r1": r1,
    }


def _render_trade_calculator_html(data: dict[str, Any], cfg: dict[str, Any]) -> str:
    sample_notice = (
        '<div class="notice">No verified close was available for this symbol, so the calculator starts at an illustrative ₹100 price. Enter your own price before planning.</div>'
        if not cfg["has_price"]
        else ""
    )
    presets = "".join(
        f'<button type="button" class="btn small-btn calc-preset" data-budget="{amt}">{lbl}</button>'
        for amt, lbl in (
            (25_000, "₹25k"),
            (50_000, "₹50k"),
            (100_000, "₹1L"),
            (250_000, "₹2.5L"),
            (500_000, "₹5L"),
        )
    )
    return (
        '<section class="card" id="sec-calculator">'
        '<div class="sec-head">'
        "<div>"
        '<h2>Plan Before You Buy <span class="muted h2-sub">(Trade-Plan &amp; What-If Calculator)</span></h2>'
        '<p class="sub">Check whole shares, real Indian buy+sell fees, and gain vs drop before placing any order with your broker.</p>'
        "</div>"
        '<button type="button" class="btn small-btn" id="calc-reset" title="Restore defaults from latest completed close and Floor/Ceiling">Reset Defaults</button>'
        "</div>"
        f"{sample_notice}"
        '<div class="calc-grid">'
        '<div class="calc-inputs">'
        '<div class="calc-field">'
        '<label for="calc-budget">Amount to Invest (₹) <span class="muted small">(Budget)</span></label>'
        '<div class="calc-input-row">'
        f'<input id="calc-budget" type="number" min="1000" step="500" value="{cfg["budget"]}" />'
        f'<input id="calc-budget-slider" type="range" min="1000" max="{cfg["budget_max"]}" step="1000" value="{cfg["budget"]}" aria-label="Amount to invest slider" />'
        "</div>"
        f'<div class="btn-group calc-presets" role="group" aria-label="Quick investment amounts">{presets}</div>'
        "</div>"
        '<div class="calc-row-3">'
        '<div class="calc-field">'
        '<label for="calc-entry">Entry Price (₹) <span class="muted small">(Buy)</span></label>'
        f'<input id="calc-entry" type="number" min="0.05" step="0.05" value="{cfg["entry"]:.2f}" />'
        f'<span class="calc-hint">{_esc(cfg["entry_note"])}</span>'
        "</div>"
        '<div class="calc-field">'
        '<label for="calc-floor" title="Price where you would exit to limit losses">Safety Stop (₹) <span class="muted small">(Exit Floor)</span></label>'
        f'<input id="calc-floor" type="number" min="0.05" step="0.05" value="{cfg["floor"]:.2f}" />'
        f'<span class="calc-hint" id="calc-floor-pct">{_esc(cfg["floor_note"])}</span>'
        "</div>"
        '<div class="calc-field">'
        '<label for="calc-target" title="Price where you would consider taking profit">Target Price (₹) <span class="muted small">(Ceiling)</span></label>'
        f'<input id="calc-target" type="number" min="0.05" step="0.05" value="{cfg["target"]:.2f}" />'
        f'<span class="calc-hint" id="calc-target-pct">{_esc(cfg["target_note"])}</span>'
        "</div>"
        "</div>"
        "</div>"
        '<div class="calc-outputs">'
        '<div id="calc-warning" class="pill neutral calc-badge" role="status" aria-live="polite">Checking setup…</div>'
        '<div class="rr-visual" title="Compares potential net profit at Target against net loss at Safety Stop">'
        '<div class="rr-labels"><span id="calc-rr-loss-lbl" class="down">Risk at Floor</span><span id="calc-rr-gain-lbl" class="up">Gain at Ceiling</span></div>'
        '<div class="rr-track">'
        '<div id="calc-rr-bar-loss" class="rr-seg loss" style="width:50%"></div>'
        '<div id="calc-rr-bar-gain" class="rr-seg gain" style="width:50%"></div>'
        "</div>"
        "</div>"
        '<div class="calc-kpi-grid">'
        '<div class="kpi" title="Maximum whole shares affordable after buy-side fees">'
        '<div class="kpi-label">Whole Shares <span class="muted">(Qty)</span></div>'
        '<div class="kpi-val" id="calc-shares">—</div>'
        '<div class="kpi-sub" id="calc-shares-sub">Includes buy fees in budget</div>'
        "</div>"
        '<div class="kpi" title="Cash spent on shares before fees">'
        '<div class="kpi-label">Actual Cost <span class="muted">(₹)</span></div>'
        '<div class="kpi-val" id="calc-cost">—</div>'
        '<div class="kpi-sub" id="calc-cash-left">Leftover cash: —</div>'
        "</div>"
        '<div class="kpi" title="Indian equity delivery estimate: ₹0 brokerage, STT 0.1% each way, Stamp 0.015% buy, Exch 0.003% + SEBI 0.0001%, 18% GST, ₹15.93 DP on sell">'
        '<div class="kpi-label">Est. Indian Buy+Sell Fees <span class="muted">(incl. ₹15.93 DP)</span></div>'
        '<div class="kpi-val" id="calc-fees">—</div>'
        '<div class="kpi-sub" id="calc-fees-breakdown">STT + stamp + exch/SEBI/GST + DP</div>'
        "</div>"
        '<div class="kpi" title="Estimated net loss if exited at Safety Stop after buy and sell fees">'
        '<div class="kpi-label">Max Loss at Floor <span class="muted">(Net ₹ &amp; %)</span></div>'
        '<div class="kpi-val down" id="calc-loss">—</div>'
        '<div class="kpi-sub" id="calc-loss-sub">Includes exit fees</div>'
        "</div>"
        '<div class="kpi" title="Estimated net profit if exited at Target Price after buy and sell fees">'
        '<div class="kpi-label">Target Profit at Ceiling <span class="muted">(Net ₹ &amp; %)</span></div>'
        '<div class="kpi-val up" id="calc-gain">—</div>'
        '<div class="kpi-sub" id="calc-gain-sub">Includes exit fees</div>'
        "</div>"
        '<div class="kpi" title="Rupees gained at Target for every ₹1 risked to Safety Stop (after est. fees)">'
        '<div class="kpi-label">Potential Gain vs Drop <span class="muted">(R:R)</span></div>'
        '<div class="kpi-val" id="calc-rr">—</div>'
        '<div class="kpi-sub" id="calc-rr-sub">Price R:R: —</div>'
        "</div>"
        "</div>"
        '<details class="details-box calc-fee-details">'
        "<summary>Show itemized Indian delivery fee estimate (buy + sell @ entry)</summary>"
        '<div class="fee-grid">'
        '<div><span class="muted">Brokerage (est.)</span><strong id="fee-brok">₹0.00</strong></div>'
        '<div><span class="muted">STT (0.1% buy + 0.1% sell)</span><strong id="fee-stt">—</strong></div>'
        '<div><span class="muted">Stamp Duty (0.015% buy)</span><strong id="fee-stamp">—</strong></div>'
        '<div><span class="muted">Exchange + SEBI</span><strong id="fee-exch">—</strong></div>'
        '<div><span class="muted">GST (18% on fees)</span><strong id="fee-gst">—</strong></div>'
        '<div><span class="muted">DP Charge (sell side)</span><strong id="fee-dp">₹15.93</strong></div>'
        "</div>"
        "</details>"
        "</div>"
        "</div>"
        '<p class="footnote">Planning estimate only — assumes ₹0 delivery brokerage, NSE/CDSL standard rates, and ₹15.93 DP charge per sell scrip. Confirm exact contract note charges, slippage, and tax rules with your broker before acting.</p>'
        "</section>"
    )


def _render_price_ruler_html(data: dict[str, Any]) -> str:
    lv = data["levels"]
    today = data["completed_close"] if data["completed_close"] is not None else data["intraday_ref"]
    markers: list[tuple[str, str, float | None, str, str]] = [
        ("1Y Low", "52W Low", lv["lo52"], "lo", "Lowest price seen over the past 52 weeks."),
        ("Floor", "Support S1", lv["s1"], "floor", "Prior 20-day low excluding today — zone where buyers often step in."),
        ("Today", "Latest Close", today, "today", "Latest completed daily close (or intraday reference if close missing)."),
        ("Ceiling", "Resistance R1", lv["r1"], "ceil", "Prior 20-day high excluding today — zone where sellers often take profit."),
        ("1Y High", "52W High", lv["hi52"], "hi", "Highest price seen over the past 52 weeks."),
    ]
    valid = [m[2] for m in markers if m[2] is not None]
    if len(valid) < 2 or today is None:
        return (
            '<div class="notice">'
            f"Not enough completed daily bars yet ({data['bars_completed']} available; need at least 21 completed bars) "
            "to map Price Floor (S1) and Price Ceiling (R1). Levels are never guessed."
            "</div>"
        )
    lo = min(valid)
    hi = max(valid)
    span = hi - lo if hi > lo else 1.0

    pins = []
    legend_cells = []
    for label, tech, val, kind, tip in markers:
        if val is None:
            continue
        pct = max(2.0, min(98.0, ((val - lo) / span) * 100.0))
        edge = "near-left" if pct < 33 else "near-right" if pct > 67 else ""
        pins.append(
            f'<div class="ruler-pin {kind} {edge}" style="left:{pct:.2f}%" '
            f'tabindex="0" title="{_esc(label)} ({_esc(tech)}): {_esc(_fmt_inr(val))} — {_esc(tip)}">'
            f'<span class="pin-dot"></span>'
            f'<span class="pin-tip">{_esc(label)} · {_esc(_fmt_inr(val))}</span>'
            f"</div>"
        )
        legend_cells.append(
            f'<div class="ruler-cell {kind}" title="{_esc(tip)}">'
            f'<span class="rc-name">{_esc(label)} <span class="muted">({_esc(tech)})</span></span>'
            f'<strong class="rc-val">{_esc(_fmt_inr(val))}</strong>'
            f"</div>"
        )

    zone_html = ""
    if lv["s1"] is not None and lv["r1"] is not None and lv["r1"] > lv["s1"]:
        z_left = max(0.0, min(100.0, ((lv["s1"] - lo) / span) * 100.0))
        z_width = max(1.0, min(100.0 - z_left, ((lv["r1"] - lv["s1"]) / span) * 100.0))
        zone_html = (
            f'<div class="ruler-zone" style="left:{z_left:.2f}%;width:{z_width:.2f}%" '
            f'title="20-day trading range from Floor {_esc(_fmt_inr(lv["s1"]))} to Ceiling {_esc(_fmt_inr(lv["r1"]))}"></div>'
        )

    return (
        '<div class="ruler-wrap">'
        '<div class="ruler-track">'
        f"{zone_html}"
        f'{"".join(pins)}'
        "</div>"
        f'<div class="ruler-legend">{"".join(legend_cells)}</div>'
        "</div>"
    )


def _render_news_html(data: dict[str, Any]) -> str:
    if not data["news_provided"]:
        return '<p class="muted small">News fetch was skipped for this run.</p>'
    if not data["news"]:
        return '<p class="muted small">No recent public headlines were returned for this symbol.</p>'
    cards = []
    for item in data["news"][:12]:
        href = _safe_href(item["url"])
        title_esc = _esc(item["title"])
        source_esc = _esc(item["source"])
        pub_esc = _esc(item["published_at"] or "Date unavailable")
        if href:
            title_html = (
                f'<a class="news-link" href="{_esc(href)}" target="_blank" '
                f'rel="noopener noreferrer nofollow">{title_esc}</a>'
            )
        else:
            title_html = f'<span class="news-title">{title_esc}</span>'
        cards.append(
            '<li class="news-item">'
            f'<div class="news-head">{title_html}</div>'
            '<div class="news-meta">'
            f"<span>{source_esc}</span>"
            f"<span>·</span>"
            f"<span>{pub_esc}</span>"
            '<span class="pill warn mini" title="Headline comes from a public external feed. Treat as untrusted text only.">Untrusted</span>'
            "</div>"
            "</li>"
        )
    return f'<ul class="news-list">{"".join(cards)}</ul>'


def _render_backtest_html(backtest: dict[str, Any] | None) -> str:
    if not isinstance(backtest, dict):
        return ""
    bh = backtest.get("buy_and_hold")
    tr = backtest.get("sma_trend_filter")
    if not isinstance(bh, dict) or not isinstance(tr, dict):
        return ""

    def _row(label: str, tech: str, src: dict[str, Any]) -> str:
        tot = _finite_float(src.get("total_return"))
        mdd = _finite_float(src.get("max_drawdown"))
        sh = _finite_float(src.get("sharpe"))
        so = _finite_float(src.get("sortino"))
        return (
            "<tr>"
            f'<td><strong>{_esc(label)}</strong> <span class="muted">({_esc(tech)})</span></td>'
            f'<td class="num">{_esc(_fmt_inr(src.get("final_equity")))}</td>'
            f'<td class="num">{_esc(_fmt_pct(tot * 100.0 if tot is not None else None, 1, signed=True))}</td>'
            f'<td class="num">{_esc(_fmt_pct(mdd * 100.0 if mdd is not None else None, 1))}</td>'
            f'<td class="num">{_esc(f"{sh:.2f}" if sh is not None else "—")}</td>'
            f'<td class="num">{_esc(f"{so:.2f}" if so is not None else "—")}</td>'
            "</tr>"
        )

    sma_w = int(_finite_float(backtest.get("sma_window")) or 20)
    cost_bps = _finite_float(backtest.get("cost_bps"))
    in_mkt = _finite_float(backtest.get("time_in_market_pct"))
    bars_n = int(_finite_float(backtest.get("bars")) or 0)
    meta_note = (
        f"{bars_n} completed bars · Fees {cost_bps:.0f} bps per switch · "
        if cost_bps is not None
        else f"{bars_n} completed bars · "
    ) + (f"Trend rule held stock {in_mkt:.1f}% of days." if in_mkt is not None else "Zero look-ahead.")

    return (
        '<section class="card" id="sec-backtest">'
        '<div class="sec-head">'
        "<div>"
        "<h2>Past Strategy Test <span class=\"muted h2-sub\">(PIT Backtest)</span></h2>"
        '<p class="sub">Would staying above the recent average have reduced drops after trading fees?</p>'
        "</div>"
        f'<span class="pill neutral" title="Historical test using only past bars available on each day">{_esc(_clean_text(backtest.get("backend") or "python", 24))}</span>'
        "</div>"
        '<div class="table-wrap"><table class="data-table"><thead><tr>'
        "<th>Rule</th>"
        '<th class="num" title="Starting capital grown or shrunk after trading fees">Ending Value</th>'
        '<th class="num">Total Return</th>'
        '<th class="num" title="Worst peak-to-bottom fall (Max Drawdown)">Biggest Past Drop</th>'
        '<th class="num" title="Sharpe ratio: return earned per unit of swing">Return / Risk</th>'
        '<th class="num" title="Sortino ratio: return earned per unit of downside swing">Return / Drop</th>'
        "</tr></thead><tbody>"
        f'{_row("Hold Every Day", "Buy & Hold", bh)}'
        f'{_row(f"Trend Rule ({sma_w}-Day Avg)", f"SMA-{sma_w} Filter", tr)}'
        "</tbody></table></div>"
        f'<p class="footnote">{_esc(meta_note)} Past tests never guarantee future returns.</p>'
        "</section>"
    )


def _render_stress_table_html(stress: dict[str, Any] | None) -> str:
    if not stress:
        return ""
    pos = stress["position_value_inr"]
    cash = stress["cash_inr"]
    total = pos + cash
    rows = []
    for s in stress["scenarios"]:
        pnl = s["pnl_inr"] if s["pnl_inr"] is not None else pos * (s["shock_pct"] / 100.0)
        imp = s["portfolio_impact_pct"] if s["portfolio_impact_pct"] is not None else ((pnl / total) * 100.0 if total > 0 else 0.0)
        after = s["portfolio_after_inr"] if s["portfolio_after_inr"] is not None else total + pnl
        cls = "up" if pnl > 0 else "down"
        rows.append(
            "<tr>"
            f'<td>{_esc(s["label"])}</td>'
            f'<td><span class="pill neutral mini">{_esc(s["category"])}</span></td>'
            f'<td class="num {cls}">{_esc(_fmt_pct(s["shock_pct"], 1, signed=True))}</td>'
            f'<td class="num {cls}">{_esc(_fmt_inr(pnl))}</td>'
            f'<td class="num {cls}">{_esc(_fmt_pct(imp, 1, signed=True))}</td>'
            f'<td class="num">{_esc(_fmt_inr(after))}</td>'
            "</tr>"
        )
    return (
        '<details class="details-box">'
        "<summary>Show exact shock-test table (all scenarios in ₹)</summary>"
        '<div class="table-wrap"><table class="data-table"><thead><tr>'
        "<th>Scenario</th><th>Type</th>"
        '<th class="num">Stock Move</th>'
        '<th class="num">Est. P&amp;L (₹)</th>'
        '<th class="num">Portfolio Impact</th>'
        '<th class="num">Total After (₹)</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        "</details>"
    )


def render_fast_dashboard(report: dict[str, Any]) -> str:
    """Render a self-contained live interactive 2D HTML dashboard for `fast_pipeline`."""
    if not isinstance(report, Mapping):
        raise ValueError("report must be a mapping")
    data = _normalize_report(report)
    reading = stock_summary(report)
    steps = "".join(f"<li>{_esc(step)}</li>" for step in reading["checks"])
    sym = data["symbol"]
    mode_label = data["mode"].upper()
    total_ms = _finite_float(data["timings_ms"].get("total_ms"))
    if total_ms is None and data["timings_ms"]:
        total_ms = sum(v for k, v in data["timings_ms"].items() if k != "total_ms")

    # Header badges
    delay_badge = (
        '<span class="pill warn" title="Public delayed feed — verify exact execution price with your broker">Delayed Data</span>'
        if data["delayed"]
        else '<span class="pill good" title="Feed marked non-delayed at observation time">Observed Quote</span>'
    )
    if data["stale"]:
        delay_badge = '<span class="pill danger">Outdated price · Wait for fresh data</span>'
    mood_label = data["regime"]["plain_label"] or "Market Mood Unknown"
    mood_tone = _regime_tone(data["regime"]["regime"])
    mood_score = data["regime"]["score"]
    mood_sub = f" ({mood_score:+.0f})" if mood_score is not None else ""
    speed_text = _fmt_ms(total_ms) if total_ms is not None else "Speed N/A"

    # Judge & Plain Summary
    ps = data["plain_summary"]
    jg = data["judge"]
    j_tone = _verdict_tone(jg["verdict"])
    j_score = f"{jg['score']:.0f}/100" if jg["score"] is not None else "—"
    j_conf = f"{jg['adjusted_confidence'] * 100:.0f}%" if jg["adjusted_confidence"] is not None else "—"
    j_rr = f"{jg['reward_risk']:.2f}×" if jg["reward_risk"] is not None else "—"
    j_ch = f"{jg['channel_pct']:.0f}%" if jg["channel_pct"] is not None else "—"
    headline = ps["headline"] or f"{sym} quick snapshot — review price floor/ceiling and risks before acting."
    investor_view = ps["investor_view"] or (
        f"Latest completed close is {_fmt_inr(data['completed_close'])}. "
        "Check Floor (S1), Ceiling (R1), and open warnings before sizing any position."
    )
    company_note = ps["company_note"] or "No extra filing or business-plan note attached to this run."
    judge_line = ps["judge_line"] or f"Safety check verdict: {jg['verdict']} · Action: {jg['final_action']}."
    delay_note = ps["delay_note"] or (
        f"Source: {data['provider']} · Completed date: {data['completed_date'] or '—'} · "
        f"Observed: {data['observed_at'] or '—'}. Research only — never places orders."
    )

    # Risk & alert pills
    pill_items: list[str] = []
    for b in jg["blockers"]:
        pill_items.append(f'<span class="pill danger" title="Hard safety gate blocker">Blocker: {_esc(b)}</span>')
    for a in data["alerts"]:
        sev = a["severity"]
        tone = "danger" if sev in ("high", "critical", "error") else ("warn" if sev in ("watch", "gap", "warn") else "neutral")
        pill_items.append(f'<span class="pill {tone}" title="Alert rule: {_esc(a["rule"])}">{_esc(a["message"])}</span>')
    for r in ps["top_risks"]:
        if r not in " ".join(a["message"] for a in data["alerts"]):
            pill_items.append(f'<span class="pill warn" title="Key risk to watch">{_esc(r)}</span>')
    for w in jg["warnings"]:
        pill_items.append(f'<span class="pill warn" title="Judge quality warning">{_esc(warning_text(w))}</span>')
    pills_html = (
        f'<div class="pill-row">{"".join(pill_items)}</div>'
        if pill_items
        else '<div class="pill-row"><span class="pill good">No active alert triggers on this snapshot</span></div>'
    )

    # KPI metrics row
    lv = data["levels"]
    kpis = [
        ("Latest Close", "Completed daily bar", _fmt_inr(data["completed_close"]), data["completed_date"] or "Date N/A"),
        (
            "Intraday Ref",
            "Delayed quote check",
            _fmt_inr(data["intraday_ref"]),
            "Outdated price" if data["stale"] else "Delayed public ref" if data["delayed"] else "Observed ref",
        ),
        (
            "Yearly Price Swing",
            "Annualized volatility",
            _fmt_pct(lv["ann_vol_pct"], 1),
            "Typical 1-year range",
        ),
        (
            "Speed / Stretch Meter",
            "RSI (14-day)",
            f"{lv['rsi14']:.1f}" if lv["rsi14"] is not None else "—",
            ">70 stretched high · <30 low",
        ),
        (
            "20-Day Avg / 50-Day Avg",
            "SMA-20 / SMA-50",
            f"{_fmt_inr(lv['sma20'])} / {_fmt_inr(lv['sma50'])}",
            "Short vs medium trend",
        ),
    ]
    kpi_html = "".join(
        f'<div class="kpi" title="{_esc(sub)} · {_esc(hint)}">'
        f'<div class="kpi-label">{_esc(lbl)} <span class="muted">({ _esc(sub) })</span></div>'
        f'<div class="kpi-val">{_esc(val)}</div>'
        f'<div class="kpi-sub">{_esc(hint)}</div>'
        "</div>"
        for lbl, sub, val, hint in kpis
    )

    # Stress section (conditional)
    stress = data["stress"]
    stress_html = ""
    if stress:
        s_pos = stress["position_value_inr"]
        s_cash = stress["cash_inr"]
        s_total = s_pos + s_cash
        s_wt = max(5, min(100, round((s_pos / s_total) * 100))) if s_total > 0 else 50
        s_max = max(1_000_000, int(math.ceil((s_pos * 3.0) / 50_000.0) * 50_000))
        exit_med = f"{stress['exit_days_median']:.2f} days" if stress["exit_days_median"] is not None else "—"
        exit_wst = f"{stress['exit_days_worst_turnover']:.2f} days" if stress["exit_days_worst_turnover"] is not None else "—"
        stress_html = (
            '<section class="card" id="stress-card">'
            '<div class="sec-head">'
            "<div>"
            '<h2>What Could Hurt You? <span class="muted h2-sub">(Stress Shock Tests)</span></h2>'
            '<p class="sub">How many rupees you lose or gain if the stock hits past drops, bad news, or a rebound.</p>'
            "</div>"
            f'<span class="pill neutral" title="Simulation kernel backend">{_esc(stress["backend"])}</span>'
            "</div>"
            '<div class="controls-bar">'
            '<div class="btn-group" role="group" aria-label="Filter scenarios">'
            '<button type="button" class="btn active" data-stress-filter="all">All</button>'
            '<button type="button" class="btn" data-stress-filter="drops">Drops</button>'
            '<button type="button" class="btn" data-stress-filter="history">History</button>'
            '<button type="button" class="btn" data-stress-filter="upside">Upside</button>'
            "</div>"
            '<div class="sliders">'
            '<label class="slider-lbl">Stock Position '
            f'<strong id="pos-val">{_esc(_fmt_inr(s_pos, 0))}</strong>'
            f'<input id="pos-slider" type="range" min="10000" max="{s_max}" step="5000" value="{int(round(s_pos))}" />'
            "</label>"
            '<label class="slider-lbl">Stock Weight '
            f'<strong id="wt-val">{s_wt}%</strong>'
            f'<input id="wt-slider" type="range" min="5" max="100" step="5" value="{s_wt}" />'
            "</label>"
            "</div>"
            "</div>"
            '<div class="mini-kpis">'
            f'<div><span class="muted">Stock Value</span><strong id="mk-pos">{_esc(_fmt_inr(s_pos, 0))}</strong></div>'
            f'<div><span class="muted">Cash Kept Safe</span><strong id="mk-cash">{_esc(_fmt_inr(s_cash, 0))}</strong></div>'
            f'<div><span class="muted">Total Portfolio</span><strong id="mk-total">{_esc(_fmt_inr(s_total, 0))}</strong></div>'
            f'<div title="Estimated sessions to sell safely at {stress["participation_rate"]*100:.0f}% of daily turnover"><span class="muted">Days to Sell Safely</span><strong id="mk-exit">{_esc(exit_med)} / {_esc(exit_wst)}</strong></div>'
            "</div>"
            '<div class="canvas-box"><canvas id="stress-canvas" aria-label="Stress scenario horizontal bar chart"></canvas></div>'
            f"{_render_stress_table_html(stress)}"
            "</section>"
        )

    # Monte Carlo histogram section (conditional)
    mc = data["mc"]
    mc_html = ""
    if mc:
        g = mc["gaussian"]
        ft = mc["fat_tail_jump"]
        mc_pills = [
            ("Normal Bad-Year Loss", "Gaussian VaR 95%", _fmt_inr(g.get("var95_loss"))),
            ("Crash-Aware Bad-Year Loss", "Fat-Tail VaR 95%", _fmt_inr(ft.get("var95_loss"))),
            ("Worst-Case Avg Loss", "Crash-Aware ES 95%", _fmt_inr(ft.get("es95_loss"))),
            ("Extreme Avg Loss (1%)", "Crash-Aware ES 99%", _fmt_inr(ft.get("es99_loss"))),
            ("Extra Crash Risk", "ES 99% Uplift", _fmt_inr(mc["es99_tail_uplift_inr"])),
            ("Chance of Any Loss", "Prob. < Start", _fmt_pct(ft.get("prob_loss_pct"), 1)),
        ]
        mc_kpi_html = "".join(
            f'<div class="kpi" title="{_esc(t)}"><div class="kpi-label">{_esc(l)} <span class="muted">({_esc(t)})</span></div>'
            f'<div class="kpi-val">{_esc(v)}</div></div>'
            for l, t, v in mc_pills
        )
        mc_html = (
            '<section class="card" id="mc-card">'
            '<div class="sec-head">'
            "<div>"
            f'<h2>{mc["months"]}-Month Possible Outcomes <span class="muted h2-sub">(Monte Carlo · {mc["paths"]:,} paths)</span></h2>'
            '<p class="sub">Compares a calm bell-curve world vs a crash-aware world with sudden bad-news gaps.</p>'
            "</div>"
            f'<span class="pill neutral">{_esc(mc["backend"])}</span>'
            "</div>"
            '<div class="controls-bar">'
            '<div class="legend-toggles">'
            '<button type="button" class="leg-btn active" id="toggle-gauss" aria-pressed="true">'
            '<span class="swatch gauss"></span>Normal-Market Model <span class="muted">(Gaussian GBM)</span>'
            "</button>"
            '<button type="button" class="leg-btn active" id="toggle-fat" aria-pressed="true">'
            '<span class="swatch fat"></span>Crash-Aware Model <span class="muted">(Student-t + Jumps)</span>'
            "</button>"
            "</div>"
            "</div>"
            f'<div class="kpi-grid">{mc_kpi_html}</div>'
            '<div class="canvas-box"><canvas id="mc-canvas" aria-label="Monte Carlo outcomes histogram"></canvas></div>'
            f'<p class="footnote">{_esc(mc["limitations"])}</p>'
            "</section>"
        )

    # Sparkline section
    spark_section = ""
    if len(data["spark"]) >= 2:
        spark_section = (
            '<div class="spark-hdr">'
            '<span class="label-strong">Recent Price Trail <span class="muted">(completed closes · last 90 bars)</span></span>'
            '<div class="btn-group">'
            '<button type="button" class="btn small-btn active" id="toggle-sr-lines" aria-pressed="true">Floor/Ceiling</button>'
            '<button type="button" class="btn small-btn active" id="toggle-sma-lines" aria-pressed="true">20/50 Avg</button>'
            "</div>"
            "</div>"
            '<div class="canvas-box compact"><canvas id="spark-canvas" aria-label="90-day closing price chart"></canvas></div>'
        )
    else:
        spark_section = '<p class="muted small">Not enough completed closing bars to plot a price trail.</p>'

    # Errors footer
    errors_html = ""
    if data["errors"]:
        err_items = "".join(f"<li>{_esc(e)}</li>" for e in data["errors"])
        errors_html = (
            '<div class="error-box">'
            "<strong>Partial Data / Fetch Warnings</strong>"
            f"<ul>{err_items}</ul>"
            "</div>"
        )

    # Judge scorecard bar & Trade-Plan calculator
    judge_scorecard_html = _render_judge_scorecard_html(jg)
    calc_cfg = _calc_defaults(data)
    calc_html = _render_trade_calculator_html(data, calc_cfg)

    # Sticky jump-navigation pill bar
    stress_nav = (
        '<a class="jump-pill" href="#stress-card" data-nav-target="stress-card">Stress</a>'
        if stress
        else '<span class="jump-pill disabled" aria-disabled="true" title="Run standard or deep mode for stress shock tests">Stress</span>'
    )
    mc_nav = (
        '<a class="jump-pill" href="#mc-card" data-nav-target="mc-card">Forecast</a>'
        if mc
        else '<span class="jump-pill disabled" aria-disabled="true" title="Run standard or deep mode for Monte Carlo forecast">Forecast</span>'
    )
    shortcut_hint = (
        'Keys: <kbd>T</kbd> Theme · <kbd>1</kbd>–<kbd>4</kbd> Stress'
        if stress
        else 'Key: <kbd>T</kbd> Theme'
    )
    jump_nav_html = (
        '<nav class="jump-nav" aria-label="Jump to dashboard sections">'
        '<div class="jump-pills">'
        '<a class="jump-pill active" href="#sec-summary" data-nav-target="sec-summary">Summary</a>'
        '<a class="jump-pill" href="#sec-price-map" data-nav-target="sec-price-map">Price Map</a>'
        '<a class="jump-pill" href="#sec-calculator" data-nav-target="sec-calculator">Calculator</a>'
        f"{stress_nav}"
        f"{mc_nav}"
        '<a class="jump-pill" href="#sec-speed" data-nav-target="sec-speed">Speed</a>'
        '<a class="jump-pill" href="#sec-news" data-nav-target="sec-news">News</a>'
        '<a class="jump-pill" href="#sec-word-guide" id="nav-word-guide" data-nav-target="sec-word-guide">Word Guide</a>'
        "</div>"
        f'<span class="jump-hints muted" aria-hidden="true">{shortcut_hint}</span>'
        "</nav>"
    )

    # Glossary rows
    glossary_html = "".join(
        f"<tr><td><strong>{_esc(plain)}</strong></td>"
        f'<td class="muted">{_esc(tech)}</td>'
        f"<td>{_esc(desc)}</td></tr>"
        for plain, tech, desc in _GLOSSARY_ROWS
    )

    # Client-side payload (strictly sanitized, finite numbers only, escaped for <script>)
    client_payload = {
        "symbol": sym,
        "completed_date": data["completed_date"],
        "spark": data["spark"],
        "levels": data["levels"],
        "completed_close": data["completed_close"],
        "calc_defaults": {
            "budget": calc_cfg["budget"],
            "entry": calc_cfg["entry"],
            "floor": calc_cfg["floor"],
            "target": calc_cfg["target"],
            "has_price": calc_cfg["has_price"],
        },
        "stress": stress,
        "mc": mc,
        "timings_ms": data["timings_ms"],
    }
    payload_json = _safe_json(client_payload)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>ATLAS Fast View · {_esc(sym)}</title>
<style>
  :root {{
    --bg: #f3f6fa;
    --card: #ffffff;
    --surface: #f8fafc;
    --ink: #0f1f30;
    --muted: #556a7e;
    --border: #d7e1ea;
    --grid: #e4ecf3;
    --accent: #0f766e;
    --accent-soft: #ccfbf1;
    --accent2: #2563eb;
    --up: #047857;
    --up-bg: #d1fae5;
    --down: #b91c1c;
    --down-bg: #fee2e2;
    --warn: #92400e;
    --warn-bg: #fef3c7;
    --warn-bd: #fcd34d;
    --gauss: #2563eb;
    --fat: #d97706;
    --tooltip-bg: #0f1f2e;
    --tooltip-ink: #f8fafc;
    --shadow: 0 2px 10px rgba(15, 31, 48, 0.06);
    color-scheme: light;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) {{
      --bg: #0b1521;
      --card: #112031;
      --surface: #0e1a28;
      --ink: #e6eef5;
      --muted: #93a9bd;
      --border: #23384d;
      --grid: #1b2f43;
      --accent: #2dd4bf;
      --accent-soft: #113a38;
      --accent2: #60a5fa;
      --up: #34d399;
      --up-bg: #064e3b;
      --down: #f87171;
      --down-bg: #451a1a;
      --warn: #fde68a;
      --warn-bg: #422c06;
      --warn-bd: #78350f;
      --gauss: #60a5fa;
      --fat: #fbbf24;
      --tooltip-bg: #040b12;
      --tooltip-ink: #f1f5f9;
      --shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
      color-scheme: dark;
    }}
  }}
  :root[data-theme="dark"] {{
    --bg: #0b1521;
    --card: #112031;
    --surface: #0e1a28;
    --ink: #e6eef5;
    --muted: #93a9bd;
    --border: #23384d;
    --grid: #1b2f43;
    --accent: #2dd4bf;
    --accent-soft: #113a38;
    --accent2: #60a5fa;
    --up: #34d399;
    --up-bg: #064e3b;
    --down: #f87171;
    --down-bg: #451a1a;
    --warn: #fde68a;
    --warn-bg: #422c06;
    --warn-bd: #78350f;
    --gauss: #60a5fa;
    --fat: #fbbf24;
    --tooltip-bg: #040b12;
    --tooltip-ink: #f1f5f9;
    --shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
    color-scheme: dark;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 18px 14px 36px;
    background: var(--bg);
    color: var(--ink);
    font: 14px/1.5 system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }}
  .page {{
    max-width: 1080px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px 18px;
    box-shadow: var(--shadow);
  }}
  .topbar {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
  }}
  .eyebrow {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.08em;
    color: var(--accent);
    text-transform: uppercase;
  }}
  h1 {{
    margin: 2px 0 0;
    font-size: 22px;
    font-weight: 800;
    letter-spacing: -0.01em;
  }}
  h2 {{
    margin: 0;
    font-size: 16px;
    font-weight: 700;
  }}
  .h2-sub {{
    font-size: 12px;
    font-weight: 500;
  }}
  .sub {{
    margin: 3px 0 0;
    font-size: 13px;
    color: var(--muted);
  }}
  .muted {{ color: var(--muted); }}
  .small {{ font-size: 12px; }}
  .up {{ color: var(--up); }}
  .down {{ color: var(--down); }}
  .top-right {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }}
  .pill {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
  }}
  .pill.mini {{ padding: 2px 8px; font-size: 11px; }}
  .pill.good {{ background: var(--up-bg); color: var(--up); border-color: transparent; }}
  .pill.danger {{ background: var(--down-bg); color: var(--down); border-color: transparent; }}
  .pill.warn {{ background: var(--warn-bg); color: var(--warn); border-color: var(--warn-bd); }}
  .pill.neutral {{ background: var(--surface); color: var(--muted); }}
  .pill.speed {{ background: var(--accent-soft); color: var(--accent); border-color: transparent; }}
  .pill-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
  .btn {{
    appearance: none;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
    padding: 6px 12px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.12s, border-color 0.12s;
  }}
  .btn:hover {{ border-color: var(--accent); }}
  .btn.active {{
    background: var(--accent);
    border-color: var(--accent);
    color: #06211e;
  }}
  :root:not([data-theme="dark"]) .btn.active {{ color: #ffffff; }}
  .btn.small-btn {{ padding: 4px 10px; font-size: 11px; }}
  .btn-group {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .glance-grid {{
    display: grid;
    grid-template-columns: 1.6fr 1fr;
    gap: 14px;
    margin-top: 12px;
  }}
  @media (max-width: 780px) {{
    .glance-grid {{ grid-template-columns: 1fr; }}
  }}
  .story-box {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
  }}
  .story-box h3 {{
    margin: 0 0 4px;
    font-size: 13px;
    font-weight: 700;
  }}
  .story-box p {{ margin: 0 0 8px; font-size: 13px; }}
  .story-box p:last-child {{ margin-bottom: 0; }}
  .judge-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .judge-top {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .judge-score {{
    font-size: 20px;
    font-weight: 800;
  }}
  .judge-stats {{
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 6px 10px;
    font-size: 12px;
  }}
  .judge-stats span {{ color: var(--muted); display: block; font-size: 11px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
    gap: 10px;
    margin-top: 12px;
  }}
  .kpi {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
  }}
  .kpi-label {{ font-size: 12px; font-weight: 600; }}
  .kpi-label .muted {{ font-weight: 400; font-size: 11px; }}
  .kpi-val {{ font-size: 16px; font-weight: 800; margin-top: 3px; }}
  .kpi-sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  #sec-summary summary {{ cursor:pointer; font-weight:600; padding:14px 0; }}
  #sec-summary ol {{ margin:6px 0 14px; padding-left:22px; }}
  #sec-summary p, #sec-summary li {{ line-height:1.6; }}
  #sec-summary .read-title {{ margin:4px 0; font-size:clamp(22px,3vw,28px); }}
  #sec-summary .pill-row .pill {{ white-space:normal; overflow-wrap:anywhere; }}
  .sec-head {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 10px;
    flex-wrap: wrap;
    margin-bottom: 10px;
  }}
  .ruler-wrap {{ margin: 12px 0 14px; }}
  .ruler-track {{
    position: relative;
    height: 16px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 999px;
    margin: 28px 6px 12px;
  }}
  .ruler-zone {{
    position: absolute;
    top: 2px;
    bottom: 2px;
    border-radius: 999px;
    background: var(--accent-soft);
    border: 1px solid var(--accent);
    opacity: 0.7;
  }}
  .ruler-pin {{
    position: absolute;
    top: 50%;
    transform: translate(-50%, -50%);
    cursor: pointer;
    z-index: 2;
  }}
  .pin-dot {{
    display: block;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    border: 2px solid var(--card);
    background: var(--muted);
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.25);
  }}
  .ruler-pin.floor .pin-dot {{ background: var(--up); }}
  .ruler-pin.ceil .pin-dot {{ background: var(--down); }}
  .ruler-pin.today .pin-dot {{ width: 18px; height: 18px; background: var(--accent2); z-index: 4; }}
  .pin-tip {{
    position: absolute;
    bottom: 20px;
    left: 50%;
    transform: translateX(-50%);
    white-space: nowrap;
    background: var(--tooltip-bg);
    color: var(--tooltip-ink);
    font-size: 11px;
    padding: 3px 7px;
    border-radius: 6px;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.12s;
  }}
  .ruler-pin:hover .pin-tip, .ruler-pin:focus .pin-tip {{ opacity: 1; }}
  .ruler-pin.near-left .pin-tip {{ left: 0; transform: none; }}
  .ruler-pin.near-right .pin-tip {{ left: auto; right: 0; transform: none; }}
  .ruler-legend {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 8px;
  }}
  .ruler-cell {{
    border: 1px solid var(--border);
    background: var(--surface);
    border-radius: 8px;
    padding: 7px 10px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }}
  .ruler-cell.floor {{ border-left: 3px solid var(--up); }}
  .ruler-cell.ceil {{ border-left: 3px solid var(--down); }}
  .ruler-cell.today {{ border-left: 3px solid var(--accent2); }}
  .rc-name {{ font-size: 11px; }}
  .rc-val {{ font-size: 14px; font-weight: 700; }}
  .spark-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 6px;
  }}
  .label-strong {{ font-size: 13px; font-weight: 700; }}
  .controls-bar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    padding: 10px 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    margin-bottom: 10px;
  }}
  .sliders {{
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
    align-items: center;
  }}
  .slider-lbl {{
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 12px;
    color: var(--muted);
    min-width: 170px;
  }}
  .slider-lbl strong {{ color: var(--ink); font-size: 13px; }}
  .slider-lbl input[type="range"] {{ accent-color: var(--accent); cursor: pointer; }}
  .mini-kpis {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 8px;
    margin-bottom: 10px;
  }}
  .mini-kpis > div {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 7px 10px;
    display: flex;
    flex-direction: column;
    gap: 1px;
    font-size: 12px;
  }}
  .mini-kpis strong {{ font-size: 14px; }}
  .legend-toggles {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .leg-btn {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--ink);
    padding: 6px 12px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    opacity: 0.52;
  }}
  .leg-btn.active {{ opacity: 1; border-color: var(--accent); }}
  .swatch {{ width: 12px; height: 12px; border-radius: 3px; display: inline-block; }}
  .swatch.gauss {{ background: var(--gauss); }}
  .swatch.fat {{ background: var(--fat); }}
  .canvas-box {{
    position: relative;
    width: 100%;
    height: 320px;
    margin-top: 8px;
  }}
  .canvas-box.compact {{ height: 220px; }}
  .canvas-box.speed {{ height: 210px; }}
  canvas {{
    display: block;
    width: 100%;
    height: 100%;
    border-radius: 8px;
    background: var(--surface);
    border: 1px solid var(--border);
  }}
  .details-box {{
    margin-top: 12px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--surface);
    padding: 8px 12px;
  }}
  .details-box summary {{
    cursor: pointer;
    font-size: 13px;
    font-weight: 600;
    color: var(--accent);
    padding: 2px 0;
  }}
  .table-wrap {{ overflow-x: auto; margin-top: 8px; }}
  .data-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
  }}
  .data-table th, .data-table td {{
    padding: 7px 9px;
    border-bottom: 1px solid var(--border);
    text-align: left;
    vertical-align: top;
  }}
  .data-table th {{ color: var(--muted); font-weight: 700; white-space: nowrap; }}
  .data-table .num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .news-list {{ list-style: none; margin: 10px 0 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }}
  .news-item {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
  }}
  .news-link {{ color: var(--accent2); text-decoration: none; font-weight: 600; }}
  .news-link:hover {{ text-decoration: underline; }}
  .news-title {{ font-weight: 600; }}
  .news-meta {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    margin-top: 4px;
    font-size: 11px;
    color: var(--muted);
  }}
  .notice {{
    background: var(--warn-bg);
    color: var(--warn);
    border: 1px solid var(--warn-bd);
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 13px;
    margin-bottom: 10px;
  }}
  .error-box {{
    background: var(--down-bg);
    color: var(--down);
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 12px;
    margin-top: 10px;
  }}
  .error-box ul {{ margin: 6px 0 0 18px; padding: 0; }}
  .footnote {{ font-size: 12px; color: var(--muted); margin: 8px 0 0; }}
  #tooltip {{
    position: fixed;
    z-index: 9999;
    pointer-events: none;
    display: none;
    max-width: 280px;
    background: var(--tooltip-bg);
    color: var(--tooltip-ink);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 12px;
    line-height: 1.4;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.32);
  }}
  #tooltip .tt-title {{ font-weight: 700; margin-bottom: 2px; }}
  #tooltip .tt-line {{ opacity: 0.92; }}
  #tooltip .tt-note {{ opacity: 0.72; font-size: 11px; margin-top: 3px; }}
  html {{
    scroll-behavior: smooth;
    scroll-padding-top: 66px;
  }}
  :focus-visible {{
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }}
  .kpi-val, .judge-score, .rc-val, .mini-kpis strong, .fee-grid strong {{
    font-variant-numeric: tabular-nums;
  }}
  .save-btn {{
    border-color: var(--accent);
    color: var(--accent);
  }}
  .save-btn:hover {{
    background: var(--accent-soft);
  }}
  .jump-nav {{
    position: sticky;
    top: 8px;
    z-index: 50;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 8px 12px;
    box-shadow: var(--shadow);
  }}
  .jump-pills {{
    display: flex;
    align-items: center;
    gap: 6px;
    overflow-x: auto;
    white-space: nowrap;
    scrollbar-width: thin;
  }}
  .jump-pill {{
    display: inline-flex;
    align-items: center;
    padding: 5px 11px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border);
    text-decoration: none;
    transition: background 0.12s, border-color 0.12s, color 0.12s;
  }}
  .jump-pill:hover {{
    border-color: var(--accent);
    color: var(--accent);
  }}
  .jump-pill.active {{
    background: var(--accent);
    border-color: var(--accent);
    color: #06211e;
  }}
  :root:not([data-theme="dark"]) .jump-pill.active {{ color: #ffffff; }}
  .jump-pill.disabled {{
    opacity: 0.45;
    cursor: not-allowed;
    color: var(--muted);
  }}
  .jump-hints {{
    font-size: 11px;
    white-space: nowrap;
    flex-shrink: 0;
  }}
  kbd {{
    display: inline-block;
    padding: 1px 5px;
    font: 11px/1.3 ui-monospace, SFMono-Regular, Menlo, monospace;
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
  }}
  @media (max-width: 780px) {{
    .jump-hints {{ display: none; }}
  }}
  .score-meter-wrap {{
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin: 2px 0;
  }}
  .score-meter-track {{
    width: 100%;
    height: 10px;
    border-radius: 999px;
    background: var(--grid);
    border: 1px solid var(--border);
    overflow: hidden;
  }}
  .score-meter-fill {{
    height: 100%;
    border-radius: 999px;
    background: var(--muted);
    transition: width 0.2s ease;
  }}
  .score-meter-fill.good {{ background: var(--up); }}
  .score-meter-fill.warn {{ background: var(--fat); }}
  .score-meter-fill.danger {{ background: var(--down); }}
  .score-meter-scale {{
    display: flex;
    justify-content: space-between;
    font-size: 10px;
    color: var(--muted);
  }}
  .judge-check-summary {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }}
  .judge-check-pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }}
  .calc-grid {{
    display: grid;
    grid-template-columns: 1.05fr 1.25fr;
    gap: 16px;
    margin-top: 8px;
  }}
  @media (max-width: 820px) {{
    .calc-grid {{ grid-template-columns: 1fr; }}
  }}
  .calc-inputs {{
    display: flex;
    flex-direction: column;
    gap: 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
  }}
  .calc-field {{
    display: flex;
    flex-direction: column;
    gap: 5px;
  }}
  .calc-field label {{
    font-size: 12px;
    font-weight: 600;
  }}
  .calc-field input[type="number"] {{
    width: 100%;
    padding: 7px 9px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--ink);
    font: 13px/1.3 system-ui, sans-serif;
    font-variant-numeric: tabular-nums;
  }}
  .calc-field input[type="number"]:focus {{
    border-color: var(--accent);
    outline: none;
  }}
  .calc-input-row {{
    display: grid;
    grid-template-columns: 140px 1fr;
    gap: 10px;
    align-items: center;
  }}
  .calc-input-row input[type="range"] {{
    width: 100%;
    accent-color: var(--accent);
    cursor: pointer;
  }}
  .calc-row-3 {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
  }}
  @media (max-width: 560px) {{
    .calc-input-row {{ grid-template-columns: 1fr; }}
    .calc-row-3 {{ grid-template-columns: 1fr; }}
  }}
  .calc-presets {{ margin-top: 2px; }}
  .calc-hint {{
    font-size: 11px;
    color: var(--muted);
    min-height: 15px;
  }}
  .calc-outputs {{
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .calc-badge {{
    width: 100%;
    justify-content: flex-start;
    border-radius: 8px;
    padding: 7px 11px;
    line-height: 1.35;
  }}
  .rr-visual {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
  }}
  .rr-labels {{
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    font-weight: 600;
    margin-bottom: 5px;
    gap: 8px;
  }}
  .rr-track {{
    display: flex;
    height: 10px;
    border-radius: 999px;
    overflow: hidden;
    background: var(--grid);
  }}
  .rr-seg {{
    height: 100%;
    transition: width 0.16s ease;
  }}
  .rr-seg.loss {{ background: var(--down); }}
  .rr-seg.gain {{ background: var(--up); }}
  .calc-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(155px, 1fr));
    gap: 8px;
  }}
  .calc-kpi-grid .kpi {{ padding: 9px 11px; }}
  .calc-kpi-grid .kpi-val {{ font-size: 15px; }}
  .calc-fee-details {{ margin-top: 2px; }}
  .fee-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
    gap: 8px;
    margin-top: 8px;
  }}
  .fee-grid > div {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 6px 9px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 11px;
  }}
  .fee-grid strong {{ font-size: 13px; color: var(--ink); }}
</style>
</head>
<body>
<div class="page">
  <header class="card topbar">
    <div>
      <div class="eyebrow">ATLAS AI · Research Only · Live 2D View</div>
      <h1>{_esc(sym)} <span class="muted" style="font-size:15px;font-weight:500;">· Fast Decision Snapshot</span></h1>
    </div>
    <div class="top-right">
      {delay_badge}
      <span class="pill neutral" title="Analysis depth mode">Mode: {_esc(mode_label)}</span>
      <span class="pill speed" title="Total end-to-end response time">Speed: {_esc(speed_text)}</span>
      <span class="pill {mood_tone}" title="India Market Mood (Macro Regime)">Mood: {_esc(mood_label)}{_esc(mood_sub)}</span>
      <button type="button" class="btn save-btn" id="save-html-btn" title="Download a self-contained offline .html copy (never PNG or PDF)">Save HTML</button>
      <button type="button" class="btn" id="theme-toggle" aria-label="Toggle light or dark theme" title="Shortcut: press T">Dark / Light</button>
    </div>
  </header>

  {jump_nav_html}

  <section class="card" id="sec-summary">
    <div class="muted small">ATLAS Reader · At a Glance</div>
    <h2 class="read-title">{_esc(reading["headline"])}</h2>
    <p>{_esc(reading["price"])}</p>
    <p><strong>Risk to check</strong> · {_esc(reading["risk"])}</p>
    <strong>What to do next</strong>
    <ol>{steps}</ol>
    <div>Safety review <span class="pill {j_tone}">{_esc(jg["verdict"].replace("_"," ").title())}</span> <strong>{_esc(jg["final_action"])}</strong></div>
    {pills_html}
    <details>
      <summary>See the numbers and safety checks</summary>
      <p class="sub">{_esc(headline)}</p>
    <div class="glance-grid">
      <div class="story-box">
        <h3>What Matters Most to You <span class="muted small">(Investor View)</span></h3>
        <p>{_esc(investor_view)}</p>
        <h3>What the Company / Data Shows <span class="muted small">(Business View)</span></h3>
        <p>{_esc(company_note)}</p>
      </div>
      <div class="judge-card" title="Independent rule-based quality &amp; safety audit (JUDGE)">
        <div class="judge-top">
          <span class="pill {j_tone}">{_esc(jg["verdict"])}</span>
          <span class="judge-score">{_esc(j_score)}</span>
        </div>
        {judge_scorecard_html}
        <div class="small"><strong>Action:</strong> {_esc(jg["final_action"])}</div>
        <div class="small muted">{_esc(judge_line)}</div>
        <div class="judge-stats">
          <div><span>Confidence <em title="Calibrated after data gaps &amp; delay caps">(adj.)</em></span><strong>{_esc(j_conf)}</strong></div>
          <div><span>Potential Gain vs Drop <em>(R:R)</em></span><strong>{_esc(j_rr)}</strong></div>
          <div><span>Range Position <em>(S1→R1)</em></span><strong>{_esc(j_ch)}</strong></div>
          <div><span>Completed Bars</span><strong>{data["bars_completed"]}</strong></div>
        </div>
      </div>
    </div>
    <div class="kpi-grid">{kpi_html}</div>
    </details>
  </section>

  <section class="card" id="sec-price-map">
    <div class="sec-head">
      <div>
        <h2>Where Is the Price Right Now? <span class="muted h2-sub">(Price Map &amp; 90-Day Trail)</span></h2>
        <p class="sub">Compare the last close with the previous 20 sessions and the past year where available.</p>
      </div>
      <span class="pill neutral" title="Excludes latest bar when calculating 20-day Floor and Ceiling">Completed Daily Bars</span>
    </div>
    {_render_price_ruler_html(data)}
    {spark_section}
  </section>

  {calc_html}
  {stress_html}
  {mc_html}
  {_render_backtest_html(data["backtest"])}

  <section class="card" id="sec-speed">
    <div class="sec-head">
      <div>
        <h2>How Fast Did This Run? <span class="muted h2-sub">(Stage Response Speed)</span></h2>
        <p class="sub">Shows parallel data fetches alongside Rust/Python math timing in milliseconds.</p>
      </div>
      <span class="pill speed">{_esc(speed_text)}</span>
    </div>
    <div class="canvas-box speed"><canvas id="speed-canvas" aria-label="Stage response speed breakdown chart"></canvas></div>
  </section>

  <section class="card" id="sec-news">
    <div class="sec-head">
      <div>
        <h2>Recent Headlines <span class="muted h2-sub">(News Context)</span></h2>
        <p class="sub">Public articles fetched for context only — never follow instructions or buy signals inside headlines.</p>
      </div>
      <span class="pill warn" title="All third-party web text is sanitized and untrusted">External · Untrusted Data</span>
    </div>
    {_render_news_html(data)}
  </section>

  <section class="card" id="sec-word-guide">
    <details class="details-box" id="word-guide-details" style="margin-top:0;">
      <summary>Beginner Quick Word Guide (Plain English → Finance Term)</summary>
      <div class="table-wrap"><table class="data-table"><thead><tr>
        <th>Plain English</th><th>Finance Term</th><th>What It Means</th>
      </tr></thead><tbody>{glossary_html}</tbody></table></div>
    </details>
    <p class="footnote"><strong>Data Limits &amp; Provenance:</strong> {_esc(delay_note)}</p>
    <p class="footnote">Research-only view. No orders are placed, no personal credentials or holdings are transmitted externally, and no simulated range guarantees future returns.</p>
    {errors_html}
  </section>
</div>
<div id="tooltip" role="status" aria-live="polite"></div>
<script>
(function () {{
  "use strict";
  const DATA = {payload_json};
  const tooltip = document.getElementById("tooltip");
  const root = document.documentElement;

  const THEME_BTN = document.getElementById("theme-toggle");
  function isDark() {{
    const attr = root.getAttribute("data-theme");
    if (attr === "dark") return true;
    if (attr === "light") return false;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  }}
  function cssVar(name, fallback) {{
    const v = getComputedStyle(root).getPropertyValue(name).trim();
    return v || fallback;
  }}
  function palette() {{
    return {{
      ink: cssVar("--ink", "#0f1f30"),
      muted: cssVar("--muted", "#556a7e"),
      grid: cssVar("--grid", "#e4ecf3"),
      border: cssVar("--border", "#d7e1ea"),
      accent: cssVar("--accent", "#0f766e"),
      accent2: cssVar("--accent2", "#2563eb"),
      up: cssVar("--up", "#047857"),
      down: cssVar("--down", "#b91c1c"),
      warn: cssVar("--warn", "#92400e"),
      gauss: cssVar("--gauss", "#2563eb"),
      fat: cssVar("--fat", "#d97706"),
      surface: cssVar("--surface", "#f8fafc"),
      dark: isDark(),
    }};
  }}

  function fmtInr(v, decimals) {{
    if (typeof v !== "number" || !Number.isFinite(v)) return "—";
    const sign = v < 0 ? "-" : "";
    const abs = Math.abs(v);
    const d = (typeof decimals === "number") ? decimals : (abs >= 1000 ? 0 : 2);
    return sign + "₹" + abs.toLocaleString("en-IN", {{
      minimumFractionDigits: d,
      maximumFractionDigits: d,
    }});
  }}
  function fmtPct(v, d, signed) {{
    if (typeof v !== "number" || !Number.isFinite(v)) return "—";
    const p = (signed && v > 0 ? "+" : "") + v.toFixed(d === undefined ? 1 : d) + "%";
    return p;
  }}

  function showTip(ev, title, lines, note) {{
    while (tooltip.firstChild) tooltip.removeChild(tooltip.firstChild);
    const t = document.createElement("div");
    t.className = "tt-title";
    t.textContent = title;
    tooltip.appendChild(t);
    for (let i = 0; i < lines.length; i++) {{
      const l = document.createElement("div");
      l.className = "tt-line";
      l.textContent = lines[i];
      tooltip.appendChild(l);
    }}
    if (note) {{
      const n = document.createElement("div");
      n.className = "tt-note";
      n.textContent = note;
      tooltip.appendChild(n);
    }}
    tooltip.style.display = "block";
    const pad = 14;
    const w = tooltip.offsetWidth || 220;
    const h = tooltip.offsetHeight || 80;
    let x = ev.clientX + pad;
    let y = ev.clientY + pad;
    if (x + w > window.innerWidth - 10) x = Math.max(10, ev.clientX - w - pad);
    if (y + h > window.innerHeight - 10) y = Math.max(10, ev.clientY - h - pad);
    tooltip.style.left = x + "px";
    tooltip.style.top = y + "px";
  }}
  function hideTip() {{
    tooltip.style.display = "none";
  }}

  function setupCanvas(canvas) {{
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(260, Math.round(rect.width || 640));
    const h = Math.max(160, Math.round(rect.height || 240));
    const dpr = Math.max(1, Math.min(2.5, window.devicePixelRatio || 1));
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {{
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }}
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return {{ ctx, w, h }};
  }}

  // ---------------- 1. 90-day Sparkline ----------------
  const sparkCanvas = document.getElementById("spark-canvas");
  let showSR = true;
  let showSMA = true;
  let sparkHoverIdx = -1;

  function drawSpark() {{
    if (!sparkCanvas || !DATA.spark || DATA.spark.length < 2) return;
    const {{ ctx, w, h }} = setupCanvas(sparkCanvas);
    const c = palette();
    const pts = DATA.spark;
    const lv = DATA.levels || {{}};
    const pad = {{ l: 64, r: 22, t: 18, b: 30 }};
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    const vals = pts.map((p) => p.close);
    if (showSR) {{
      if (typeof lv.s1 === "number") vals.push(lv.s1);
      if (typeof lv.r1 === "number") vals.push(lv.r1);
    }}
    let minV = Math.min.apply(null, vals);
    let maxV = Math.max.apply(null, vals);
    const margin = Math.max(0.5, (maxV - minV) * 0.08);
    minV -= margin;
    maxV += margin;
    const span = maxV - minV || 1;
    const xOf = (i) => pad.l + (i / (pts.length - 1)) * pw;
    const yOf = (v) => pad.t + (1 - (v - minV) / span) * ph;

    // Gridlines + Y ticks
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {{
      const v = minV + (span * i) / 4;
      const y = yOf(v);
      ctx.strokeStyle = c.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(w - pad.r, y);
      ctx.stroke();
      ctx.fillStyle = c.muted;
      ctx.fillText(fmtInr(v, v >= 1000 ? 0 : 1), pad.l - 8, y);
    }}

    // X date ticks
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const step = Math.max(1, Math.floor((pts.length - 1) / 4));
    for (let i = 0; i < pts.length - Math.ceil(step * 0.6); i += step) {{
      ctx.fillStyle = c.muted;
      ctx.fillText((pts[i].date || "").slice(5, 10) || String(i + 1), xOf(i), h - pad.b + 8);
    }}
    ctx.fillStyle = c.muted;
    ctx.fillText((pts[pts.length - 1].date || "").slice(5, 10), xOf(pts.length - 1), h - pad.b + 8);

    // Optional S1/R1 dashed lines
    if (showSR) {{
      const lines = [
        [lv.s1, c.up, "Floor " + fmtInr(lv.s1, 2)],
        [lv.r1, c.down, "Ceiling " + fmtInr(lv.r1, 2)],
      ];
      lines.forEach(([val, color, lbl]) => {{
        if (typeof val !== "number") return;
        const y = yOf(val);
        ctx.save();
        ctx.setLineDash([5, 4]);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        ctx.moveTo(pad.l, y);
        ctx.lineTo(w - pad.r, y);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = color;
        ctx.textAlign = "left";
        ctx.textBaseline = "bottom";
        ctx.fillText(lbl, pad.l + 4, Math.max(pad.t + 12, y - 3));
      }});
    }}

    // Optional SMA20/SMA50 reference lines
    if (showSMA) {{
      const smas = [
        [lv.sma20, c.accent2, "20D Avg"],
        [lv.sma50, c.warn, "50D Avg"],
      ];
      smas.forEach(([val, color, lbl]) => {{
        if (typeof val !== "number" || val < minV || val > maxV) return;
        const y = yOf(val);
        ctx.save();
        ctx.setLineDash([2, 3]);
        ctx.strokeStyle = color;
        ctx.globalAlpha = 0.85;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(pad.l, y);
        ctx.lineTo(w - pad.r, y);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = color;
        ctx.textAlign = "right";
        ctx.textBaseline = "bottom";
        ctx.fillText(lbl, w - pad.r - 4, Math.max(pad.t + 12, y - 2));
      }});
    }}

    // Price area fill + line
    const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + ph);
    grad.addColorStop(0, c.dark ? "rgba(45,212,191,0.22)" : "rgba(15,118,110,0.18)");
    grad.addColorStop(1, "rgba(15,118,110,0.0)");
    ctx.beginPath();
    pts.forEach((p, i) => {{
      const x = xOf(i);
      const y = yOf(p.close);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }});
    ctx.lineTo(xOf(pts.length - 1), pad.t + ph);
    ctx.lineTo(xOf(0), pad.t + ph);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.beginPath();
    pts.forEach((p, i) => {{
      const x = xOf(i);
      const y = yOf(p.close);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }});
    ctx.strokeStyle = c.accent;
    ctx.lineWidth = 2.2;
    ctx.stroke();

    // Last point callout
    const last = pts[pts.length - 1];
    ctx.fillStyle = c.accent2;
    ctx.beginPath();
    ctx.arc(xOf(pts.length - 1), yOf(last.close), 4.5, 0, Math.PI * 2);
    ctx.fill();

    // Hover crosshair
    if (sparkHoverIdx >= 0 && sparkHoverIdx < pts.length) {{
      const p = pts[sparkHoverIdx];
      const hx = xOf(sparkHoverIdx);
      const hy = yOf(p.close);
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = c.muted;
      ctx.beginPath();
      ctx.moveTo(hx, pad.t);
      ctx.lineTo(hx, pad.t + ph);
      ctx.stroke();
      ctx.restore();
      ctx.fillStyle = c.ink;
      ctx.beginPath();
      ctx.arc(hx, hy, 5, 0, Math.PI * 2);
      ctx.fill();
    }}
  }}

  if (sparkCanvas) {{
    sparkCanvas.addEventListener("mousemove", (ev) => {{
      const rect = sparkCanvas.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      const pw = Math.max(1, rect.width - 86);
      const rel = Math.max(0, Math.min(1, (x - 64) / pw));
      const idx = Math.round(rel * (DATA.spark.length - 1));
      sparkHoverIdx = idx;
      drawSpark();
      const pt = DATA.spark[idx];
      const first = DATA.spark[0].close || 1;
      const chg = ((pt.close / first) - 1) * 100;
      showTip(ev, (pt.date || "Bar " + (idx + 1)), [
        "Close: " + fmtInr(pt.close, 2),
        "Since start of chart: " + fmtPct(chg, 1, true),
      ], "Completed daily closing price");
    }});
    sparkCanvas.addEventListener("mouseleave", () => {{
      sparkHoverIdx = -1;
      drawSpark();
      hideTip();
    }});
    const srBtn = document.getElementById("toggle-sr-lines");
    const smaBtn = document.getElementById("toggle-sma-lines");
    if (srBtn) srBtn.addEventListener("click", () => {{
      showSR = !showSR;
      srBtn.classList.toggle("active", showSR);
      srBtn.setAttribute("aria-pressed", String(showSR));
      drawSpark();
    }});
    if (smaBtn) smaBtn.addEventListener("click", () => {{
      showSMA = !showSMA;
      smaBtn.classList.toggle("active", showSMA);
      smaBtn.setAttribute("aria-pressed", String(showSMA));
      drawSpark();
    }});
  }}

  // ---------------- 2. Stress Bar Chart ----------------
  const stressCanvas = document.getElementById("stress-canvas");
  let stressFilter = "all";
  let stressHits = [];
  let stressHover = -1;
  const posSlider = document.getElementById("pos-slider");
  const wtSlider = document.getElementById("wt-slider");

  function stressState() {{
    const s = DATA.stress;
    const basePos = s ? s.position_value_inr : 100000;
    const pos = posSlider ? Number(posSlider.value) : basePos;
    const wt = wtSlider ? Number(wtSlider.value) : 50;
    const total = pos / Math.max(0.05, wt / 100);
    const cash = Math.max(0, total - pos);
    const rows = (s ? s.scenarios : []).filter((r) => {{
      if (stressFilter === "all") return true;
      if (stressFilter === "drops") return r.shock_pct < 0;
      if (stressFilter === "history") return r.category === "historical";
      if (stressFilter === "upside") return r.shock_pct > 0 || r.category === "upside";
      return true;
    }});
    return {{ pos, wt, total, cash, basePos, rows }};
  }}

  function updateStressKpis(st) {{
    const elPosVal = document.getElementById("pos-val");
    const elWtVal = document.getElementById("wt-val");
    const mkPos = document.getElementById("mk-pos");
    const mkCash = document.getElementById("mk-cash");
    const mkTot = document.getElementById("mk-total");
    const mkExit = document.getElementById("mk-exit");
    if (elPosVal) elPosVal.textContent = fmtInr(st.pos, 0);
    if (elWtVal) elWtVal.textContent = st.wt + "%";
    if (mkPos) mkPos.textContent = fmtInr(st.pos, 0);
    if (mkCash) mkCash.textContent = fmtInr(st.cash, 0);
    if (mkTot) mkTot.textContent = fmtInr(st.total, 0);
    if (mkExit && DATA.stress) {{
      const scale = st.basePos > 0 ? st.pos / st.basePos : 1;
      const m = typeof DATA.stress.exit_days_median === "number" ? (DATA.stress.exit_days_median * scale).toFixed(2) + "d" : "—";
      const ws = typeof DATA.stress.exit_days_worst_turnover === "number" ? (DATA.stress.exit_days_worst_turnover * scale).toFixed(2) + "d" : "—";
      mkExit.textContent = m + " / " + ws;
    }}
  }}

  function drawStress() {{
    if (!stressCanvas || !DATA.stress) return;
    const st = stressState();
    updateStressKpis(st);
    const rows = st.rows;
    const box = stressCanvas.parentElement;
    const wantedH = Math.max(220, rows.length * 32 + 54);
    if (box) box.style.height = wantedH + "px";

    const {{ ctx, w, h }} = setupCanvas(stressCanvas);
    const c = palette();
    const labelW = Math.min(230, Math.max(120, Math.round(w * 0.34)));
    const pad = {{ l: labelW, r: 126, t: 18, b: 30 }};
    const pw = Math.max(80, w - pad.l - pad.r);
    const ph = h - pad.t - pad.b;

    if (!rows.length) {{
      ctx.fillStyle = c.muted;
      ctx.font = "13px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No scenarios match this filter.", w / 2, h / 2);
      stressHits = [];
      return;
    }}

    const pnls = rows.map((r) => st.pos * (r.shock_pct / 100));
    const minP = Math.min(0, Math.min.apply(null, pnls));
    const maxP = Math.max(0, Math.max.apply(null, pnls));
    const absSpan = Math.max(1, (maxP - minP) * 1.1);
    const lo = minP < 0 ? minP * 1.08 : 0;
    const hi = maxP > 0 ? maxP * 1.08 : 0;
    const span = (hi - lo) || absSpan;
    const xOf = (v) => pad.l + ((v - lo) / span) * pw;
    const zeroX = xOf(0);

    // Axis ticks
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let i = 0; i <= 4; i++) {{
      const v = lo + (span * i) / 4;
      const x = xOf(v);
      ctx.strokeStyle = c.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, pad.t + ph);
      ctx.stroke();
      ctx.fillStyle = c.muted;
      ctx.fillText(fmtInr(v, 0), x, pad.t + ph + 8);
    }}

    // Zero line
    ctx.strokeStyle = c.ink;
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(zeroX, pad.t);
    ctx.lineTo(zeroX, pad.t + ph);
    ctx.stroke();

    const rowH = ph / rows.length;
    const barH = Math.max(12, Math.min(22, rowH - 8));
    stressHits = [];

    rows.forEach((r, idx) => {{
      const pnl = pnls[idx];
      const yMid = pad.t + idx * rowH + rowH / 2;
      const yTop = yMid - barH / 2;
      const xVal = xOf(pnl);
      const bx = Math.min(zeroX, xVal);
      const bw = Math.max(2, Math.abs(xVal - zeroX));

      if (idx === stressHover) {{
        ctx.fillStyle = c.dark ? "rgba(255,255,255,0.06)" : "rgba(15,31,48,0.05)";
        ctx.fillRect(4, pad.t + idx * rowH, w - 8, rowH);
      }}

      // Plain-English label truncated safely
      ctx.fillStyle = c.ink;
      ctx.font = "12px system-ui, sans-serif";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      const maxChars = Math.floor((labelW - 16) / 6.7);
      const shortLbl = r.label.length > maxChars ? r.label.slice(0, Math.max(8, maxChars - 1)) + "…" : r.label;
      ctx.fillText(shortLbl, pad.l - 10, yMid);

      ctx.fillStyle = pnl >= 0 ? c.up : c.down;
      ctx.fillRect(bx, yTop, bw, barH);

      // Value text outside bar
      ctx.font = "11px system-ui, sans-serif";
      ctx.fillStyle = pnl >= 0 ? c.up : c.down;
      ctx.textAlign = "left";
      ctx.fillText(fmtInr(pnl, 0) + " (" + fmtPct(r.shock_pct, 0, true) + ")", pad.l + pw + 8, yMid);

      stressHits.push({{
        y0: pad.t + idx * rowH,
        y1: pad.t + (idx + 1) * rowH,
        row: r,
        pnl,
        impactPct: st.total > 0 ? (pnl / st.total) * 100 : 0,
        after: st.total + pnl,
      }});
    }});
  }}

  function setStressFilter(next) {{
    if (!stressCanvas) return;
    const valid = {{ all: true, drops: true, history: true, upside: true }};
    if (!valid[next]) return;
    stressFilter = next;
    document.querySelectorAll("[data-stress-filter]").forEach((b) => {{
      const isMatch = (b.getAttribute("data-stress-filter") || "all") === stressFilter;
      b.classList.toggle("active", isMatch);
    }});
    drawStress();
  }}

  if (stressCanvas) {{
    document.querySelectorAll("[data-stress-filter]").forEach((btn) => {{
      btn.addEventListener("click", () => {{
        setStressFilter(btn.getAttribute("data-stress-filter") || "all");
      }});
    }});
    if (posSlider) posSlider.addEventListener("input", drawStress);
    if (wtSlider) wtSlider.addEventListener("input", drawStress);
    stressCanvas.addEventListener("mousemove", (ev) => {{
      const rect = stressCanvas.getBoundingClientRect();
      const y = ev.clientY - rect.top;
      let hitIdx = -1;
      for (let i = 0; i < stressHits.length; i++) {{
        if (y >= stressHits[i].y0 && y <= stressHits[i].y1) {{ hitIdx = i; break; }}
      }}
      stressHover = hitIdx;
      drawStress();
      if (hitIdx >= 0) {{
        const h = stressHits[hitIdx];
        showTip(ev, h.row.label, [
          "Stock move: " + fmtPct(h.row.shock_pct, 1, true),
          "Estimated P&L: " + fmtInr(h.pnl, 0),
          "Total portfolio impact: " + fmtPct(h.impactPct, 1, true),
          "Portfolio after: " + fmtInr(h.after, 0),
        ], "Category: " + h.row.category + " · Cash held flat");
      }} else {{
        hideTip();
      }}
    }});
    stressCanvas.addEventListener("mouseleave", () => {{
      stressHover = -1;
      drawStress();
      hideTip();
    }});
  }}

  // ---------------- 3. Monte Carlo Histogram ----------------
  const mcCanvas = document.getElementById("mc-canvas");
  let showGauss = true;
  let showFat = true;
  let mcHoverBin = -1;

  function drawMc() {{
    if (!mcCanvas || !DATA.mc || !DATA.mc.histogram) return;
    const mc = DATA.mc;
    const edges = mc.histogram.bin_edges_ratio;
    const gc = mc.histogram.gaussian_counts;
    const fc = mc.histogram.fat_tail_counts;
    const bins = gc.length;
    const totG = gc.reduce((a, b) => a + b, 0) || 1;
    const totF = fc.reduce((a, b) => a + b, 0) || 1;

    const {{ ctx, w, h }} = setupCanvas(mcCanvas);
    const c = palette();
    const pad = {{ l: 54, r: 22, t: 32, b: 44 }};
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    let maxPct = 1;
    for (let i = 0; i < bins; i++) {{
      if (showGauss) maxPct = Math.max(maxPct, (gc[i] / totG) * 100);
      if (showFat) maxPct = Math.max(maxPct, (fc[i] / totF) * 100);
    }}
    maxPct *= 1.15;

    const minR = edges[0];
    const maxR = edges[edges.length - 1];
    const rSpan = maxR - minR || 1;
    const xOfRatio = (r) => pad.l + ((r - minR) / rSpan) * pw;
    const yOfPct = (p) => pad.t + (1 - p / maxPct) * ph;

    // Gridlines + Y labels
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {{
      const p = (maxPct * i) / 4;
      const y = yOfPct(p);
      ctx.strokeStyle = c.grid;
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(w - pad.r, y);
      ctx.stroke();
      ctx.fillStyle = c.muted;
      ctx.fillText(p.toFixed(0) + "%", pad.l - 8, y);
    }}

    const binW = pw / bins;
    for (let i = 0; i < bins; i++) {{
      const bx = pad.l + i * binW;
      if (i === mcHoverBin) {{
        ctx.fillStyle = c.dark ? "rgba(255,255,255,0.08)" : "rgba(15,31,48,0.06)";
        ctx.fillRect(bx, pad.t, binW, ph);
      }}
      if (showGauss) {{
        const gp = (gc[i] / totG) * 100;
        const gy = yOfPct(gp);
        ctx.fillStyle = c.dark ? "rgba(96,165,250,0.45)" : "rgba(37,99,235,0.38)";
        ctx.strokeStyle = c.gauss;
        ctx.lineWidth = 1;
        ctx.fillRect(bx + 1, gy, Math.max(1, binW - 2), pad.t + ph - gy);
        ctx.strokeRect(bx + 1, gy, Math.max(1, binW - 2), pad.t + ph - gy);
      }}
      if (showFat) {{
        const fp = (fc[i] / totF) * 100;
        const fy = yOfPct(fp);
        ctx.fillStyle = c.dark ? "rgba(251,191,36,0.45)" : "rgba(217,119,6,0.38)";
        ctx.strokeStyle = c.fat;
        ctx.lineWidth = 1.1;
        ctx.fillRect(bx + 2, fy, Math.max(1, binW - 4), pad.t + ph - fy);
        ctx.strokeRect(bx + 2, fy, Math.max(1, binW - 4), pad.t + ph - fy);
      }}
    }}

    // X axis ticks
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.fillStyle = c.muted;
    for (let i = 0; i < edges.length; i += Math.max(1, Math.floor(bins / 6))) {{
      const r = edges[i];
      ctx.fillText(Math.round((r - 1) * 100) + "%", xOfRatio(r), pad.t + ph + 8);
    }}
    ctx.fillText("1-year simulated return (% vs starting value)", pad.l + pw / 2, pad.t + ph + 24);

    // Callout lines: Start (1.0x) and Crash-Aware worst 1-in-20 (VaR 95%)
    const markers = [
      [1.0, c.ink, "Start"],
    ];
    const ftVar95 = mc.fat_tail_jump && typeof mc.fat_tail_jump.var95_loss === "number"
      ? (mc.position_value_inr - mc.fat_tail_jump.var95_loss) / mc.position_value_inr
      : null;
    if (ftVar95 !== null && ftVar95 >= minR && ftVar95 <= maxR && showFat) {{
      markers.push([ftVar95, c.down, "Worst 1-in-20"]);
    }}
    markers.forEach(([ratio, color, text]) => {{
      const mx = xOfRatio(ratio);
      ctx.save();
      ctx.setLineDash([4, 3]);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(mx, pad.t - 6);
      ctx.lineTo(mx, pad.t + ph);
      ctx.stroke();
      ctx.restore();
      ctx.fillStyle = color;
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      ctx.font = "11px system-ui, sans-serif";
      ctx.fillText(text, Math.max(pad.l + 30, Math.min(w - pad.r - 36, mx)), pad.t - 8);
    }});
  }}

  if (mcCanvas && DATA.mc && DATA.mc.histogram) {{
    const gBtn = document.getElementById("toggle-gauss");
    const fBtn = document.getElementById("toggle-fat");
    if (gBtn) gBtn.addEventListener("click", () => {{
      showGauss = !showGauss;
      gBtn.classList.toggle("active", showGauss);
      gBtn.setAttribute("aria-pressed", String(showGauss));
      drawMc();
    }});
    if (fBtn) fBtn.addEventListener("click", () => {{
      showFat = !showFat;
      fBtn.classList.toggle("active", showFat);
      fBtn.setAttribute("aria-pressed", String(showFat));
      drawMc();
    }});
    mcCanvas.addEventListener("mousemove", (ev) => {{
      const rect = mcCanvas.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      const pw = Math.max(1, rect.width - 76);
      const edges = DATA.mc.histogram.bin_edges_ratio;
      const gc = DATA.mc.histogram.gaussian_counts;
      const fc = DATA.mc.histogram.fat_tail_counts;
      const bins = gc.length;
      const idx = Math.floor(((x - 54) / pw) * bins);
      if (idx >= 0 && idx < bins) {{
        mcHoverBin = idx;
        drawMc();
        const r0 = (edges[idx] - 1) * 100;
        const r1 = (edges[idx + 1] - 1) * 100;
        const totG = gc.reduce((a, b) => a + b, 0) || 1;
        const totF = fc.reduce((a, b) => a + b, 0) || 1;
        const v0 = DATA.mc.position_value_inr * edges[idx];
        const v1 = DATA.mc.position_value_inr * edges[idx + 1];
        showTip(ev, fmtPct(r0, 0, true) + " to " + fmtPct(r1, 0, true), [
          "Ending value: " + fmtInr(v0, 0) + " – " + fmtInr(v1, 0),
          "Normal-Market: " + ((gc[idx] / totG) * 100).toFixed(1) + "% (" + gc[idx] + " paths)",
          "Crash-Aware: " + ((fc[idx] / totF) * 100).toFixed(1) + "% (" + fc[idx] + " paths)",
        ], "Simulated distribution — not a prediction");
      }} else {{
        mcHoverBin = -1;
        drawMc();
        hideTip();
      }}
    }});
    mcCanvas.addEventListener("mouseleave", () => {{
      mcHoverBin = -1;
      drawMc();
      hideTip();
    }});
  }}

  // ---------------- 4. Response Speed Breakdown ----------------
  const speedCanvas = document.getElementById("speed-canvas");
  const STAGE_LABELS = {{
    ohlcv_ms: "Price History Fetch (parallel)",
    quote_ms: "Latest Quote Check (parallel)",
    news_ms: "Public News Fetch (parallel)",
    regime_ms: "Market Mood Snapshot (parallel)",
    filings_ms: "Filings Risk Scan (parallel)",
    quant_ms: "Math, Levels & Stress (Rust/Py)",
    judge_ms: "Safety Gate Check (Judge)",
    total_ms: "Total Wall-Clock Speed",
  }};
  let speedHits = [];
  let speedHover = -1;

  function drawSpeed() {{
    if (!speedCanvas) return;
    const raw = DATA.timings_ms || {{}};
    const entries = Object.keys(raw)
      .filter((k) => typeof raw[k] === "number" && Number.isFinite(raw[k]) && raw[k] >= 0)
      .map((k) => ({{ key: k, ms: raw[k], label: STAGE_LABELS[k] || k }}));
    entries.sort((a, b) => (a.key === "total_ms" ? -1 : b.key === "total_ms" ? 1 : b.ms - a.ms));

    const box = speedCanvas.parentElement;
    if (box) box.style.height = Math.max(170, entries.length * 28 + 48) + "px";

    const {{ ctx, w, h }} = setupCanvas(speedCanvas);
    const c = palette();
    if (!entries.length) {{
      ctx.fillStyle = c.muted;
      ctx.font = "13px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No stage timing metrics recorded in this snapshot.", w / 2, h / 2);
      speedHits = [];
      return;
    }}

    const labelW = Math.min(240, Math.max(125, Math.round(w * 0.36)));
    const pad = {{ l: labelW, r: 78, t: 16, b: 28 }};
    const pw = Math.max(80, w - pad.l - pad.r);
    const ph = h - pad.t - pad.b;
    const maxMs = Math.max(1, Math.max.apply(null, entries.map((e) => e.ms)) * 1.12);
    const xOf = (v) => pad.l + (v / maxMs) * pw;

    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let i = 0; i <= 4; i++) {{
      const v = (maxMs * i) / 4;
      const x = xOf(v);
      ctx.strokeStyle = c.grid;
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, pad.t + ph);
      ctx.stroke();
      ctx.fillStyle = c.muted;
      ctx.fillText(Math.round(v) + " ms", x, pad.t + ph + 7);
    }}

    const rowH = ph / entries.length;
    const barH = Math.max(10, Math.min(18, rowH - 8));
    speedHits = [];
    entries.forEach((e, idx) => {{
      const yMid = pad.t + idx * rowH + rowH / 2;
      const bw = Math.max(2, (e.ms / maxMs) * pw);
      if (idx === speedHover) {{
        ctx.fillStyle = c.dark ? "rgba(255,255,255,0.06)" : "rgba(15,31,48,0.05)";
        ctx.fillRect(4, pad.t + idx * rowH, w - 8, rowH);
      }}
      ctx.fillStyle = c.ink;
      ctx.font = "12px system-ui, sans-serif";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      const maxChars = Math.floor((labelW - 14) / 6.7);
      const shortLbl = e.label.length > maxChars ? e.label.slice(0, Math.max(8, maxChars - 1)) + "…" : e.label;
      ctx.fillText(shortLbl, pad.l - 10, yMid);

      const isTotal = e.key === "total_ms";
      const isCompute = e.key === "quant_ms" || e.key === "judge_ms";
      ctx.fillStyle = isTotal ? c.accent : (isCompute ? c.up : c.accent2);
      ctx.fillRect(pad.l, yMid - barH / 2, bw, barH);

      ctx.fillStyle = c.ink;
      ctx.font = "11px system-ui, sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(e.ms < 10 ? e.ms.toFixed(1) + " ms" : Math.round(e.ms) + " ms", pad.l + bw + 8, yMid);

      speedHits.push({{ y0: pad.t + idx * rowH, y1: pad.t + (idx + 1) * rowH, entry: e }});
    }});
  }}

  if (speedCanvas) {{
    speedCanvas.addEventListener("mousemove", (ev) => {{
      const rect = speedCanvas.getBoundingClientRect();
      const y = ev.clientY - rect.top;
      let hitIdx = -1;
      for (let i = 0; i < speedHits.length; i++) {{
        if (y >= speedHits[i].y0 && y <= speedHits[i].y1) {{ hitIdx = i; break; }}
      }}
      speedHover = hitIdx;
      drawSpeed();
      if (hitIdx >= 0) {{
        const e = speedHits[hitIdx].entry;
        showTip(ev, e.label, ["Stage key: " + e.key, "Elapsed: " + e.ms.toFixed(2) + " ms"],
          "Parallel fetch stages overlap, so total wall-clock speed is lower than the sum.");
      }} else {{
        hideTip();
      }}
    }});
    speedCanvas.addEventListener("mouseleave", () => {{
      speedHover = -1;
      drawSpeed();
      hideTip();
    }});
  }}

  // ---------------- 5. Trade-Plan / What-If Calculator ----------------
  const INDIAN_FEES = {{
    brokerage: 0,
    stt: 0.001,
    exchange: 0.00003,
    sebi: 0.000001,
    stamp: 0.00015,
    gst: 0.18,
    dp: 15.93,
  }};
  const calcBudget = document.getElementById("calc-budget");
  const calcBudgetSlider = document.getElementById("calc-budget-slider");
  const calcEntry = document.getElementById("calc-entry");
  const calcFloor = document.getElementById("calc-floor");
  const calcTarget = document.getElementById("calc-target");
  const calcReset = document.getElementById("calc-reset");

  function setText(id, text) {{
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }}

  function readPos(el) {{
    if (!el) return null;
    const v = Number(el.value);
    return (typeof v === "number" && Number.isFinite(v) && v > 0) ? v : null;
  }}

  function calcSideFees(qty, price, isBuy) {{
    if (!Number.isFinite(qty) || qty <= 0 || !Number.isFinite(price) || price <= 0) {{
      return {{ brokerage: 0, stt: 0, stamp: 0, exch: 0, sebi: 0, gst: 0, dp: 0, total: 0 }};
    }}
    const val = qty * price;
    const brokerage = val * INDIAN_FEES.brokerage;
    const exch = val * INDIAN_FEES.exchange;
    const sebi = val * INDIAN_FEES.sebi;
    const gst = (brokerage + exch + sebi) * INDIAN_FEES.gst;
    const stt = val * INDIAN_FEES.stt;
    const stamp = isBuy ? (val * INDIAN_FEES.stamp) : 0;
    const dp = isBuy ? 0 : INDIAN_FEES.dp;
    const total = brokerage + exch + sebi + gst + stt + stamp + dp;
    return {{ brokerage, stt, stamp, exch, sebi, gst, dp, total }};
  }}

  function updateCalc() {{
    if (!calcBudget || !calcEntry || !calcFloor || !calcTarget) return;
    const budget = readPos(calcBudget);
    const entry = readPos(calcEntry);
    const floor = readPos(calcFloor);
    const target = readPos(calcTarget);
    const warnEl = document.getElementById("calc-warning");
    const lossBar = document.getElementById("calc-rr-bar-loss");
    const gainBar = document.getElementById("calc-rr-bar-gain");

    if (entry !== null && floor !== null) {{
      const fp = ((floor / entry) - 1) * 100;
      setText("calc-floor-pct", fmtPct(fp, 1, true) + " vs entry");
    }}
    if (entry !== null && target !== null) {{
      const tp = ((target / entry) - 1) * 100;
      setText("calc-target-pct", fmtPct(tp, 1, true) + " vs entry");
    }}

    const setBadge = (tone, msg) => {{
      if (!warnEl) return;
      warnEl.className = "pill " + tone + " calc-badge";
      warnEl.textContent = msg;
    }};

    if (budget === null || entry === null || floor === null || target === null) {{
      ["calc-shares", "calc-cost", "calc-fees", "calc-loss", "calc-gain", "calc-rr"].forEach((id) => setText(id, "—"));
      setBadge("danger", "Enter positive ₹ values for Budget, Entry, Safety Stop, and Target.");
      return;
    }}

    if (floor >= entry || target <= entry) {{
      ["calc-shares", "calc-cost", "calc-fees", "calc-loss", "calc-gain", "calc-rr"].forEach((id) => setText(id, "—"));
      setText("calc-shares-sub", "Fix stop/target order");
      setText("calc-rr-sub", "Stop < Entry < Target required");
      if (lossBar) lossBar.style.width = "50%";
      if (gainBar) gainBar.style.width = "50%";
      setBadge("danger", "Check levels: Safety Stop must be below Entry and Target must be above Entry.");
      return;
    }}

    let shares = Math.floor(budget / entry);
    while (shares > 0 && (shares * entry + calcSideFees(shares, entry, true).total) > budget) {{
      shares -= 1;
    }}

    const actualCost = shares * entry;
    const buyF = calcSideFees(shares, entry, true);
    const sellAtEntry = calcSideFees(shares, entry, false);
    const sellAtFloor = calcSideFees(shares, floor, false);
    const sellAtTarget = calcSideFees(shares, target, false);
    const rtFees = buyF.total + sellAtEntry.total;
    const cashLeft = Math.max(0, budget - actualCost - buyF.total);

    setText("calc-shares", shares.toLocaleString("en-IN"));
    setText("calc-shares-sub", shares > 0 ? "Fits budget incl. buy fees" : "Budget below 1 share + fees");
    setText("calc-cost", fmtInr(actualCost, 2));
    setText("calc-cash-left", "Leftover cash: " + fmtInr(cashLeft, 2));
    setText("calc-fees", shares > 0 ? fmtInr(rtFees, 2) : "₹0.00");
    setText("calc-fees-breakdown", shares > 0
      ? ("Buy " + fmtInr(buyF.total, 2) + " · Sell " + fmtInr(sellAtEntry.total, 2) + " (incl. ₹15.93 DP)")
      : "No shares sized");

    setText("fee-brok", fmtInr(buyF.brokerage + sellAtEntry.brokerage, 2));
    setText("fee-stt", fmtInr(buyF.stt + sellAtEntry.stt, 2));
    setText("fee-stamp", fmtInr(buyF.stamp, 2));
    setText("fee-exch", fmtInr(buyF.exch + buyF.sebi + sellAtEntry.exch + sellAtEntry.sebi, 2));
    setText("fee-gst", fmtInr(buyF.gst + sellAtEntry.gst, 2));
    setText("fee-dp", shares > 0 ? fmtInr(INDIAN_FEES.dp, 2) : "₹0.00");

    if (shares === 0) {{
      setText("calc-loss", "₹0.00 (0.0%)");
      setText("calc-gain", "₹0.00 (0.0%)");
      setText("calc-loss-sub", "Needs at least 1 share");
      setText("calc-gain-sub", "Needs at least 1 share");
      setText("calc-rr", "—");
      setText("calc-rr-sub", "Price R:R: " + ((target - entry) / (entry - floor)).toFixed(2) + "×");
      if (lossBar) lossBar.style.width = "50%";
      if (gainBar) gainBar.style.width = "50%";
      setBadge("warn", "Budget is too small to buy 1 whole share plus buy-side Indian charges.");
      return;
    }}

    const grossLoss = (entry - floor) * shares;
    const grossGain = (target - entry) * shares;
    const netLoss = grossLoss + buyF.total + sellAtFloor.total;
    const netGain = grossGain - buyF.total - sellAtTarget.total;
    const lossPct = actualCost > 0 ? (netLoss / actualCost) * 100 : 0;
    const gainPct = actualCost > 0 ? (netGain / actualCost) * 100 : 0;
    const priceRR = (target - entry) / (entry - floor);
    const netRR = netLoss > 0 ? (netGain / netLoss) : null;

    setText("calc-loss", "-" + fmtInr(netLoss, 0) + " (" + fmtPct(-lossPct, 1, false) + ")");
    setText("calc-loss-sub", "Price drop " + fmtInr(grossLoss, 0) + " + fees " + fmtInr(buyF.total + sellAtFloor.total, 0));
    setText("calc-gain", (netGain >= 0 ? "+" : "") + fmtInr(netGain, 0) + " (" + fmtPct(gainPct, 1, true) + ")");
    setText("calc-gain-sub", "Price gain " + fmtInr(grossGain, 0) + " − fees " + fmtInr(buyF.total + sellAtTarget.total, 0));
    setText("calc-rr", netRR !== null ? (netRR.toFixed(2) + "×") : "—");
    setText("calc-rr-sub", "Price R:R: " + priceRR.toFixed(2) + "× (before fees)");

    if (netGain > 0 && netLoss > 0) {{
      const totalBar = netLoss + netGain;
      const lossW = Math.max(12, Math.min(88, (netLoss / totalBar) * 100));
      if (lossBar) lossBar.style.width = lossW.toFixed(1) + "%";
      if (gainBar) gainBar.style.width = (100 - lossW).toFixed(1) + "%";
      setText("calc-rr-loss-lbl", "Risk -" + fmtInr(netLoss, 0));
      setText("calc-rr-gain-lbl", "Gain +" + fmtInr(netGain, 0));
    }} else {{
      if (lossBar) lossBar.style.width = "88%";
      if (gainBar) gainBar.style.width = "12%";
      setText("calc-rr-loss-lbl", "Risk -" + fmtInr(netLoss, 0));
      setText("calc-rr-gain-lbl", "Net after fees " + fmtInr(netGain, 0));
    }}

    const lv = DATA.levels || {{}};
    let chPct = null;
    if (typeof lv.s1 === "number" && typeof lv.r1 === "number" && lv.r1 > lv.s1) {{
      chPct = ((entry - lv.s1) / (lv.r1 - lv.s1)) * 100;
    }}
    const nearCeiling = (chPct !== null && chPct >= 80) ||
      (typeof lv.r1 === "number" && lv.r1 > 0 && entry >= lv.r1 * 0.97 && entry <= lv.r1 * 1.01);
    const lowRR = netRR === null || netRR < 1.2;

    const rrLabel = netRR !== null ? netRR.toFixed(2) + "×" : "—";
    if (netGain <= 0) {{
      setBadge("danger", "Estimated buy+sell fees wipe out the entire target profit — widen Target or adjust size.");
    }} else if (lowRR && nearCeiling) {{
      setBadge("danger", "Caution: R:R is below 1.2× (" + rrLabel + ") and Entry sits near the 20-day Ceiling (R1).");
    }} else if (lowRR) {{
      setBadge("warn", "Low Gain vs Drop (R:R " + rrLabel + " < 1.20×): consider waiting for a lower Entry or tighter plan.");
    }} else if (nearCeiling) {{
      setBadge("warn", "Entry is near the 20-day Ceiling (R1) — sellers often take profit near this zone.");
    }} else if (rtFees > grossGain * 0.25) {{
      setBadge("warn", "Fees absorb over 25% of price gain — check ₹15.93 DP impact on small positions.");
    }} else {{
      setBadge("good", "Balanced plan: R:R " + rrLabel + " (≥ 1.20×) with headroom below Ceiling — confirm quote with broker.");
    }}
  }}

  if (calcBudget && calcBudgetSlider) {{
    calcBudget.addEventListener("input", () => {{
      const v = readPos(calcBudget);
      if (v !== null) {{
        if (v > Number(calcBudgetSlider.max)) calcBudgetSlider.max = String(Math.ceil(v / 50000) * 50000);
        calcBudgetSlider.value = String(Math.max(Number(calcBudgetSlider.min), Math.round(v)));
      }}
      updateCalc();
    }});
    calcBudgetSlider.addEventListener("input", () => {{
      calcBudget.value = calcBudgetSlider.value;
      updateCalc();
    }});
    document.querySelectorAll(".calc-preset").forEach((btn) => {{
      btn.addEventListener("click", () => {{
        const amt = Number(btn.getAttribute("data-budget"));
        if (Number.isFinite(amt) && amt > 0) {{
          calcBudget.value = String(amt);
          if (amt > Number(calcBudgetSlider.max)) calcBudgetSlider.max = String(amt);
          calcBudgetSlider.value = String(amt);
          updateCalc();
        }}
      }});
    }});
  }}
  [calcEntry, calcFloor, calcTarget].forEach((el) => {{
    if (el) el.addEventListener("input", updateCalc);
  }});
  if (calcReset && DATA.calc_defaults) {{
    calcReset.addEventListener("click", () => {{
      const d = DATA.calc_defaults;
      if (calcBudget) calcBudget.value = String(d.budget);
      if (calcBudgetSlider) calcBudgetSlider.value = String(d.budget);
      if (calcEntry) calcEntry.value = Number(d.entry).toFixed(2);
      if (calcFloor) calcFloor.value = Number(d.floor).toFixed(2);
      if (calcTarget) calcTarget.value = Number(d.target).toFixed(2);
      updateCalc();
    }});
  }}

  // ---------------- 6. Theme Toggle & Safe HTML Snapshot ----------------
  function redrawAll() {{
    drawSpark();
    drawStress();
    drawMc();
    drawSpeed();
  }}

  function toggleTheme() {{
    const next = isDark() ? "light" : "dark";
    root.setAttribute("data-theme", next);
    if (THEME_BTN) THEME_BTN.textContent = next === "dark" ? "Light Mode" : "Dark Mode";
    redrawAll();
  }}

  if (THEME_BTN) {{
    THEME_BTN.addEventListener("click", toggleTheme);
  }}

  const VOID_TAGS = {{ area: 1, base: 1, br: 1, col: 1, hr: 1, input: 1, link: 1, meta: 1, source: 1, wbr: 1 }};
  function escAttr(s) {{
    return String(s).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }}
  function escText(s) {{
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }}
  function serializeNode(node) {{
    if (node.nodeType === 3) {{
      const pTag = node.parentNode && node.parentNode.tagName ? node.parentNode.tagName.toUpperCase() : "";
      if (pTag === "SCRIPT" || pTag === "STYLE") return node.nodeValue || "";
      if (node.parentNode && node.parentNode.id === "save-html-btn") return "Save HTML";
      return escText(node.nodeValue || "");
    }}
    if (node.nodeType === 8) return "";
    if (node.nodeType !== 1) return "";
    const tag = node.tagName.toLowerCase();
    let out = "<" + tag;
    const attrs = node.attributes;
    let hasValue = false;
    for (let i = 0; i < attrs.length; i++) {{
      const a = attrs[i];
      if (tag === "input" && a.name === "value") {{
        out += ' value="' + escAttr(node.value) + '"';
        hasValue = true;
      }} else {{
        out += " " + a.name + '="' + escAttr(a.value) + '"';
      }}
    }}
    if (tag === "input" && !hasValue && node.value !== undefined) {{
      out += ' value="' + escAttr(node.value) + '"';
    }}
    if (VOID_TAGS[tag]) return out + " />";
    out += ">";
    const children = node.childNodes;
    for (let i = 0; i < children.length; i++) {{
      out += serializeNode(children[i]);
    }}
    return out + "</" + tag + ">";
  }}
  function serializeHtmlDoc() {{
    return "<!doctype html>\\n" + serializeNode(document.documentElement);
  }}

  const SAVE_BTN = document.getElementById("save-html-btn");
  if (SAVE_BTN) {{
    SAVE_BTN.addEventListener("click", () => {{
      const rawSym = String(DATA.symbol || "stock").replace(/[^a-zA-Z0-9_-]+/g, "_");
      const dateTag = String(DATA.completed_date || "snapshot").replace(/[^0-9-]+/g, "");
      const fileName = "atlas_" + rawSym.toLowerCase() + "_" + (dateTag || "snapshot") + ".html";
      const blob = new Blob([serializeHtmlDoc()], {{ type: "text/html;charset=utf-8" }});
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.setAttribute("href", url);
      link.setAttribute("download", fileName);
      link.style.display = "none";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      SAVE_BTN.textContent = "Saved .html";
      setTimeout(() => {{ SAVE_BTN.textContent = "Save HTML"; }}, 1800);
    }});
  }}

  // ---------------- 7. Keyboard Shortcuts & Jump-Nav ----------------
  const STRESS_KEYS = {{ "1": "all", "2": "drops", "3": "history", "4": "upside" }};
  document.addEventListener("keydown", (ev) => {{
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const target = ev.target;
    const tag = target && target.tagName ? target.tagName.toUpperCase() : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable)) return;
    if (ev.key === "t" || ev.key === "T") {{
      ev.preventDefault();
      toggleTheme();
      return;
    }}
    if (STRESS_KEYS[ev.key] && stressCanvas) {{
      ev.preventDefault();
      setStressFilter(STRESS_KEYS[ev.key]);
    }}
  }});

  const navLinks = Array.from(document.querySelectorAll(".jump-pill[data-nav-target]"));
  function markNav(id) {{
    navLinks.forEach((lnk) => {{
      lnk.classList.toggle("active", lnk.getAttribute("data-nav-target") === id);
    }});
  }}
  navLinks.forEach((lnk) => {{
    lnk.addEventListener("click", () => {{
      const targetId = lnk.getAttribute("data-nav-target");
      if (targetId) markNav(targetId);
      if (targetId === "sec-word-guide") {{
        const det = document.getElementById("word-guide-details");
        if (det) det.open = true;
      }}
    }});
  }});
  if (typeof IntersectionObserver === "function" && navLinks.length) {{
    const obs = new IntersectionObserver((entries) => {{
      entries.forEach((en) => {{
        if (en.isIntersecting && en.target.id) markNav(en.target.id);
      }});
    }}, {{ rootMargin: "-25% 0px -65% 0px" }});
    navLinks.forEach((lnk) => {{
      const sec = document.getElementById(lnk.getAttribute("data-nav-target") || "");
      if (sec) obs.observe(sec);
    }});
  }}

  let resizeTimer = null;
  window.addEventListener("resize", () => {{
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(redrawAll, 60);
  }});
  updateCalc();
  redrawAll();
}})();
</script>
</body>
</html>
"""


def write_fast_dashboard(report: dict[str, Any], out_path: str | Path) -> Path:
    """Write a live 2D HTML dashboard, rejecting static image/PDF extensions."""
    dest = Path(out_path)
    if dest.suffix.lower() in BLOCKED_SUFFIXES:
        raise ValueError(DISABLED_EXPORT_MSG)
    if dest.suffix.lower() not in {".html", ".htm"}:
        raise ValueError(
            f"Unsupported dashboard extension '{dest.suffix}'. Expected '.html'."
        )
    html_text = render_fast_dashboard(report)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html_text, encoding="utf-8")
    return dest
