"""Self-contained live 2D HTML Stock Research Content Dashboard renderer.

Turns a Stock Research Dossier from ``engine.research_pipeline.run_stock_research()``
into an executive-grade, beginner-learnable, single-file HTML5 + Canvas 2D dashboard.

Security & visual guarantees:
- Pure Python standard library only (zero external pip deps, zero CDN URLs).
- Zero vector-graphic tags, zero raster image tags, zero dynamic HTML injection
  sinks, zero eval, zero PNG/JPG/SVG/PDF/3D export.
- Every untrusted string is escaped with ``html.escape(..., quote=True)``.
- Links are filtered strictly to ``http``/``https`` with
  ``rel="noopener noreferrer nofollow"``.
- Embedded JSON escapes ``</`` as ``<\\/`` plus line/paragraph separators.
- Exact INR figures are preserved in readable text and hover tooltips.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .reader import stock_summary

_FORBIDDEN_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".svg", ".pdf", ".webp", ".gif"})

_SCORECARD_ORDER: tuple[tuple[str, str, str], ...] = (
    ("growth_sales", "Sales & Growth", "Revenue / PAT CAGR & Margin"),
    ("cash_safety", "Real Cash & Safety", "OCF / FCF, Debt, Pledge & Dilution"),
    ("fair_price", "Fair Price vs History/Peers", "P/E, P/B, EV/EBITDA & Peer Gap"),
    ("price_trend", "Price Trend & Position", "20D Channel, SMA & RSI(14)"),
    ("risk_stability", "Smoothness & Risk", "Volatility, Drawdown & Exit Days"),
)

_DEFAULT_DISCLAIMER = (
    "Research only — not investment advice or a trade order. Public quotes and "
    "external filings/news may be delayed or unverified; verify official NSE/BSE "
    "disclosures and broker-verified prices before making any decision. Scenarios "
    "and triggers are not guarantees."
)


def _esc(value: Any) -> str:
    """HTML-escape any value safely (including quotes)."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _safe_url(raw: Any) -> str:
    """Allow only http/https URLs; return empty string for anything else."""
    if not isinstance(raw, str):
        return ""
    candidate = raw.strip()
    if not candidate:
        return ""
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https"):
        return ""
    if not parsed.netloc:
        return ""
    return html.escape(candidate, quote=True)


def _safe_json_for_script(payload: Any) -> str:
    """Serialize payload to strict JSON safe to embed inside a <script> block."""
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _sanitize_for_json(obj: Any) -> Any:
    """Recursively replace NaN/Inf floats with None for strict JSON output."""
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, int):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return {str(k): _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_for_json(v) for v in obj]
    return str(obj)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _indian_group(int_part: str) -> str:
    """Format an unsigned integer string using Indian 3-2-2 grouping."""
    if len(int_part) <= 3:
        return int_part
    tail = int_part[-3:]
    rest = int_part[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + tail


def _fmt_inr(value: Any, *, decimals: int = 2, signed: bool = False) -> str:
    num = _to_float(value)
    if num is None:
        return "—"
    sign = ""
    if num < 0:
        sign = "−"
        num = abs(num)
    elif signed and num > 0:
        sign = "+"
    fixed = f"{num:.{decimals}f}"
    if "." in fixed:
        whole, frac = fixed.split(".", 1)
        return f"{sign}₹{_indian_group(whole)}.{frac}"
    return f"{sign}₹{_indian_group(fixed)}"


def _fmt_pct(value: Any, *, decimals: int = 2, signed: bool = False) -> str:
    num = _to_float(value)
    if num is None:
        return "—"
    sign = ""
    if num < 0:
        sign = "−"
        num = abs(num)
    elif signed and num > 0:
        sign = "+"
    return f"{sign}{num:.{decimals}f}%"


def _fmt_num(value: Any, *, decimals: int = 2) -> str:
    num = _to_float(value)
    if num is None:
        return "—"
    sign = "−" if num < 0 else ""
    return f"{sign}{abs(num):.{decimals}f}"


def _status_class(status: Any) -> str:
    s = str(status or "").strip().lower()
    if s in ("good", "ok", "pass", "approve", "bull", "bullish", "up", "positive", "strong"):
        return "good"
    if s in ("caution", "warn", "warning", "approve_with_warnings", "watch", "neutral_warn", "both"):
        return "caution"
    if s in ("bad", "risk", "block", "blocked", "revise", "danger", "down", "bear", "bearish", "negative", "high"):
        return "bad"
    if s in ("missing", "unavailable", "na", "insufficient", "insufficient_bars"):
        return "missing"
    return "neutral"


def _judge_class(verdict: Any, score: float | None) -> str:
    v = str(verdict or "").strip().upper()
    if v in ("BLOCK", "REVISE"):
        return "bad"
    if v == "APPROVE_WITH_WARNINGS":
        return "caution"
    if v == "APPROVE":
        return "good"
    if score is None:
        return "missing"
    if score >= 75:
        return "good"
    if score >= 50:
        return "caution"
    return "bad"


def _render_chip(text: Any, cls: str = "neutral", title: str = "") -> str:
    title_attr = f' title="{_esc(title)}"' if title else ""
    return f'<span class="pill pill-{_esc(cls)}"{title_attr}>{_esc(text)}</span>'


def _render_header(
    dossier: dict[str, Any],
    report: dict[str, Any],
    brief: dict[str, Any],
    watch: dict[str, Any],
    prov: dict[str, Any],
) -> str:
    symbol = str(dossier.get("symbol") or report.get("symbol") or prov.get("symbol") or "UNKNOWN")
    mode = str(dossier.get("mode") or report.get("mode") or prov.get("mode") or "standard").upper()
    timings = _as_dict(dossier.get("timings_ms"))
    total_ms = _to_float(timings.get("total_ms"))
    speed_label = f"{total_ms:.0f} ms" if total_ms is not None else "n/a"

    completed_close = (
        watch.get("completed_close_inr")
        if watch.get("completed_close_inr") is not None
        else report.get("completed_close")
    )
    live_ref = (
        watch.get("intraday_ref_inr")
        if watch.get("intraday_ref_inr") is not None
        else report.get("live_ref_price")
    )
    observed = prov.get("observed_at") or report.get("as_of_ist") or "Unknown timestamp"
    observed_label = str(observed)
    if observed_label[10:11] == "T" and observed_label.endswith("+05:30"):
        observed_label = observed_label[:19].replace("T", " ") + " IST"
    completed_date = prov.get("completed_date") or report.get("completed_date") or ""
    delayed = bool(prov.get("delayed", report.get("delayed", True)))
    verified = bool(prov.get("verified", report.get("verified", False)))
    provider = str(prov.get("provider") or report.get("provider") or "public source")

    regime = _as_dict(report.get("regime"))
    mood_label = str(regime.get("plain_label") or regime.get("label") or regime.get("mood") or "Mood Unavailable")
    mood_cls = _status_class(
        "good"
        if "bull" in mood_label.lower() and "calm" in mood_label.lower()
        else "bad"
        if any(k in mood_label.lower() for k in ("crash", "bear", "panic", "stress"))
        else "caution"
        if any(k in mood_label.lower() for k in ("chop", "volatile", "mixed", "risk"))
        else "missing"
        if "unavail" in mood_label.lower()
        else "neutral"
    )

    stale = prov.get("stale") or report.get("stale")
    freshness_text = "Outdated price" if stale else "Broker-Verified" if verified and not delayed else "Delayed or unverified"
    freshness_cls = "good" if verified and not delayed and not stale else "caution"

    close_sub = f"Close date: {completed_date}" if completed_date else "Completed daily close"
    live_block = ""
    if _to_float(live_ref) is not None:
        live_block = (
            f'<div class="price-box" title="Indicative delayed/live reference quote — verify in broker app">'
            f'<div class="price-kicker">Indicative price</div>'
            f'<div class="price-value">{_esc(_fmt_inr(live_ref))}</div>'
            f'<div class="price-sub">{_esc(freshness_text)}</div>'
            f"</div>"
        )

    return f"""
<header class="top-header" id="top">
  <div class="header-main">
    <div class="brand-group">
      <div class="eyebrow">ATLAS AI · Research Only · Not Investment Advice</div>
      <div class="title-row">
        <h1 class="symbol-title">{_esc(symbol)}</h1>
        {_render_chip(mood_label, mood_cls, "Overall Market Mood (Market Regime)")}
        {_render_chip(f"{mode} · {speed_label}", "neutral", "Analysis mode and total runtime")}
        {_render_chip(freshness_text, freshness_cls, f"Data source: {provider}")}
      </div>
      <div class="meta-line">
        <span title="{_esc(observed)}">Price checked · <strong>{_esc(observed_label)}</strong></span>
        <span class="dot-sep">·</span>
        <span>Source: <strong>{_esc(provider)}</strong></span>
      </div>
    </div>
    <div class="header-right">
      <div class="price-strip">
        <div class="price-box price-primary" title="Last completed daily closing price">
          <div class="price-kicker">Closing price</div>
          <div class="price-value">{_esc(_fmt_inr(completed_close))}</div>
          <div class="price-sub">{_esc(close_sub)}</div>
        </div>
        {live_block}
      </div>
      <div class="toolbar">
        <button type="button" class="btn" id="btn-save-html" title="Download this self-contained live HTML report">Save HTML</button>
        <button type="button" class="btn" id="btn-theme-toggle" title="Toggle Dark/Light theme (shortcut: T)">Theme: Dark</button>
      </div>
    </div>
  </div>
</header>
"""


def _render_reader(brief: dict[str, Any], report: dict[str, Any]) -> str:
    reading = _as_dict(brief.get("reader")) or stock_summary(report)
    judge = _as_dict(brief.get("judge_summary")) or _as_dict(report.get("judge"))
    verdict = str(judge.get("verdict") or "UNSCORED")
    action = judge.get("final_action") or judge.get("action") or "WAIT FOR DATA"
    status = _render_chip(verdict.replace("_", " ").title(), _judge_class(verdict, None))
    period = reading.get("period")
    checks = "".join(f"<li>{_esc(item)}</li>" for item in _as_list(reading.get("checks")))
    flags = _as_list(judge.get("blockers")) + _as_list(judge.get("warnings"))
    caution = ""
    if flags:
        caution = '<ul class="reader-flags">' + "".join(f"<li>{_esc(flag)}</li>" for flag in flags) + "</ul>"
    return f"""
<section class="card reader" aria-labelledby="summary-title">
  <div class="eyebrow">ATLAS Reader · Stock overview</div>
  <h2 id="summary-title">{_esc(reading.get('headline'))}</h2>
  <p class="close-note">{_esc(reading.get('price'))}</p>
  <div class="reader-grid">
    <div><h3>Business results{(' · ' + _esc(period)) if period else ''}</h3>
      <p>{_esc(reading.get('business'))}</p></div>
    <div><h3>Risk to check</h3><p>{_esc(reading.get('risk'))}</p></div>
    <div><h3>What to do next</h3><ol>{checks}</ol></div>
  </div>
  <div class="review-line">Safety review {status} <strong>{_esc(action)}</strong></div>
  {caution}
</section>
<div class="explore"><h2>Explore the research</h2>
  <button type="button" id="all-details" class="btn">Show all details</button>
</div>
"""


def _chapter(label: str, *sections: str) -> str:
    return f'<details class="chapter"><summary>{_esc(label)}</summary>' + "".join(sections) + "</details>"


def _render_decision_section(
    brief: dict[str, Any],
    report: dict[str, Any],
    watch: dict[str, Any],
) -> str:
    headline = str(brief.get("headline") or f"{report.get('symbol', 'Stock')} — Research Brief")
    judge = _as_dict(brief.get("judge_summary"))
    if not judge:
        judge = _as_dict(report.get("judge"))

    verdict = str(judge.get("verdict") or "UNSCORED")
    score = _to_float(judge.get("score"))
    score_pct = max(0.0, min(100.0, score)) if score is not None else 0.0
    score_label = f"{score:.0f}/100" if score is not None else "n/a"
    action = str(judge.get("final_action") or judge.get("action") or "WAIT FOR DATA")
    conf = _to_float(judge.get("adjusted_confidence_pct"))
    if conf is None:
        raw_conf = _to_float(judge.get("confidence"))
        conf = raw_conf * 100.0 if raw_conf is not None and raw_conf <= 1.0 else raw_conf
    conf_label = f"{conf:.0f}%" if conf is not None else "Not scored"
    plain_verdict = str(
        judge.get("plain_verdict")
        or "Independent safety check summary. Missing evidence lowers readiness rather than guessing."
    )
    rr = _to_float(watch.get("reward_risk"))
    if rr is None:
        rr = _to_float(_as_dict(report.get("quant")).get("reward_risk"))
    rr_label = f"{rr:.2f}×" if rr is not None else "—"

    cls = _judge_class(verdict, score)
    warnings = [str(w) for w in _as_list(judge.get("warnings")) if str(w).strip()]
    blockers = [str(b) for b in _as_list(judge.get("blockers")) if str(b).strip()]

    blocker_html = "".join(_render_chip(f"Blocker: {b}", "bad", "Hard gate blocker") for b in blockers)
    warn_html = "".join(_render_chip(f"Caution: {w}", "caution", "Judge warning") for w in warnings)
    pills_block = ""
    if blocker_html or warn_html:
        pills_block = f'<div class="pill-row">{blocker_html}{warn_html}</div>'

    return f"""
<section class="card" id="decision">
  <div class="section-head">
    <div>
      <h2>Decision Headline &amp; Readiness Check</h2>
      <p class="sub">The score measures the quality of the evidence. It cannot predict the chance of a gain. <span class="tech-tag" title="ATLAS Judge independent decision gate">(JUDGE Gate 0–100)</span></p>
    </div>
    <div class="action-badge pill-{_esc(cls)}" title="Research action label — never an automatic trade order">{_esc(action)}</div>
  </div>
  <div class="headline-callout">{_esc(headline)}</div>
  <div class="decision-grid">
    <div class="meter-panel">
      <div class="meter-top">
        <span class="meter-label">Readiness Score <span class="muted">(JUDGE)</span></span>
        <strong class="meter-val">{_esc(score_label)} · {_esc(verdict)}</strong>
      </div>
      <div class="progress-track" role="progressbar" aria-valuenow="{score_pct:.0f}" aria-valuemin="0" aria-valuemax="100">
        <div class="progress-fill fill-{_esc(cls)}" style="width: {score_pct:.1f}%"></div>
      </div>
      <p class="meter-note">{_esc(plain_verdict)}</p>
    </div>
    <div class="kpi-mini-grid">
      <div class="kpi-mini" title="How confident the system is after subtracting penalties for missing or stale data">
        <div class="kpi-k">Adjusted Confidence</div>
        <div class="kpi-v">{_esc(conf_label)}</div>
        <div class="kpi-t">Calibrated %</div>
      </div>
      <div class="kpi-mini" title="Rupees gained to Price Ceiling (R1) for every ₹1 risked down to Price Floor (S1)">
        <div class="kpi-k">Potential Gain vs Drop</div>
        <div class="kpi-v">{_esc(rr_label)}</div>
        <div class="kpi-t">Reward / Risk (R:R)</div>
      </div>
      <div class="kpi-mini" title="Hard blocks stop action proposals; warnings need review">
        <div class="kpi-k">Warnings / Blockers</div>
        <div class="kpi-v">{len(warnings)} / {len(blockers)}</div>
        <div class="kpi-t">Safety Gates</div>
      </div>
    </div>
  </div>
  {pills_block}
</section>
"""


def _render_bullets(items: list[Any], empty_text: str) -> str:
    cleaned = [str(x).strip() for x in items if str(x).strip()]
    if not cleaned:
        return f'<p class="muted">{_esc(empty_text)}</p>'
    lis = "".join(f"<li>{_esc(item)}</li>" for item in cleaned)
    return f'<ul class="clean-list">{lis}</ul>'


def _render_story_section(brief: dict[str, Any]) -> str:
    inv = _as_dict(brief.get("investor_view"))
    comp = _as_dict(brief.get("company_view"))

    inv_title = str(inv.get("plain_title") or "What Matters Most to You (Investor View)")
    inv_zone = str(inv.get("price_vs_zone") or "Price zone context unavailable in this snapshot.")
    comp_title = str(comp.get("plain_title") or "What the Company Is Trying to Do (Business View)")
    comp_goal = str(comp.get("business_goal") or "No verified management guidance or revenue target supplied.")
    comp_risk = str(comp.get("key_execution_risk") or "Execution risk cannot be fully verified without filings.")

    return f"""
<section class="two-col" id="story">
  <article class="card story-card">
    <div class="section-head compact">
      <div>
        <h2>{_esc(inv_title)}</h2>
        <p class="sub">Your price, upside drivers, ways to lose money &amp; clear waiting rules</p>
      </div>
    </div>
    <p class="lead-note">{_esc(inv_zone)}</p>
    <div class="sub-block">
      <h3>Main Ways This Could Go Up</h3>
      {_render_bullets(_as_list(inv.get("upside_drivers")), "No verified upside drivers supplied yet.")}
    </div>
    <div class="sub-block">
      <h3>Biggest Ways You Could Lose Money</h3>
      {_render_bullets(_as_list(inv.get("main_risks")), "No specific risk bullets supplied — verify filings before assuming safety.")}
    </div>
    <div class="sub-block">
      <h3>When to Wait or Re-Check</h3>
      {_render_bullets(_as_list(inv.get("wait_or_act_conditions")), "Wait for verified filings and live broker quotes before deciding.")}
    </div>
  </article>

  <article class="card story-card">
    <div class="section-head compact">
      <div>
        <h2>{_esc(comp_title)}</h2>
        <p class="sub">Business goals, funding / expansion moves &amp; key execution risk</p>
      </div>
    </div>
    <p class="lead-note">{_esc(comp_goal)}</p>
    <div class="sub-block">
      <h3>Expansion, Fundraising &amp; Corporate Moves</h3>
      {_render_bullets(_as_list(comp.get("expansion_or_funding")), "No verified expansion or funding disclosures supplied.")}
    </div>
    <div class="sub-block">
      <h3>Main Execution Risk</h3>
      <div class="callout-soft">{_esc(comp_risk)}</div>
    </div>
    <div class="sub-block">
      <h3>Company Data Gaps</h3>
      {_render_bullets(_as_list(comp.get("data_gaps")), "No extra company data gaps flagged.")}
    </div>
  </article>
</section>
"""


def _render_scorecard_section(brief: dict[str, Any]) -> str:
    sc = _as_dict(brief.get("scorecard"))
    rows_html: list[str] = []
    for key, fallback_label, fallback_tech in _SCORECARD_ORDER:
        item = _as_dict(sc.get(key))
        label = str(item.get("label") or fallback_label)
        tech = str(item.get("tech_term") or fallback_tech)
        score = _to_float(item.get("score"))
        status = str(item.get("status") or ("missing" if score is None else "neutral")).lower()
        reason = str(item.get("plain_reason") or "Data not supplied in this run.")
        evidence = [str(e) for e in _as_list(item.get("evidence")) if str(e).strip()]

        is_missing = status == "missing" or score is None
        if is_missing:
            bar_html = '<div class="score-missing-bar">Data needed — not guessed</div>'
            score_txt = "—"
            chip = _render_chip("Missing", "missing", "Missing factors are never guessed")
        else:
            pct = max(0.0, min(100.0, score))
            cls = "good" if pct >= 68 else "caution" if pct >= 42 else "bad"
            bar_html = (
                f'<div class="progress-track" title="{_esc(label)}: {pct:.0f}/100">'
                f'<div class="progress-fill fill-{cls}" style="width: {pct:.1f}%"></div>'
                f"</div>"
            )
            score_txt = f"{pct:.0f}/100"
            chip = _render_chip(status.capitalize(), cls)

        ev_html = ""
        if evidence:
            ev_html = '<div class="ev-row">' + "".join(
                f'<span class="ev-tag">{_esc(ev)}</span>' for ev in evidence[:4]
            ) + "</div>"

        rows_html.append(
            f"""
<div class="score-row{' score-row-missing' if is_missing else ''}">
  <div class="score-label">
    <div class="score-name">{_esc(label)} {chip}</div>
    <div class="score-tech">{_esc(tech)}</div>
  </div>
  <div class="score-meter-wrap">
    {bar_html}
    <p class="score-reason">{_esc(reason)}</p>
    {ev_html}
  </div>
  <div class="score-num">{_esc(score_txt)}</div>
</div>
"""
        )

    return f"""
<section class="card" id="scorecard">
  <div class="section-head">
    <div>
      <h2>5-Factor Company Health Scorecard</h2>
      <p class="sub">Each pillar is scored 0–100 only when real evidence exists; missing inputs stay blank and dashed.</p>
    </div>
  </div>
  <div class="score-list">
    {''.join(rows_html)}
  </div>
</section>
"""


def _render_walkthrough_section(dossier: dict[str, Any]) -> str:
    steps = _as_list(dossier.get("walkthrough"))
    if not steps:
        return """
<section class="card" id="walkthrough">
  <div class="section-head">
    <div>
      <h2>Read This Stock in 60 Seconds</h2>
      <p class="sub">5-step plain-English walkthrough was not supplied in this dossier.</p>
    </div>
  </div>
  <p class="muted">Run standard or quick research with beginner guide enabled to populate all 5 steps.</p>
</section>
"""

    cards: list[str] = []
    for idx, raw in enumerate(steps, start=1):
        step = _as_dict(raw)
        num = str(step.get("step") or idx)
        title = str(step.get("title") or f"Step {num}")
        headline = str(step.get("headline") or step.get("text") or "")
        detail = str(step.get("detail") or "")
        watch_for = str(step.get("watch_for") or "")
        st = _status_class(step.get("status") or "neutral")
        detail_html = f'<p class="step-detail">{_esc(detail)}</p>' if detail else ""
        watch_html = (
            f'<div class="step-watch"><strong>Watch for:</strong> {_esc(watch_for)}</div>'
            if watch_for
            else ""
        )
        cards.append(
            f"""
<div class="step-card step-{_esc(st)}">
  <div class="step-head">
    <span class="step-num">{_esc(num)}</span>
    <span class="step-title">{_esc(title)}</span>
    {_render_chip(str(step.get("status") or "info").capitalize(), st)}
  </div>
  <div class="step-headline">{_esc(headline)}</div>
  {detail_html}
  {watch_html}
</div>
"""
        )

    return f"""
<section class="card" id="walkthrough">
  <div class="section-head">
    <div>
      <h2>Read This Stock in 60 Seconds</h2>
      <p class="sub">Five short plain-English checks from price freshness to final readiness.</p>
    </div>
  </div>
  <div class="steps-grid">
    {''.join(cards)}
  </div>
</section>
"""


def _render_metrics_section(dossier: dict[str, Any]) -> str:
    metrics = _as_list(dossier.get("explained_metrics"))
    if not metrics:
        return """
<section class="card" id="metrics">
  <div class="section-head">
    <div>
      <h2>Explained Key Numbers</h2>
      <p class="sub">Plain-English meter cards for price speed, yearly swing, drops, and exit days.</p>
    </div>
  </div>
  <p class="muted">No explained metrics were included in this dossier.</p>
</section>
"""

    cards: list[str] = []
    for raw in metrics:
        m = _as_dict(raw)
        plain = str(m.get("plain_label") or m.get("key") or "Metric")
        tech = str(m.get("tech_term") or "")
        val = m.get("value")
        val_num = _to_float(val)
        status_raw = str(m.get("status") or ("missing" if val_num is None else "neutral"))
        st = _status_class(status_raw)
        meaning = str(m.get("meaning") or "")
        tip = str(m.get("action_tip") or "")

        if val_num is None:
            val_str = "Missing"
        elif "%" in tech or "pct" in plain.lower() or "volatility" in tech.lower() or "drawdown" in tech.lower():
            val_str = _fmt_pct(val_num)
        else:
            val_str = _fmt_num(val_num)

        tip_html = f'<div class="metric-tip">{_esc(tip)}</div>' if tip else ""
        cards.append(
            f"""
<div class="metric-card metric-{_esc(st)}" title="{_esc(tech)}">
  <div class="metric-top">
    <div>
      <div class="metric-label">{_esc(plain)}</div>
      <div class="metric-tech">{_esc(tech)}</div>
    </div>
    {_render_chip(status_raw.capitalize(), st)}
  </div>
  <div class="metric-val">{_esc(val_str)}</div>
  <p class="metric-meaning">{_esc(meaning)}</p>
  {tip_html}
</div>
"""
        )

    return f"""
<section class="card" id="metrics">
  <div class="section-head">
    <div>
      <h2>Explained Key Numbers</h2>
      <p class="sub">Everyday English first, with standard finance names beside them so you learn while reading.</p>
    </div>
  </div>
  <div class="metrics-grid">
    {''.join(cards)}
  </div>
</section>
"""


def _render_catalysts_and_levels(brief: dict[str, Any], watch: dict[str, Any]) -> str:
    catalysts = _as_list(brief.get("catalysts"))
    if catalysts:
        cat_cards: list[str] = []
        for idx, raw in enumerate(catalysts, start=1):
            c = _as_dict(raw)
            rank = c.get("rank", idx)
            title = str(c.get("title") or "Price-Moving Event")
            direction = str(c.get("direction") or "both").strip().lower()
            dir_label = "Up" if direction == "up" else "Down" if direction == "down" else "Up / Down"
            dir_cls = "good" if direction == "up" else "bad" if direction == "down" else "caution"
            tf = str(c.get("timeframe") or "Upcoming")
            why = str(c.get("plain_why") or c.get("why") or "")
            source_tag = str(c.get("source_tag") or "")
            src_html = f'<span class="tech-tag">{_esc(source_tag)}</span>' if source_tag else ""
            cat_cards.append(
                f"""
<div class="cat-card">
  <div class="cat-head">
    <span class="cat-rank">#{_esc(rank)}</span>
    <strong class="cat-title">{_esc(title)}</strong>
    {_render_chip(dir_label, dir_cls, "Potential direction (never guaranteed)")}
  </div>
  <div class="cat-meta">Timeframe: <strong>{_esc(tf)}</strong> {src_html}</div>
  <p class="cat-why">{_esc(why)}</p>
</div>
"""
            )
        cat_body = "".join(cat_cards)
    else:
        cat_body = '<p class="muted">No ranked catalysts supplied for this snapshot.</p>'

    # Price Ruler calculations (pure CSS/HTML — zero SVG)
    low_52 = _to_float(watch.get("low_52w_inr"))
    s1 = _to_float(watch.get("s1_floor_inr"))
    close = _to_float(watch.get("completed_close_inr"))
    r1 = _to_float(watch.get("r1_ceiling_inr"))
    high_52 = _to_float(watch.get("high_52w_inr"))
    bars_completed = watch.get("bars_completed")
    pos_plain = str(watch.get("position_plain") or "")
    invalidation = str(watch.get("invalidation_rule") or "Re-check thesis if price closes clearly below Price Floor (S1).")
    review_date = str(watch.get("next_review_date") or "Not scheduled")
    plain_note = str(watch.get("plain_note") or "")

    numeric_pts = [p for p in (low_52, s1, close, r1, high_52) if p is not None]
    if len(numeric_pts) >= 2 and max(numeric_pts) > min(numeric_pts):
        lo = min(numeric_pts)
        hi = max(numeric_pts)
        span = hi - lo

        def _pct_pos(val: float) -> float:
            return max(2.0, min(98.0, ((val - lo) / span) * 100.0))

        markers: list[str] = []
        pts_spec = [
            ("1Y Low", low_52, "low", "52-week lowest price"),
            ("Floor S1", s1, "s1", "Price Floor (Support S1): zone where buyers often step in"),
            ("Today", close, "today", "Completed daily close"),
            ("Ceiling R1", r1, "r1", "Price Ceiling (Resistance R1): zone where sellers often take profit"),
            ("1Y High", high_52, "high", "52-week highest price"),
        ]
        for label, val, cls, tip in pts_spec:
            if val is None:
                continue
            pos = _pct_pos(val)
            markers.append(
                f'<div class="ruler-marker rm-{cls}" style="left: {pos:.1f}%" title="{_esc(tip)}: {_esc(_fmt_inr(val))}">'
                f'<div class="rm-dot"></div>'
                f'<div class="rm-lbl">{_esc(label)}</div>'
                f'<div class="rm-val">{_esc(_fmt_inr(val))}</div>'
                f"</div>"
            )

        band_html = ""
        if s1 is not None and r1 is not None and r1 > s1:
            b_left = _pct_pos(s1)
            b_width = max(1.0, _pct_pos(r1) - b_left)
            band_html = f'<div class="ruler-zone" style="left: {b_left:.1f}%; width: {b_width:.1f}%" title="20-day Price Floor to Ceiling zone"></div>'

        ruler_html = f"""
<div class="ruler-wrap">
  <div class="ruler-track">
    {band_html}
    {''.join(markers)}
  </div>
</div>
"""
    else:
        ruler_html = (
            '<div class="callout-dashed">Price Ruler withheld — fewer than 21 completed daily bars or missing range bounds.</div>'
        )

    levels_table = f"""
<div class="levels-kv">
  <div class="lkv" title="52-week low"><span>1Y Low</span><strong>{_esc(_fmt_inr(low_52))}</strong></div>
  <div class="lkv" title="Prior 20-bar Support S1"><span>Floor (S1)</span><strong>{_esc(_fmt_inr(s1))}</strong></div>
  <div class="lkv lkv-today" title="Completed daily closing price"><span>Today Close</span><strong>{_esc(_fmt_inr(close))}</strong></div>
  <div class="lkv" title="Prior 20-bar Resistance R1"><span>Ceiling (R1)</span><strong>{_esc(_fmt_inr(r1))}</strong></div>
  <div class="lkv" title="52-week high"><span>1Y High</span><strong>{_esc(_fmt_inr(high_52))}</strong></div>
</div>
"""

    return f"""
<section class="two-col" id="catalysts">
  <article class="card">
    <div class="section-head compact">
      <div>
        <h2>Price-Moving Catalysts</h2>
        <p class="sub">Ranked events showing <em>why</em> the stock could move — never guarantees.</p>
      </div>
    </div>
    <div class="cat-list">{cat_body}</div>
  </article>

  <article class="card" id="levels">
    <div class="section-head compact">
      <div>
        <h2>Watch Levels &amp; Price Ruler</h2>
        <p class="sub">{_esc(pos_plain or "Key floor and ceiling zones on completed daily bars")}{' · ' + _esc(str(bars_completed)) + ' bars' if bars_completed is not None else ''}</p>
      </div>
    </div>
    {ruler_html}
    {levels_table}
    <div class="sub-block">
      <div class="callout-soft"><strong>Invalidation rule:</strong> {_esc(invalidation)}</div>
      <div class="meta-line tight">
        <span>Next review date: <strong>{_esc(review_date)}</strong></span>
        {f'<span class="dot-sep">·</span><span>{_esc(plain_note)}</span>' if plain_note else ''}
      </div>
    </div>
  </article>
</section>
"""


def _render_simulations_section(dossier: dict[str, Any]) -> str:
    sims = _as_dict(dossier.get("simulations"))
    regime_sim = _as_dict(sims.get("regime_replay"))
    sip_sim = _as_dict(sims.get("sip_vs_lumpsum"))
    cone_sim = _as_dict(sims.get("risk_cone"))
    rec_sim = _as_dict(sims.get("recovery"))

    if not any((regime_sim, sip_sim, cone_sim, rec_sim)):
        return """
<section class="card" id="simulations">
  <div class="section-head">
    <div>
      <h2>Interactive Simulation Lab</h2>
      <p class="sub">Crash replay, multi-horizon price cone, SIP vs Lump Sum, and recovery math.</p>
    </div>
    <span class="pill pill-missing">Skipped in Quick Mode / Missing Vol</span>
  </div>
  <p class="muted">Run in <strong>standard</strong> or <strong>deep</strong> mode with valid completed daily bars and volatility to unlock interactive Canvas 2D simulations. Volatility is never invented.</p>
</section>
"""

    # Regime replay card
    if regime_sim and _as_list(regime_sim.get("regimes")):
        cash_val = _to_float(regime_sim.get("cash_inr")) or 0.0
        pos_val = _to_float(regime_sim.get("position_value_inr")) or 0.0
        worst_loss = _to_float(regime_sim.get("worst_case_loss_inr"))
        regime_card = f"""
<article class="sim-card">
  <div class="sim-head">
    <div>
      <h3>Past-Style Market Crash &amp; Rally Replay</h3>
      <p class="sub">How {_esc(_fmt_inr(pos_val))} invested + {_esc(_fmt_inr(cash_val))} cash kept safe behaves in 4 market regimes <span class="tech-tag">(Beta/Vol scaled)</span></p>
    </div>
    <div class="toggle-group" role="group" aria-label="Replay unit toggle">
      <button type="button" class="chip-btn active" id="replay-mode-inr">₹ Impact</button>
      <button type="button" class="chip-btn" id="replay-mode-pct">% Shock</button>
    </div>
  </div>
  <div class="canvas-box">
    <canvas id="canvas-regime" height="260" aria-label="Historical market crash and rally replay bar chart"></canvas>
    <div class="canvas-tooltip" id="tip-regime" role="status" aria-live="polite"></div>
  </div>
  <div class="sim-foot">
    <span>Worst simulated drop: <strong>{_esc(_fmt_inr(worst_loss))}</strong></span>
    <span class="dot-sep">·</span>
    <span>Cash kept safe: <strong>{_esc(_fmt_inr(cash_val))}</strong></span>
  </div>
</article>
"""
    else:
        regime_card = '<article class="sim-card"><h3>Past-Style Market Crash &amp; Rally Replay</h3><p class="muted">Unavailable in this run.</p></article>'

    # Risk cone card
    if cone_sim and _as_list(cone_sim.get("horizons")):
        cone_card = f"""
<article class="sim-card">
  <div class="sim-head">
    <div>
      <h3>How Wide Can It Swing? (1M – 12M Cone)</h3>
      <p class="sub">Outer shaded band = 90% range (p5–p95), inner = middle 50% (p25–p75), solid = median <span class="tech-tag">(Crash-Aware Student-t + Jump)</span></p>
    </div>
    <div class="toggle-group" role="group" aria-label="Risk cone controls">
      <button type="button" class="chip-btn active" id="cone-unit-pos">Position ₹</button>
      <button type="button" class="chip-btn" id="cone-unit-px">Share ₹</button>
      <button type="button" class="chip-btn active" id="cone-gauss-toggle">Normal Overlay</button>
    </div>
  </div>
  <div class="canvas-box">
    <canvas id="canvas-cone" height="260" aria-label="Multi-horizon risk cone chart"></canvas>
    <div class="canvas-tooltip" id="tip-cone" role="status" aria-live="polite"></div>
  </div>
  <div class="sim-foot">
    <span>Start value: <strong>{_esc(_fmt_inr(cone_sim.get("position_value_inr")))}</strong></span>
    <span class="dot-sep">·</span>
    <span>Share price: <strong>{_esc(_fmt_inr(cone_sim.get("price_inr")))}</strong></span>
    <span class="dot-sep">·</span>
    <span>Paths: <strong>{_esc(cone_sim.get("paths"))}</strong></span>
    <span class="dot-sep">·</span>
    <span>Yearly swing: <strong>{_esc(_fmt_pct(cone_sim.get("ann_vol_pct")))}</strong></span>
  </div>
</article>
"""
    else:
        cone_card = '<article class="sim-card"><h3>How Wide Can It Swing? (1M – 12M Cone)</h3><p class="muted">Unavailable in this run.</p></article>'

    # SIP vs Lump sum summary card
    if sip_sim:
        lump = _as_dict(sip_sim.get("lump_sum"))
        sip = _as_dict(sip_sim.get("sip"))
        months = sip_sim.get("months", 12)
        inst = sip_sim.get("sip_installments", 6)
        budget = sip_sim.get("total_budget_inr")
        sip_card = f"""
<article class="sim-card">
  <div class="sim-head">
    <div>
      <h3>Monthly Slices (SIP) vs All-At-Once (Lump Sum)</h3>
      <p class="sub">{_esc(_fmt_inr(budget))} budget over {_esc(months)} months ({_esc(inst)} monthly slices vs day-1 entry, same {_esc(sip_sim.get("paths", "n/a"))} market paths)</p>
    </div>
  </div>
  <div class="table-wrap">
    <table class="data-table">
      <thead>
        <tr>
          <th>Metric (Plain English)</th>
          <th>All-At-Once <span class="muted">(Lump Sum)</span></th>
          <th>Monthly Slices <span class="muted">(SIP)</span></th>
        </tr>
      </thead>
      <tbody>
        <tr title="Middle outcome across simulated paths"><td>Middle Ending Value (Median)</td><td><strong>{_esc(_fmt_inr(lump.get("median")))}</strong></td><td><strong>{_esc(_fmt_inr(sip.get("median")))}</strong></td></tr>
        <tr title="Bad 1-in-20 ending outcome"><td>Bad 1-in-20 Outcome (p5)</td><td>{_esc(_fmt_inr(lump.get("p5")))}</td><td>{_esc(_fmt_inr(sip.get("p5")))}</td></tr>
        <tr title="Lucky 1-in-20 ending outcome"><td>Strong 1-in-20 Outcome (p95)</td><td>{_esc(_fmt_inr(lump.get("p95")))}</td><td>{_esc(_fmt_inr(sip.get("p95")))}</td></tr>
        <tr title="Average loss inside the worst 5% of scenarios"><td>Worst-Case Avg Loss (ES 95%)</td><td>{_esc(_fmt_inr(lump.get("es95_loss")))}</td><td>{_esc(_fmt_inr(sip.get("es95_loss")))}</td></tr>
        <tr title="Average peak-to-bottom fall during the year"><td>Avg Biggest Drop (MaxDD)</td><td>{_esc(_fmt_pct(lump.get("avg_max_dd_pct")))}</td><td>{_esc(_fmt_pct(sip.get("avg_max_dd_pct")))}</td></tr>
        <tr title="Share of simulated paths ending below starting budget"><td>Chance of Ending Below Start</td><td>{_esc(_fmt_pct(lump.get("prob_loss_pct")))}</td><td>{_esc(_fmt_pct(sip.get("prob_loss_pct")))}</td></tr>
      </tbody>
    </table>
  </div>
  <div class="sip-notes">
    <p><strong>All-At-Once:</strong> {_esc(lump.get("plain_note") or "Full market exposure from day 1.")}</p>
    <p><strong>Monthly Slices:</strong> {_esc(sip.get("plain_note") or "Spreads entry risk while waiting cash stays flat.")}</p>
  </div>
</article>
"""
    else:
        sip_card = '<article class="sim-card"><h3>Monthly Slices (SIP) vs All-At-Once</h3><p class="muted">Unavailable in this run.</p></article>'

    # Recovery table
    rec_rows = _as_list(rec_sim.get("rows"))
    if rec_rows:
        tr_list: list[str] = []
        for raw in rec_rows:
            r = _as_dict(raw)
            dd = _to_float(r.get("drawdown_pct"))
            need = _to_float(r.get("needed_gain_pct"))
            rem = r.get("remaining_value_inr")
            gain_inr = r.get("gain_needed_inr")
            bar_pct = min(100.0, max(4.0, (need or 0.0) / 2.4))
            tr_list.append(
                f"""
<tr title="{_esc(r.get("plain_lesson") or "")}">
  <td><strong class="txt-bad">{_esc(_fmt_pct(dd, decimals=1))}</strong></td>
  <td>{_esc(_fmt_inr(rem))}</td>
  <td>
    <div class="mini-bar-wrap">
      <div class="mini-bar-track"><div class="mini-bar-fill" style="width: {bar_pct:.1f}%"></div></div>
      <strong>{_esc(_fmt_pct(need, signed=True))}</strong>
    </div>
  </td>
  <td>{_esc(_fmt_inr(gain_inr))}</td>
</tr>
"""
            )
        rec_card = f"""
<article class="sim-card">
  <div class="sim-head">
    <div>
      <h3>Why Big Drops Hurt (Recovery Math)</h3>
      <p class="sub">{_esc(rec_sim.get("plain_summary") or "A −50% drop needs a +100% climb just to get back to even.")}</p>
    </div>
  </div>
  <div class="table-wrap">
    <table class="data-table">
      <thead>
        <tr>
          <th>If It Drops By</th>
          <th>Value Left</th>
          <th>Gain Needed to Break Even</th>
          <th>Rupees Needed</th>
        </tr>
      </thead>
      <tbody>{''.join(tr_list)}</tbody>
    </table>
  </div>
</article>
"""
    else:
        rec_card = '<article class="sim-card"><h3>Why Big Drops Hurt (Recovery Math)</h3><p class="muted">Unavailable in this run.</p></article>'

    return f"""
<section class="card" id="simulations">
  <div class="section-head">
    <div>
      <h2>Interactive Simulation Lab <span class="tech-tag">(Live 2D Canvas · Illustrative Only)</span></h2>
      <p class="sub">Hover any bar or horizon point for exact rupee numbers. Scenarios model risk ranges — never guaranteed returns.</p>
    </div>
  </div>
  <div class="sim-grid">
    {regime_card}
    {cone_card}
    {sip_card}
    {rec_card}
  </div>
</section>
"""


def _render_news_section(report: dict[str, Any]) -> str:
    items = _as_list(report.get("news"))
    if not items:
        body = '<p class="muted">No external headlines attached to this snapshot.</p>'
    else:
        cards: list[str] = []
        for raw in items[:12]:
            n = _as_dict(raw)
            title = str(n.get("title") or n.get("headline") or "Untitled headline")
            source = str(n.get("source") or "External source")
            pub = str(n.get("published") or n.get("date") or "")
            safe_href = _safe_url(n.get("url") or n.get("link"))
            if safe_href:
                link_html = (
                    f'<a class="news-title" href="{safe_href}" target="_blank" '
                    f'rel="noopener noreferrer nofollow">{_esc(title)}</a>'
                )
            else:
                link_html = f'<span class="news-title">{_esc(title)}</span>'
            cards.append(
                f"""
<div class="news-item">
  <div class="news-top">
    {link_html}
    {_render_chip("External · Untrusted Data", "caution", "Verify against official NSE/BSE filings")}
  </div>
  <div class="news-meta">{_esc(source)}{(' · ' + _esc(pub)) if pub else ''}</div>
</div>
"""
            )
        body = "".join(cards)

    return f"""
<section class="card" id="news">
  <div class="section-head">
    <div>
      <h2>External News &amp; Headlines</h2>
      <p class="sub">Public news is treated as unverified context — always confirm material claims in official NSE/BSE filings.</p>
    </div>
    {_render_chip("External · Untrusted Data", "caution")}
  </div>
  <div class="news-list">{body}</div>
</section>
"""


def _render_footer(dossier: dict[str, Any], prov: dict[str, Any], report: dict[str, Any]) -> str:
    gaps = [str(g) for g in _as_list(prov.get("gaps")) if str(g).strip()]
    errors = [str(e) for e in _as_list(dossier.get("errors") or report.get("errors")) if str(e).strip()]
    disclaimer = str(prov.get("disclaimer") or _DEFAULT_DISCLAIMER)

    gap_html = _render_bullets(gaps, "No explicit data gaps recorded in provenance.")
    err_block = ""
    if errors:
        err_block = (
            '<div class="sub-block"><h3>Pipeline Notes / Errors</h3>'
            + _render_bullets(errors, "")
            + "</div>"
        )

    backend = str(prov.get("backend") or "python")
    return f"""
<footer class="card footer-card" id="limits">
  <div class="section-head compact">
    <div>
      <h2>Data Limitations, Gaps &amp; Disclaimer</h2>
      <p class="sub">Compute backend: <strong>{_esc(backend)}</strong> · Research only · Self-contained offline HTML</p>
    </div>
  </div>
  <div class="sub-block">
    <h3>Known Data Gaps</h3>
    {gap_html}
  </div>
  {err_block}
  <p class="disclaimer">{_esc(disclaimer)}</p>
</footer>
"""


def _client_data_payload(dossier: dict[str, Any]) -> dict[str, Any]:
    sims = _as_dict(dossier.get("simulations"))
    return _sanitize_for_json(
        {
            "symbol": dossier.get("symbol") or _as_dict(dossier.get("report")).get("symbol") or "STOCK",
            "regime_replay": _as_dict(sims.get("regime_replay")) or None,
            "risk_cone": _as_dict(sims.get("risk_cone")) or None,
        }
    )


_CSS = """
:root {
  --bg: #0b1020;
  --bg-elev: #121a30;
  --bg-soft: #18233f;
  --border: #263456;
  --text: #eef2ff;
  --muted: #9aa9c9;
  --accent: #38bdf8;
  --good: #22c55e;
  --good-bg: rgba(34, 197, 94, 0.14);
  --caution: #f59e0b;
  --caution-bg: rgba(245, 158, 11, 0.15);
  --bad: #ef4444;
  --bad-bg: rgba(239, 68, 68, 0.15);
  --missing: #94a3b8;
  --missing-bg: rgba(148, 163, 184, 0.12);
  --shadow: 0 10px 30px rgba(0, 0, 0, 0.30);
}
[data-theme="light"] {
  --bg: #f4f6fb;
  --bg-elev: #ffffff;
  --bg-soft: #eef2f9;
  --border: #d5dceb;
  --text: #0f172a;
  --muted: #475569;
  --accent: #0284c7;
  --good: #15803d;
  --good-bg: rgba(21, 128, 61, 0.11);
  --caution: #b45309;
  --caution-bg: rgba(180, 83, 9, 0.11);
  --bad: #b91c1c;
  --bad-bg: rgba(185, 28, 28, 0.11);
  --missing: #64748b;
  --missing-bg: rgba(100, 116, 139, 0.10);
  --shadow: 0 6px 20px rgba(15, 23, 42, 0.08);
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
  font-size: 14px;
}
.container {
  max-width: 1240px;
  margin: 0 auto;
  padding: 16px 20px 48px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.top-header {
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 20px;
  box-shadow: var(--shadow);
}
.header-main {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 14px;
  align-items: flex-start;
}
.eyebrow {
  font-size: 11px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 4px;
}
.title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.symbol-title {
  margin: 0;
  font-size: 24px;
  font-weight: 800;
  letter-spacing: -0.02em;
}
.meta-line {
  font-size: 12px;
  color: var(--muted);
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.meta-line.tight { margin-top: 8px; }
.dot-sep { opacity: 0.5; }
.header-right {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}
.price-strip {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.price-box {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 8px 12px;
  min-width: 132px;
}
.price-primary { border-color: var(--accent); }
.price-kicker { font-size: 11px; color: var(--muted); }
.price-value { font-size: 18px; font-weight: 800; font-variant-numeric: tabular-nums; }
.price-sub { font-size: 11px; color: var(--muted); }
.toolbar { display: flex; gap: 8px; }
.btn, .chip-btn {
  appearance: none;
  border: 1px solid var(--border);
  background: var(--bg-soft);
  color: var(--text);
  border-radius: 8px;
  padding: 7px 11px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.btn:hover, .chip-btn:hover { border-color: var(--accent); }
.chip-btn { padding: 5px 9px; font-size: 11px; }
.chip-btn.active {
  background: var(--accent);
  color: #06131f;
  border-color: var(--accent);
}
.card {
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 18px 20px;
  box-shadow: var(--shadow);
  scroll-margin-top: 12px;
}
.section-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}
.section-head.compact { margin-bottom: 10px; }
h2 { margin: 0; font-size: 17px; font-weight: 750; }
h3 { margin: 0 0 6px; font-size: 14px; font-weight: 700; }
.sub { margin: 2px 0 0; font-size: 12px; color: var(--muted); }
.muted { color: var(--muted); }
.tech-tag {
  font-size: 11px;
  color: var(--muted);
  font-weight: 500;
}
.pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  border: 1px solid transparent;
  white-space: nowrap;
}
.pill-good { background: var(--good-bg); color: var(--good); border-color: var(--good); }
.pill-caution { background: var(--caution-bg); color: var(--caution); border-color: var(--caution); }
.pill-bad { background: var(--bad-bg); color: var(--bad); border-color: var(--bad); }
.pill-missing { background: var(--missing-bg); color: var(--missing); border-style: dashed; border-color: var(--missing); }
.pill-neutral { background: var(--bg-soft); color: var(--text); border-color: var(--border); }
.action-badge {
  padding: 6px 14px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 800;
  letter-spacing: 0.03em;
  border: 1px solid currentColor;
}
.headline-callout {
  background: var(--bg-soft);
  border-left: 4px solid var(--accent);
  padding: 12px 14px;
  border-radius: 8px;
  font-size: 15px;
  font-weight: 650;
  margin-bottom: 14px;
}
.decision-grid {
  display: grid;
  grid-template-columns: 1.45fr 1fr;
  gap: 16px;
  align-items: center;
}
.meter-top {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  margin-bottom: 6px;
}
.progress-track {
  width: 100%;
  height: 12px;
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 999px;
  overflow: hidden;
}
.progress-fill { height: 100%; border-radius: 999px; }
.fill-good { background: var(--good); }
.fill-caution { background: var(--caution); }
.fill-bad { background: var(--bad); }
.meter-note { margin: 8px 0 0; font-size: 12px; color: var(--muted); }
.kpi-mini-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}
.kpi-mini {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px;
}
.kpi-k { font-size: 11px; color: var(--muted); }
.kpi-v { font-size: 17px; font-weight: 800; font-variant-numeric: tabular-nums; margin-top: 2px; }
.kpi-t { font-size: 10.5px; color: var(--muted); }
.pill-row { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 12px; }
.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}
.lead-note {
  margin: 0 0 12px;
  font-size: 13.5px;
  font-weight: 550;
}
.sub-block { margin-top: 12px; }
.clean-list {
  margin: 4px 0 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 13px;
}
.callout-soft {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 12.5px;
}
.callout-dashed {
  border: 1px dashed var(--missing);
  color: var(--muted);
  border-radius: 10px;
  padding: 16px;
  text-align: center;
  font-size: 12.5px;
  margin-bottom: 12px;
}
.score-list { display: flex; flex-direction: column; gap: 12px; }
.score-row {
  display: grid;
  grid-template-columns: 230px 1fr 70px;
  gap: 14px;
  align-items: center;
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 11px 14px;
}
.score-row-missing { border-style: dashed; opacity: 0.92; }
.score-name { font-weight: 700; font-size: 13px; display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.score-tech { font-size: 11px; color: var(--muted); }
.score-missing-bar {
  border: 1px dashed var(--missing);
  color: var(--missing);
  background: var(--missing-bg);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 11.5px;
  font-weight: 700;
  text-align: center;
}
.score-reason { margin: 5px 0 0; font-size: 12px; color: var(--muted); }
.score-num { font-size: 15px; font-weight: 800; text-align: right; font-variant-numeric: tabular-nums; }
.ev-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.ev-tag {
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--bg-elev);
  border: 1px solid var(--border);
  color: var(--muted);
}
.steps-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}
.step-card {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.step-head { display: flex; align-items: center; gap: 7px; }
.step-num {
  width: 22px; height: 22px; border-radius: 999px;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--accent); color: #06131f; font-size: 11.5px; font-weight: 800; flex-shrink: 0;
}
.step-title { font-weight: 700; font-size: 12.5px; flex: 1; }
.step-headline { font-size: 13px; font-weight: 600; }
.step-detail { margin: 0; font-size: 11.5px; color: var(--muted); }
.step-watch { font-size: 11.5px; border-top: 1px dashed var(--border); padding-top: 6px; color: var(--muted); }
.metrics-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 12px;
}
.metric-card {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px;
}
.metric-missing { border-style: dashed; }
.metric-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 6px; }
.metric-label { font-weight: 700; font-size: 13px; }
.metric-tech { font-size: 11px; color: var(--muted); }
.metric-val { font-size: 20px; font-weight: 800; font-variant-numeric: tabular-nums; margin: 6px 0 4px; }
.metric-meaning { margin: 0; font-size: 12px; color: var(--muted); }
.metric-tip { margin-top: 6px; font-size: 11px; color: var(--accent); }
.cat-list { display: flex; flex-direction: column; gap: 10px; }
.cat-card {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 11px 12px;
}
.cat-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cat-rank { font-size: 11px; font-weight: 800; color: var(--accent); }
.cat-title { font-size: 13.5px; flex: 1; }
.cat-meta { font-size: 11.5px; color: var(--muted); margin-top: 4px; display: flex; gap: 8px; flex-wrap: wrap; }
.cat-why { margin: 5px 0 0; font-size: 12.5px; }
.ruler-wrap { padding: 30px 10px 44px; }
.ruler-track {
  position: relative;
  height: 8px;
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 999px;
}
.ruler-zone {
  position: absolute;
  top: 0; bottom: 0;
  background: rgba(56, 189, 248, 0.30);
  border-radius: 999px;
}
.ruler-marker {
  position: absolute;
  top: 50%;
  transform: translate(-50%, -50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  pointer-events: auto;
}
.rm-dot {
  width: 12px; height: 12px; border-radius: 999px;
  background: var(--muted);
  border: 2px solid var(--bg-elev);
}
.rm-s1 .rm-dot { background: var(--good); }
.rm-r1 .rm-dot { background: var(--bad); }
.rm-today .rm-dot { width: 15px; height: 15px; background: var(--accent); }
.rm-lbl {
  position: absolute;
  top: -22px;
  font-size: 10.5px;
  font-weight: 700;
  white-space: nowrap;
  color: var(--muted);
}
.rm-val {
  position: absolute;
  top: 16px;
  font-size: 10.5px;
  font-weight: 700;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.rm-today .rm-lbl, .rm-today .rm-val { color: var(--accent); }
.levels-kv {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 8px;
  margin-top: 4px;
}
.lkv {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px;
  text-align: center;
  font-size: 11.5px;
}
.lkv span { display: block; color: var(--muted); font-size: 10.5px; }
.lkv strong { font-variant-numeric: tabular-nums; font-size: 12.5px; }
.lkv-today { border-color: var(--accent); }
.sim-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.sim-card {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sim-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 8px;
}
.toggle-group { display: flex; gap: 5px; flex-wrap: wrap; }
.canvas-box {
  position: relative;
  width: 100%;
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 6px;
}
canvas { display: block; width: 100%; height: 260px; }
.canvas-tooltip {
  position: absolute;
  pointer-events: none;
  display: none;
  background: var(--bg-elev);
  color: var(--text);
  border: 1px solid var(--accent);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 11.5px;
  box-shadow: var(--shadow);
  z-index: 20;
  max-width: 260px;
  white-space: pre-line;
}
.sim-foot {
  font-size: 11.5px;
  color: var(--muted);
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.table-wrap { overflow-x: auto; }
.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.data-table th, .data-table td {
  padding: 8px 9px;
  border-bottom: 1px solid var(--border);
  text-align: left;
  font-variant-numeric: tabular-nums;
}
.data-table th { color: var(--muted); font-size: 11px; font-weight: 700; }
.sip-notes { font-size: 11.5px; color: var(--muted); display: flex; flex-direction: column; gap: 4px; }
.sip-notes p { margin: 0; }
.txt-bad { color: var(--bad); }
.mini-bar-wrap { display: flex; align-items: center; gap: 8px; }
.mini-bar-track {
  width: 90px; height: 8px; border-radius: 999px;
  background: var(--bg-elev); border: 1px solid var(--border); overflow: hidden; flex-shrink: 0;
}
.mini-bar-fill { height: 100%; background: var(--caution); }
.news-list { display: flex; flex-direction: column; gap: 9px; }
.news-item {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 10px 12px;
}
.news-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; flex-wrap: wrap; }
.news-title { font-weight: 650; font-size: 13px; color: var(--text); text-decoration: none; }
a.news-title:hover { color: var(--accent); text-decoration: underline; }
.news-meta { font-size: 11px; color: var(--muted); margin-top: 3px; }
.footer-card .disclaimer {
  margin: 12px 0 0;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  font-size: 11.5px;
  color: var(--muted);
}
@media (max-width: 980px) {
  .decision-grid, .two-col, .sim-grid { grid-template-columns: 1fr; }
  .score-row { grid-template-columns: 1fr; gap: 8px; }
  .score-num { text-align: left; }
  .levels-kv { grid-template-columns: repeat(2, 1fr); }
}
.pill-row .pill { white-space:normal; overflow-wrap:anywhere; }

.container > *, .header-main > *, .reader-grid > * { min-width:0; overflow-wrap:anywhere; }
.reader h2 { font-size:clamp(22px,3vw,30px); line-height:1.24; margin:6px 0; }
.reader p, .reader ol, .reader-flags { margin:0; line-height:1.6; font-size:15px; }
.reader .close-note { font-size:16px; }
.reader h3 { font-size:16px; margin:0 0 6px; color:var(--accent); }
.reader ol, .reader-flags { padding-left:20px; }
.reader-grid { display:grid; grid-template-columns:1fr 1fr 1.2fr; gap:24px; padding:20px 0; margin:18px 0; border-block:1px solid var(--border); }
.review-line, .explore { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.reader-flags { margin-top:10px; font-size:14px; }
.reader-flags li::marker { color:var(--caution); }
.explore { justify-content:space-between; }
.explore h2 { margin:0; font-size:18px; }
.chapter { border:1px solid var(--border); border-radius:12px; background:var(--bg-elev); }
.chapter + .chapter { margin-top:-9px; }
.chapter > summary { padding:15px 18px; font-size:16px; font-weight:600; cursor:pointer; }
.chapter > summary::marker { color:var(--accent); }
.chapter > summary:hover { color:var(--accent); }
.chapter[open] > summary { border-bottom:1px solid var(--border); }
.chapter > section { margin:12px; }
@media(max-width:760px){
  .reader-grid { grid-template-columns:1fr; gap:14px; }
  .container { padding:10px; gap:14px; }
  .top-header, .reader { padding:14px; }
  .price-box { min-width:0; padding:7px; }
  .price-strip { gap:6px; }
  .chapter > section { margin:5px; }
}
"""

_JS = r"""
(function() {
  "use strict";
  var dataNode = document.getElementById("atlas-dossier-data");
  var DATA = dataNode ? JSON.parse(dataNode.textContent || "{}") : {};

  var themeBtn = document.getElementById("btn-theme-toggle");
  function setTheme(next) {
    document.documentElement.setAttribute("data-theme", next);
    if (themeBtn) themeBtn.textContent = "Theme: " + (next === "light" ? "Light" : "Dark");
    drawAllCharts();
  }
  if (themeBtn) {
    themeBtn.addEventListener("click", function() {
      var cur = document.documentElement.getAttribute("data-theme") || "dark";
      setTheme(cur === "dark" ? "light" : "dark");
    });
  }
  document.addEventListener("keydown", function(ev) {
    if (ev.target && (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA")) return;
    if (ev.key === "t" || ev.key === "T") {
      var cur = document.documentElement.getAttribute("data-theme") || "dark";
      setTheme(cur === "dark" ? "light" : "dark");
    }
  });

  var saveBtn = document.getElementById("btn-save-html");
  if (saveBtn) {
    saveBtn.addEventListener("click", function() {
      // XML escapes JS operators and CSS selectors. Keep raw-text elements
      // intact while preserving escaping everywhere else in the saved HTML.
      var serialized = new XMLSerializer().serializeToString(document.documentElement);
      var raw = document.querySelectorAll("style, script");
      var index = 0;
      var out = "<!doctype html>\n" + serialized.replace(
        /(<(style|script)\b[^>]*>)[\s\S]*?(<\/\2>)/gi,
        function(_, start, tag, end) { return start + raw[index++].textContent + end; }
      );
      var blob = new Blob([out], { type: "text/html;charset=utf-8" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      var safeSym = String(DATA.symbol || "stock").replace(/[^A-Za-z0-9_-]+/g, "_");
      a.href = url;
      a.download = "ATLAS_" + safeSym + "_research_dashboard.html";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function() { URL.revokeObjectURL(url); }, 1000);
    });
  }

  function cssVar(name, fallback) {
    var val = getComputedStyle(document.documentElement).getPropertyValue(name);
    return (val && val.trim()) ? val.trim() : fallback;
  }

  function fmtInr(num) {
    if (typeof num !== "number" || !isFinite(num)) return "—";
    var neg = num < 0;
    var abs = Math.abs(num);
    var parts = abs.toFixed(2).split(".");
    var whole = parts[0];
    var frac = parts[1];
    if (whole.length > 3) {
      var tail = whole.slice(-3);
      var rest = whole.slice(0, -3);
      var grp = [];
      while (rest.length > 2) {
        grp.unshift(rest.slice(-2));
        rest = rest.slice(0, -2);
      }
      if (rest) grp.unshift(rest);
      whole = grp.join(",") + "," + tail;
    }
    return (neg ? "−" : "") + "₹" + whole + "." + frac;
  }

  function fmtPct(num) {
    if (typeof num !== "number" || !isFinite(num)) return "—";
    var neg = num < 0;
    var sign = neg ? "−" : (num > 0 ? "+" : "");
    return sign + Math.abs(num).toFixed(2) + "%";
  }

  function prepCanvas(canvas) {
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    var rect = canvas.getBoundingClientRect();
    var w = Math.max(260, Math.floor(rect.width || 520));
    var h = 260;
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx: ctx, w: w, h: h };
  }

  // ---- Chart 1: Regime Replay Horizontal Bar ----
  var replayMode = "inr";
  var replayBars = [];
  var regimeCanvas = document.getElementById("canvas-regime");
  var regimeTip = document.getElementById("tip-regime");

  function drawRegime() {
    if (!regimeCanvas || !DATA.regime_replay || !Array.isArray(DATA.regime_replay.regimes)) return;
    var pack = prepCanvas(regimeCanvas);
    var ctx = pack.ctx, w = pack.w, h = pack.h;
    var items = DATA.regime_replay.regimes;
    var cash = Number(DATA.regime_replay.cash_inr || 0);
    var textCol = cssVar("--text", "#eef2ff");
    var mutedCol = cssVar("--muted", "#9aa9c9");
    var borderCol = cssVar("--border", "#263456");
    var goodCol = cssVar("--good", "#22c55e");
    var badCol = cssVar("--bad", "#ef4444");

    ctx.clearRect(0, 0, w, h);
    var padL = Math.min(185, Math.floor(w * 0.36));
    var padR = 72;
    var padT = 26;
    var padB = 34;
    var plotW = w - padL - padR;
    var plotH = h - padT - padB;
    var vals = items.map(function(it) {
      return Number(replayMode === "pct" ? (it.shock_pct || 0) : (it.pnl_inr || 0));
    });
    var minV = Math.min(0, Math.min.apply(null, vals));
    var maxV = Math.max(0, Math.max.apply(null, vals));
    if (maxV === minV) { maxV = 1; minV = -1; }
    var span = maxV - minV;
    function xOf(v) { return padL + ((v - minV) / span) * plotW; }
    var zeroX = xOf(0);

    // Zero axis
    ctx.strokeStyle = borderCol;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(zeroX, padT - 4);
    ctx.lineTo(zeroX, h - padB + 4);
    ctx.stroke();

    ctx.fillStyle = mutedCol;
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(replayMode === "pct" ? "0%" : "₹0", zeroX, h - 12);

    var rowH = plotH / Math.max(1, items.length);
    var barH = Math.min(30, Math.max(16, rowH * 0.56));
    replayBars = [];

    items.forEach(function(it, idx) {
      var v = vals[idx];
      var cy = padT + idx * rowH + rowH / 2;
      var y = cy - barH / 2;
      var xEnd = xOf(v);
      var bx = Math.min(zeroX, xEnd);
      var bw = Math.max(2, Math.abs(xEnd - zeroX));

      ctx.fillStyle = v >= 0 ? goodCol : badCol;
      ctx.fillRect(bx, y, bw, barH);

      // Plain label on left
      var lbl = String(it.plain_label || it.id || "Scenario");
      if (lbl.length > 26) lbl = lbl.slice(0, 24) + "…";
      ctx.fillStyle = textCol;
      ctx.font = "11.5px system-ui, sans-serif";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(lbl, padL - 10, cy);

      // Value text
      var vTxt = replayMode === "pct" ? fmtPct(v) : fmtInr(v);
      ctx.fillStyle = v >= 0 ? goodCol : badCol;
      ctx.font = "bold 11px system-ui, sans-serif";
      ctx.textAlign = v >= 0 ? "left" : "right";
      var tx = v >= 0 ? (bx + bw + 6) : (bx - 6);
      if (tx < 8) { tx = bx + bw + 6; ctx.textAlign = "left"; }
      if (tx > w - 6) { tx = bx - 6; ctx.textAlign = "right"; }
      ctx.fillText(vTxt, tx, cy);

      replayBars.push({ y: padT + idx * rowH, h: rowH, item: it, cash: cash });
    });

    ctx.fillStyle = mutedCol;
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText("Hover a bar for exact ₹ impact & cash kept safe", padL, 6);
  }

  if (regimeCanvas && regimeTip) {
    regimeCanvas.addEventListener("mousemove", function(ev) {
      var rect = regimeCanvas.getBoundingClientRect();
      var my = ev.clientY - rect.top;
      var mx = ev.clientX - rect.left;
      var hit = null;
      for (var i = 0; i < replayBars.length; i++) {
        if (my >= replayBars[i].y && my <= replayBars[i].y + replayBars[i].h) {
          hit = replayBars[i];
          break;
        }
      }
      if (!hit) { regimeTip.style.display = "none"; return; }
      var it = hit.item;
      regimeTip.textContent =
        String(it.plain_label || it.id) + "\n" +
        "Stock shock: " + fmtPct(Number(it.shock_pct)) + "\n" +
        "Stock P&L: " + fmtInr(Number(it.pnl_inr)) + "\n" +
        "Cash kept safe: " + fmtInr(hit.cash) + "\n" +
        "Portfolio after: " + fmtInr(Number(it.portfolio_after_inr));
      regimeTip.style.display = "block";
      regimeTip.style.left = Math.min(rect.width - 230, Math.max(8, mx + 12)) + "px";
      regimeTip.style.top = Math.max(8, my - 10) + "px";
    });
    regimeCanvas.addEventListener("mouseleave", function() { regimeTip.style.display = "none"; });
  }

  var btnRepInr = document.getElementById("replay-mode-inr");
  var btnRepPct = document.getElementById("replay-mode-pct");
  if (btnRepInr && btnRepPct) {
    btnRepInr.addEventListener("click", function() {
      replayMode = "inr";
      btnRepInr.classList.add("active");
      btnRepPct.classList.remove("active");
      drawRegime();
    });
    btnRepPct.addEventListener("click", function() {
      replayMode = "pct";
      btnRepPct.classList.add("active");
      btnRepInr.classList.remove("active");
      drawRegime();
    });
  }

  // ---- Chart 2: Multi-Horizon Risk Cone ----
  var coneUnit = "pos";
  var coneShowGauss = true;
  var conePoints = [];
  var coneCanvas = document.getElementById("canvas-cone");
  var coneTip = document.getElementById("tip-cone");

  function drawCone() {
    if (!coneCanvas || !DATA.risk_cone || !Array.isArray(DATA.risk_cone.horizons)) return;
    var pack = prepCanvas(coneCanvas);
    var ctx = pack.ctx, w = pack.w, h = pack.h;
    var horizons = DATA.risk_cone.horizons;
    if (!horizons.length) return;

    var startPos = Number(DATA.risk_cone.position_value_inr || 1);
    var startPx = Number(DATA.risk_cone.price_inr || 1);
    var scale = coneUnit === "px" ? (startPx / (startPos || 1)) : 1;
    var startVal = coneUnit === "px" ? startPx : startPos;

    var textCol = cssVar("--text", "#eef2ff");
    var mutedCol = cssVar("--muted", "#9aa9c9");
    var borderCol = cssVar("--border", "#263456");
    var accentCol = cssVar("--accent", "#38bdf8");
    var cautionCol = cssVar("--caution", "#f59e0b");

    var series = [{ label: "Today", p5: startVal, p25: startVal, med: startVal, p75: startVal, p95: startVal, gp5: startVal, gp95: startVal, raw: null }];
    horizons.forEach(function(hz) {
      series.push({
        label: String(hz.plain_label || (hz.months + "M")),
        p5: Number(hz.p5) * scale,
        p25: Number(hz.p25) * scale,
        med: Number(hz.median) * scale,
        p75: Number(hz.p75) * scale,
        p95: Number(hz.p95) * scale,
        gp5: hz.gaussian_p5 != null ? Number(hz.gaussian_p5) * scale : null,
        gp95: hz.gaussian_p95 != null ? Number(hz.gaussian_p95) * scale : null,
        raw: hz
      });
    });

    var allY = [];
    series.forEach(function(pt) {
      allY.push(pt.p5, pt.p95);
      if (coneShowGauss && pt.gp5 != null) allY.push(pt.gp5);
      if (coneShowGauss && pt.gp95 != null) allY.push(pt.gp95);
    });
    var minY = Math.min.apply(null, allY);
    var maxY = Math.max.apply(null, allY);
    var padVal = (maxY - minY) * 0.08 || Math.abs(startVal) * 0.1;
    minY -= padVal; maxY += padVal;

    var padL = 78, padR = 22, padT = 22, padB = 34;
    var plotW = w - padL - padR;
    var plotH = h - padT - padB;
    function xOf(i) { return padL + (i / Math.max(1, series.length - 1)) * plotW; }
    function yOf(v) { return padT + (1 - (v - minY) / Math.max(1e-9, maxY - minY)) * plotH; }

    ctx.clearRect(0, 0, w, h);

    // Horizontal gridlines
    ctx.strokeStyle = borderCol;
    ctx.lineWidth = 1;
    ctx.fillStyle = mutedCol;
    ctx.font = "10.5px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (var g = 0; g <= 4; g++) {
      var gv = minY + ((maxY - minY) * g) / 4;
      var gy = yOf(gv);
      ctx.beginPath();
      ctx.moveTo(padL, gy);
      ctx.lineTo(w - padR, gy);
      ctx.stroke();
      ctx.fillText(fmtInr(gv), padL - 6, gy);
    }

    // Outer cone p5-p95
    ctx.beginPath();
    series.forEach(function(pt, i) { if (i === 0) ctx.moveTo(xOf(i), yOf(pt.p95)); else ctx.lineTo(xOf(i), yOf(pt.p95)); });
    for (var i = series.length - 1; i >= 0; i--) ctx.lineTo(xOf(i), yOf(series[i].p5));
    ctx.closePath();
    ctx.fillStyle = "rgba(56, 189, 248, 0.18)";
    ctx.fill();

    // Inner cone p25-p75
    ctx.beginPath();
    series.forEach(function(pt, i) { if (i === 0) ctx.moveTo(xOf(i), yOf(pt.p75)); else ctx.lineTo(xOf(i), yOf(pt.p75)); });
    for (var j = series.length - 1; j >= 0; j--) ctx.lineTo(xOf(j), yOf(series[j].p25));
    ctx.closePath();
    ctx.fillStyle = "rgba(56, 189, 248, 0.32)";
    ctx.fill();

    // Optional Gaussian dashed overlay
    if (coneShowGauss) {
      ctx.save();
      ctx.setLineDash([5, 4]);
      ctx.strokeStyle = cautionCol;
      ctx.lineWidth = 1.5;
      ["gp95", "gp5"].forEach(function(k) {
        ctx.beginPath();
        var started = false;
        series.forEach(function(pt, idx) {
          if (pt[k] == null) return;
          if (!started) { ctx.moveTo(xOf(idx), yOf(pt[k])); started = true; }
          else ctx.lineTo(xOf(idx), yOf(pt[k]));
        });
        ctx.stroke();
      });
      ctx.restore();
    }

    // Median line
    ctx.strokeStyle = accentCol;
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    series.forEach(function(pt, i) { if (i === 0) ctx.moveTo(xOf(i), yOf(pt.med)); else ctx.lineTo(xOf(i), yOf(pt.med)); });
    ctx.stroke();

    conePoints = [];
    series.forEach(function(pt, i) {
      var x = xOf(i);
      var y = yOf(pt.med);
      ctx.fillStyle = accentCol;
      ctx.beginPath();
      ctx.arc(x, y, 3.5, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = textCol;
      ctx.font = "11px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillText(pt.label, x, h - padB + 10);
      conePoints.push({ x: x, pt: pt, scale: scale });
    });

    ctx.fillStyle = mutedCol;
    ctx.font = "10.5px system-ui, sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText("Dashed amber = Normal-Market model (misses sudden crashes)", padL, 5);
  }

  if (coneCanvas && coneTip) {
    coneCanvas.addEventListener("mousemove", function(ev) {
      if (!conePoints.length) return;
      var rect = coneCanvas.getBoundingClientRect();
      var mx = ev.clientX - rect.left;
      var best = conePoints[0];
      var bestDist = Math.abs(mx - best.x);
      for (var i = 1; i < conePoints.length; i++) {
        var d = Math.abs(mx - conePoints[i].x);
        if (d < bestDist) { bestDist = d; best = conePoints[i]; }
      }
      var pt = best.pt;
      var lines = [pt.label + " (" + (coneUnit === "px" ? "Share ₹" : "Position ₹") + ")"];
      lines.push("High 95th: " + fmtInr(pt.p95));
      lines.push("Middle (Median): " + fmtInr(pt.med));
      lines.push("Low 5th: " + fmtInr(pt.p5));
      if (pt.raw && pt.raw.es95_loss != null) {
        lines.push("Worst-Case Avg Loss: " + fmtInr(Number(pt.raw.es95_loss)));
      }
      coneTip.textContent = lines.join("\n");
      coneTip.style.display = "block";
      coneTip.style.left = Math.min(rect.width - 230, Math.max(8, best.x + 12)) + "px";
      coneTip.style.top = "28px";
    });
    coneCanvas.addEventListener("mouseleave", function() { coneTip.style.display = "none"; });
  }

  var btnConePos = document.getElementById("cone-unit-pos");
  var btnConePx = document.getElementById("cone-unit-px");
  var btnConeGauss = document.getElementById("cone-gauss-toggle");
  if (btnConePos && btnConePx) {
    btnConePos.addEventListener("click", function() {
      coneUnit = "pos";
      btnConePos.classList.add("active");
      btnConePx.classList.remove("active");
      drawCone();
    });
    btnConePx.addEventListener("click", function() {
      coneUnit = "px";
      btnConePx.classList.add("active");
      btnConePos.classList.remove("active");
      drawCone();
    });
  }
  if (btnConeGauss) {
    btnConeGauss.addEventListener("click", function() {
      coneShowGauss = !coneShowGauss;
      btnConeGauss.classList.toggle("active", coneShowGauss);
      drawCone();
    });
  }

  function drawAllCharts() {
    drawRegime();
    drawCone();
  }
  var chapters = Array.from(document.querySelectorAll("details.chapter"));
  var expand = document.getElementById("all-details");
  function allOpen() { return chapters.every(function(item) { return item.open; }); }
  chapters.forEach(function(item) {
    item.addEventListener("toggle", function() {
      expand.textContent = allOpen() ? "Collapse all" : "Show all details";
      if (item.open && item.querySelector("canvas")) drawAllCharts();
    });
  });
  expand.addEventListener("click", function() {
    var open = !allOpen();
    chapters.forEach(function(item) { item.open = open; });
  });
  function openTarget() {
    var target = document.getElementById(location.hash.slice(1));
    var parent = target && target.closest("details.chapter");
    if (parent && !parent.open) {
      parent.open = true;
      target.scrollIntoView();
    }
  }
  window.addEventListener("hashchange", openTarget);
  openTarget();
  window.addEventListener("resize", drawAllCharts);
  drawAllCharts();
})();
"""


def render_research_dashboard(dossier: dict[str, Any]) -> str:
    """Render a self-contained live 2D HTML Stock Research Content Dashboard."""
    d = _as_dict(dossier)
    report = _as_dict(d.get("report"))
    brief = _as_dict(d.get("brief"))
    watch = _as_dict(brief.get("watch_levels"))
    prov = _as_dict(d.get("provenance") or brief.get("provenance"))
    symbol = str(d.get("symbol") or report.get("symbol") or prov.get("symbol") or "STOCK")
    page_title = f"{symbol} — ATLAS AI Stock Research Dashboard"

    client_json = _safe_json_for_script(_client_data_payload(d))

    parts = [
        _render_header(d, report, brief, watch, prov),
        _render_reader(brief, report),
        _chapter("Why did ATLAS reach this view?", _render_decision_section(brief, report, watch),
                 _render_story_section(brief)),
        _chapter("How healthy is the business?", _render_scorecard_section(brief),
                 _render_walkthrough_section(d), _render_metrics_section(d)),
        _chapter("What could move the price?", _render_catalysts_and_levels(brief, watch)),
        _chapter("What could I gain or lose?", _render_simulations_section(d)),
        _chapter("What’s in the news?", _render_news_section(report)),
        _render_footer(d, prov, report),
    ]

    return (
        "<!doctype html>\n"
        '<html lang="en" data-theme="dark">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(page_title)}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '<main class="container">\n'
        + "\n".join(parts)
        + "\n</main>\n"
        f'<script type="application/json" id="atlas-dossier-data">{client_json}</script>\n'
        f"<script>{_JS}</script>\n"
        "</body>\n"
        "</html>\n"
    )


def write_research_dashboard(dossier: dict[str, Any], out_path: str | Path) -> Path:
    """Write the live 2D HTML dashboard to disk, rejecting non-HTML/static image paths."""
    target = Path(out_path)
    suffix = target.suffix.lower()
    if suffix in _FORBIDDEN_SUFFIXES:
        raise ValueError(
            f"Static export '{suffix}' is forbidden; only live '.html' dashboards are allowed."
        )
    if suffix not in (".html", ".htm"):
        raise ValueError(
            f"Unsupported output extension '{suffix or '<none>'}'; expected '.html'."
        )
    html_text = render_research_dashboard(dossier)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html_text, encoding="utf-8")
    return target
