"""Concurrent, TTL-cached, Rust-accelerated fast analysis pipeline for ATLAS-AI.

Research-only. Never places orders, requests secrets, fabricates missing quotes,
or exports static images/PDFs. Uses strictly completed daily bars for prior
20-bar Support/Resistance (Price Floor/Ceiling), volatility, and PIT backtests.
"""

from __future__ import annotations

import argparse
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import math
from pathlib import Path
import threading
import time
from typing import Any, Callable

import numpy as np

from .alerts import evaluate_bars
from .contracts import AtlasDecision, OracleReport, SentinelReport
from .equity_stress import (
    DEFAULT_AHCL_SHOCKS,
    fat_tail_monte_carlo,
    split_bonus_guard,
    stock_stress_matrix,
    strategy_stress_backtest,
)
from .judge import assess_decision
from .market_router import fetch_ohlcv, fetch_quote, normalize_symbol, provider_status
from .native_stats import technical_metrics
from .news_feed import fetch_company_news
from .regime import classify_regime, fetch_india_macro_snapshot

try:
    from .fast_cache import GLOBAL_CACHE, FastTTLCache
except ImportError:  # pragma: no cover - fallback if fast_cache is unavailable

    class FastTTLCache:  # type: ignore[no-redef]
        """Minimal thread-safe TTL+LRU fallback matching engine.fast_cache."""

        def __init__(self, max_entries: int = 512, default_ttl_s: float = 60.0) -> None:
            self._max_entries = max(1, int(max_entries))
            self._default_ttl_s = max(0.0, float(default_ttl_s))
            self._lock = threading.RLock()
            self._store: OrderedDict[str, tuple[float, float, Any]] = OrderedDict()
            self._hits = 0
            self._misses = 0
            self._stale_hits = 0
            self._evictions = 0

        def get(self, key: str, *, allow_stale_s: float = 0.0) -> Any | None:
            now = time.monotonic()
            with self._lock:
                entry = self._store.get(key)
                if entry is None:
                    self._misses += 1
                    return None
                expires_at, _created_at, value = entry
                if now <= expires_at:
                    self._store.move_to_end(key)
                    self._hits += 1
                    return value
                if allow_stale_s > 0.0 and now <= expires_at + allow_stale_s:
                    self._store.move_to_end(key)
                    self._stale_hits += 1
                    return value
                self._store.pop(key, None)
                self._misses += 1
                return None

        def set(self, key: str, value: Any, ttl_s: float | None = None) -> None:
            ttl = self._default_ttl_s if ttl_s is None else max(0.0, float(ttl_s))
            now = time.monotonic()
            with self._lock:
                if key in self._store:
                    self._store.move_to_end(key)
                self._store[key] = (now + ttl, now, value)
                while len(self._store) > self._max_entries:
                    self._store.popitem(last=False)
                    self._evictions += 1

        def stats(self) -> dict[str, Any]:
            with self._lock:
                total = self._hits + self._stale_hits + self._misses
                rate = ((self._hits + self._stale_hits) / total * 100.0) if total else 0.0
                return {
                    "entries": len(self._store),
                    "max_entries": self._max_entries,
                    "hits": self._hits,
                    "misses": self._misses,
                    "stale_hits": self._stale_hits,
                    "evictions": self._evictions,
                    "hit_rate_pct": round(rate, 2),
                }

    GLOBAL_CACHE = FastTTLCache()

IST = timezone(timedelta(hours=5, minutes=30))
VALID_MODES = frozenset({"quick", "standard", "deep"})
FORBIDDEN_EXPORT_EXTS = frozenset({".png", ".jpg", ".jpeg", ".svg", ".pdf"})

_TTL_OHLCV_S = 120.0
_TTL_QUOTE_S = 30.0
_TTL_NEWS_S = 300.0
_TTL_REGIME_S = 300.0
_TTL_FILINGS_S = 300.0
_STALE_GRACE_S = 900.0
_QUOTE_STALE_HOURS = 96.0  # >4 calendar days allows weekends + 1 holiday


def _finite(val: Any) -> float | None:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _round_opt(val: Any, ndigits: int = 2) -> float | None:
    num = _finite(val)
    return round(num, ndigits) if num is not None else None


def _sanitize_json(obj: Any) -> Any:
    """Recursively convert numpy/non-finite/special values into strict JSON types."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (float, np.floating, Decimal)):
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


def _parse_observed_dt(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    raw = ts.strip()
    if not raw:
        return None
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        try:
            return datetime.strptime(raw, "%Y-%m-%d").replace(hour=15, minute=30, tzinfo=IST)
        except ValueError:
            return None
    norm = raw.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(norm)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def _quote_staleness(
    observed_at: str | None,
    *,
    now_ist: datetime,
    explicit_stale: bool = False,
) -> tuple[bool, float | None, str | None]:
    if explicit_stale:
        dt = _parse_observed_dt(observed_at)
        age_h = round(max(0.0, (now_ist - dt).total_seconds() / 3600.0), 1) if dt else None
        return True, age_h, "provider_flagged_stale_quote"
    dt = _parse_observed_dt(observed_at)
    if dt is None:
        return True, None, "missing_quote_timestamp"
    age_h = max(0.0, (now_ist - dt).total_seconds() / 3600.0)
    if age_h > _QUOTE_STALE_HOURS:
        return True, round(age_h, 1), f"stale_quote_{age_h / 24.0:.1f}d_old"
    return False, round(age_h, 1), None


def _clean_bars(
    raw_bars: list[dict[str, Any]] | None,
    *,
    today_ist: str,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Deduplicate, validate, sort bars ascending, and exclude today's intraday bar."""
    if not isinstance(raw_bars, list):
        return [], None
    by_day: dict[str, dict[str, Any]] = {}
    for item in raw_bars:
        if not isinstance(item, dict):
            continue
        day = str(item.get("time") or item.get("date") or "").strip()[:10]
        if len(day) != 10 or day[4] != "-" or day[7] != "-":
            continue
        close = _finite(item.get("close"))
        if close is None or close <= 0.0:
            continue
        high = _finite(item.get("high"))
        low = _finite(item.get("low"))
        op = _finite(item.get("open"))
        vol = _finite(item.get("volume"))
        if high is None or high < close:
            high = max(close, op) if op is not None and op > 0 else close
        if low is None or low <= 0.0 or low > close:
            low = min(close, op) if op is not None and op > 0 else close
        if op is None or op <= 0.0:
            op = close
        volume = vol if vol is not None and vol >= 0.0 else 0.0
        by_day[day] = {
            "time": day,
            "open": float(op),
            "high": float(high),
            "low": float(low),
            "close": float(close),
            "volume": float(volume),
        }

    completed: list[dict[str, Any]] = []
    intraday_bar: dict[str, Any] | None = None
    for day in sorted(by_day):
        bar = by_day[day]
        if day >= today_ist:
            intraday_bar = bar
        else:
            completed.append(bar)
    return completed, intraday_bar


def _ema_python(values: np.ndarray, span: int) -> np.ndarray:
    out = np.full(values.size, np.nan, dtype=np.float64)
    if values.size < span or span <= 0:
        return out
    alpha = 2.0 / (span + 1.0)
    seed_idx = -1
    for i in range(values.size - span + 1):
        window = values[i : i + span]
        if np.all(np.isfinite(window)):
            out[i + span - 1] = float(np.mean(window))
            seed_idx = i + span - 1
            break
    if seed_idx < 0:
        return out
    for i in range(seed_idx + 1, values.size):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def _python_technical_metrics(
    closes: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
) -> dict[str, float | None]:
    """Pure NumPy fallback matching native_stats.technical_metrics when ATLAS_RUST=0."""
    n = closes.size
    if n == 0:
        return {
            k: None
            for k in (
                "sma20",
                "sma50",
                "sma200",
                "rsi14",
                "macd",
                "signal",
                "histogram",
                "lower",
                "upper",
                "atr14",
                "support",
                "resistance",
                "max_drawdown",
            )
        }

    def _sma(win: int) -> float | None:
        return float(np.mean(closes[-win:])) if n >= win else None

    sma20 = _sma(20)
    sma50 = _sma(50)
    sma200 = _sma(200)

    # Wilder RSI(14)
    rsi14: float | None = None
    if n > 14:
        deltas = np.diff(closes)
        gains = np.where(deltas > 0, deltas, 0.0)
        losses = np.where(deltas < 0, -deltas, 0.0)
        avg_gain = float(np.mean(gains[:14]))
        avg_loss = float(np.mean(losses[:14]))
        for i in range(14, deltas.size):
            avg_gain = (avg_gain * 13.0 + float(gains[i])) / 14.0
            avg_loss = (avg_loss * 13.0 + float(losses[i])) / 14.0
        total = avg_gain + avg_loss
        rsi14 = 50.0 if total == 0.0 else (100.0 * avg_gain / total)

    # MACD(12, 26, 9)
    ema12 = _ema_python(closes, 12)
    ema26 = _ema_python(closes, 26)
    macd_arr = ema12 - ema26
    sig_arr = _ema_python(macd_arr, 9)
    macd = float(macd_arr[-1]) if np.isfinite(macd_arr[-1]) else None
    signal = float(sig_arr[-1]) if np.isfinite(sig_arr[-1]) else None
    histogram = (macd - signal) if (macd is not None and signal is not None) else None

    # Bollinger(20, 2)
    lower = upper = None
    if sma20 is not None:
        spread = 2.0 * float(np.std(closes[-20:], ddof=0))
        lower = sma20 - spread
        upper = sma20 + spread

    # Wilder ATR(14)
    atr14: float | None = None
    if n >= 15:
        tr = np.empty(n, dtype=np.float64)
        tr[0] = highs[0] - lows[0]
        prev_c = closes[:-1]
        tr[1:] = np.maximum(
            highs[1:] - lows[1:],
            np.maximum(np.abs(highs[1:] - prev_c), np.abs(lows[1:] - prev_c)),
        )
        atr = float(np.mean(tr[1:15]))
        for i in range(15, n):
            atr = (atr * 13.0 + float(tr[i])) / 14.0
        atr14 = atr

    # Prior 20 completed bars strictly excluding the latest bar
    support = resistance = None
    if n >= 21:
        support = float(np.min(lows[-21:-1]))
        resistance = float(np.max(highs[-21:-1]))

    # Max drawdown (negative decimal ratio, e.g. -0.335)
    running_max = np.maximum.accumulate(closes)
    dd = (closes / running_max) - 1.0
    max_drawdown = float(np.min(dd)) if dd.size else 0.0

    return {
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "rsi14": rsi14,
        "macd": macd,
        "signal": signal,
        "histogram": histogram,
        "lower": lower,
        "upper": upper,
        "atr14": atr14,
        "support": support,
        "resistance": resistance,
        "max_drawdown": max_drawdown,
    }


def _bar_position_label(close: float | None, s1: float | None, r1: float | None) -> tuple[str, str]:
    if close is None or s1 is None or r1 is None:
        return "insufficient_bars", "Need 21 completed daily bars for Price Floor/Ceiling (S1/R1)."
    if r1 == s1:
        return "flat_range", f"Flat prior 20-bar range at ₹{s1:,.2f}."
    if close > r1:
        return "above_resistance", f"Closed above prior 20-bar Ceiling (R1) ₹{r1:,.2f}."
    if close < s1:
        return "below_support", f"Closed below prior 20-bar Floor (S1) ₹{s1:,.2f}."
    if close == s1:
        return "at_support", f"Closed right at prior 20-bar Floor (S1) ₹{s1:,.2f}."
    if close == r1:
        return "at_resistance", f"Closed right at prior 20-bar Ceiling (R1) ₹{r1:,.2f}."
    return "inside_range", f"Inside prior 20-bar range (Floor ₹{s1:,.2f} to Ceiling ₹{r1:,.2f})."


def _build_stress_shocks(
    norm_symbol: str,
    closes: np.ndarray,
    completed_close: float,
    s1: float | None,
    hi52: float | None,
    max_dd: float,
) -> list[dict[str, Any]]:
    """Use AHCL preset shocks for AHCL; derive data-driven shocks for other symbols."""
    if norm_symbol.endswith(":AHCL"):
        return DEFAULT_AHCL_SHOCKS

    rets_1d = np.diff(closes) / closes[:-1] if closes.size >= 2 else np.array([], dtype=np.float64)
    worst_1d = float(np.min(rets_1d)) if rets_1d.size else -0.08
    worst_1d = min(-0.04, max(-0.20, worst_1d))

    worst_20d = -0.20
    if closes.size >= 21:
        r20 = (closes[20:] / closes[:-20]) - 1.0
        if r20.size:
            worst_20d = min(-0.08, max(-0.45, float(np.min(r20))))

    hist_dd = min(-0.10, max(-0.65, float(max_dd)))
    sup_shock = -0.12
    if s1 is not None and completed_close > 0:
        sup_shock = min(-0.05, max(-0.35, (s1 / completed_close) - 1.05))
    upside = 0.15
    if hi52 is not None and completed_close > 0 and hi52 > completed_close:
        upside = min(0.80, (hi52 / completed_close) - 1.0)

    return [
        {"id": "historical_worst_1d", "label": f"Worst 1-day drop ({worst_1d * 100:.1f}%)", "shock": worst_1d, "category": "historical"},
        {"id": "support_20d_break", "label": "Price Floor break + slippage", "shock": sup_shock, "category": "technical"},
        {"id": "two_lower_circuits", "label": "2× sharp −10% down sessions", "shock": -0.19, "category": "technical"},
        {"id": "earnings_miss_derate", "label": "Earnings miss + multiple cut", "shock": -0.22, "category": "fundamental"},
        {"id": "margin_squeeze", "label": "Operating margin squeeze (−400 bps)", "shock": -0.28, "category": "fundamental"},
        {"id": "historical_worst_20d", "label": f"Worst 20-day slide ({worst_20d * 100:.1f}%)", "shock": worst_20d, "category": "historical"},
        {"id": "historical_max_dd", "label": f"Observed peak-to-trough drop ({hist_dd * 100:.1f}%)", "shock": hist_dd, "category": "historical"},
        {"id": "cash_wc_shock", "label": "Weak cash flow / debt squeeze", "shock": -0.35, "category": "fundamental"},
        {"id": "broad_crash_50", "label": "Severe market crash (−50%)", "shock": -0.50, "category": "tail"},
        {"id": "retest_52w_high", "label": "Upside retest of 1Y High", "shock": upside, "category": "upside"},
    ]


def _default_fetch_filings(symbol: str) -> dict[str, Any]:
    """Read local filings RAG index only if it already exists (never creates empty DB)."""
    from .filings_rag import DEFAULT_DB_PATH, UNTRUSTED_DISCLAIMER, FilingIndex, SIGNAL_RULES

    if not DEFAULT_DB_PATH.exists():
        return {
            "symbol": symbol,
            "status": "no_indexed_documents",
            "indexed_documents": 0,
            "indexed_chunks": 0,
            "matched_categories": [],
            "signals": {
                r.key: {
                    "plain_label": r.plain_label,
                    "technical_term": r.technical_term,
                    "severity": r.severity,
                    "count": 0,
                    "status": "not_found_in_indexed_docs",
                    "citations": [],
                }
                for r in SIGNAL_RULES
            },
            "gaps": [
                f"No indexed filings found for {symbol}. Do not assume zero risk — ingest verified NSE/BSE filings first."
            ],
            "injection_warnings": [],
            "plain_summary": f"No local filings are indexed for {symbol} yet, so filing red flags could not be checked.",
            "untrusted_data": True,
            "disclaimer": UNTRUSTED_DISCLAIMER,
        }
    with FilingIndex() as idx:
        return idx.extract_risk_signals(symbol)


def _normalize_news(raw: dict[str, Any] | None) -> tuple[list[dict[str, Any]], str]:
    if not isinstance(raw, dict):
        return [], "none"
    provider = str(raw.get("provider") or "none")
    raw_items = raw.get("articles") if isinstance(raw.get("articles"), list) else []
    items: list[dict[str, Any]] = []
    for art in raw_items:
        if not isinstance(art, dict):
            continue
        title = str(art.get("title") or "").strip()
        if not title:
            continue
        items.append(
            {
                "title": title,
                "source": str(art.get("source") or provider or "external").strip(),
                "published_at": str(art.get("published_at") or "").strip(),
                "url": str(art.get("url") or "").strip(),
                "untrusted_data": True,
            }
        )
    return items, provider


def _normalize_regime(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if "regime" in raw and "plain_label" in raw and "score" in raw:
        out = dict(raw)
    else:
        out = classify_regime(raw)
    out.setdefault("gaps", list(raw.get("gaps") or []))
    out.setdefault("provider", str(raw.get("provider") or "yahoo_public"))
    out.setdefault("source_note", str(raw.get("source_note") or ""))
    return out


def _empty_provider_status() -> dict[str, Any]:
    return {"providers": [], "configured_count": 0, "note": "Provider status unavailable."}


def _fetch_with_cache(
    cache: Any,
    key: str,
    fn: Callable[[], Any],
    *,
    ttl_s: float,
    use_cache: bool,
) -> tuple[Any | None, float, bool, bool, str | None]:
    """Run fn with TTL cache and stale-on-error fallback.

    Returns `(value, elapsed_ms, cache_hit, used_stale_fallback, error_str)`.
    """
    t0 = time.perf_counter()
    if use_cache and cache is not None:
        hit = cache.get(key, allow_stale_s=0.0)
        if hit is not None:
            return hit, round((time.perf_counter() - t0) * 1000.0, 2), True, False, None

    try:
        val = fn()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if val is not None and use_cache and cache is not None:
            cache.set(key, val, ttl_s=ttl_s)
        return val, elapsed_ms, False, False, None
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        if use_cache and cache is not None:
            stale = cache.get(key, allow_stale_s=_STALE_GRACE_S)
            if stale is not None:
                return stale, round((time.perf_counter() - t0) * 1000.0, 2), True, True, err
        return None, round((time.perf_counter() - t0) * 1000.0, 2), False, False, err


def _build_plain_summary(
    *,
    symbol: str,
    completed_close: float | None,
    completed_date: str | None,
    intraday_ref: float | None,
    levels: dict[str, Any],
    regime_info: dict[str, Any] | None,
    news_items: list[dict[str, Any]],
    filings_info: dict[str, Any] | None,
    corp_guard: dict[str, Any],
    judge_info: dict[str, Any],
    delayed: bool,
    provider: str,
    observed_at: str | None,
    stale_reason: str | None,
    stress: dict[str, Any] | None,
    mc: dict[str, Any] | None,
    alerts_list: list[dict[str, Any]],
    errors: list[str],
) -> dict[str, Any]:
    mood = str(regime_info.get("plain_label")) if isinstance(regime_info, dict) else "Unknown Market Mood"
    if completed_close is not None:
        pos_text = str(levels.get("level_note") or "")
        headline = f"{symbol} last completed close ₹{completed_close:,.2f} ({completed_date}) · {pos_text} · Mood: {mood}."
    else:
        headline = f"{symbol} has no usable completed daily close yet · Mood: {mood} · Wait for data."

    parts: list[str] = []
    if completed_close is not None and levels.get("s1") is not None and levels.get("r1") is not None:
        s1 = float(levels["s1"])
        r1 = float(levels["r1"])
        rr = judge_info.get("reward_risk")
        rr_txt = f"Potential Gain vs Drop (R:R) is {rr:.2f}×" if rr is not None else "Gain vs Drop (R:R) unavailable at/below floor"
        parts.append(
            f"Completed close ₹{completed_close:,.2f} sits between Price Floor (S1) ₹{s1:,.2f} and Price Ceiling (R1) ₹{r1:,.2f}. {rr_txt}."
        )
    elif completed_close is not None:
        parts.append(
            f"Completed close ₹{completed_close:,.2f}, but fewer than 21 completed bars exist so Price Floor/Ceiling (S1/R1) are intentionally withheld."
        )
    else:
        parts.append("Daily history is missing, so price levels and swing risk cannot be evaluated safely.")

    if levels.get("ann_vol_pct") is not None:
        parts.append(f"Yearly Price Swing (Annualized Volatility): {levels['ann_vol_pct']:.1f}%.")
    if isinstance(stress, dict) and stress.get("worst_case_loss_inr") is not None:
        parts.append(f"Worst modeled crash drop: −₹{abs(float(stress['worst_case_loss_inr'])):,.0f} on this position size.")
    if isinstance(mc, dict) and isinstance(mc.get("fat_tail_jump"), dict):
        es99 = mc["fat_tail_jump"].get("es99_loss")
        if es99 is not None:
            parts.append(f"Crash-Aware Worst-Case Avg Loss (ES 99%): ₹{float(es99):,.0f} over 1 year.")
    investor_view = " ".join(parts)

    news_count = len(news_items)
    filings_docs = int(filings_info.get("indexed_documents") or 0) if isinstance(filings_info, dict) else 0
    matched_cats = filings_info.get("matched_categories") if isinstance(filings_info, dict) else []
    company_parts = [
        f"{news_count} recent external news item(s) checked (untrusted public data).",
        (
            f"{filings_docs} local filing(s) indexed ({len(matched_cats)} risk/target category hit(s))."
            if filings_docs > 0
            else "No local NSE/BSE filings indexed yet — fundamental risk checks are incomplete."
        ),
    ]
    if corp_guard.get("suspect_corporate_action"):
        company_parts.append("Unadjusted split/bonus price cliff detected — verify corporate actions before relying on history.")
    company_note = " ".join(company_parts)

    verdict = judge_info.get("verdict", "REVISE")
    score = judge_info.get("score", 0)
    action = judge_info.get("final_action", "WAIT FOR DATA")
    conf_pct = round(float(judge_info.get("adjusted_confidence") or 0.0) * 100.0)
    lead_issue = ""
    if judge_info.get("blockers"):
        lead_issue = f" Blocker: {judge_info['blockers'][0]}"
    elif judge_info.get("warnings"):
        lead_issue = f" Note: {judge_info['warnings'][0]}"
    judge_line = f"Judge: {verdict} ({score}/100) · Action: {action} · Confidence: {conf_pct}%.{lead_issue}"

    src_label = f"{provider} ({'delayed / unverified' if delayed else 'verified'})"
    obs_txt = observed_at or "unknown time"
    stale_txt = f" STALE ({stale_reason})." if stale_reason else ""
    intraday_txt = f" Live/intraday reference ₹{intraday_ref:,.2f} kept separate from completed daily bar." if intraday_ref is not None else ""
    delay_note = f"Source: {src_label} · Observed: {obs_txt} · Completed bar: {completed_date or 'none'}.{intraday_txt}{stale_txt} Research only — not trade advice."

    top_risks: list[str] = []
    if stale_reason:
        top_risks.append(f"Stale or missing price timestamp ({stale_reason}) — wait for fresh data.")
    if corp_guard.get("suspect_corporate_action"):
        top_risks.append("Possible unadjusted split/bonus cliff in daily price history.")
    for al in alerts_list:
        if al.get("severity") in {"high", "gap"}:
            top_risks.append(str(al.get("message") or al.get("rule")))
    if isinstance(regime_info, dict) and regime_info.get("regime") in {"stress", "risk_off"}:
        top_risks.append(f"Market Mood is {regime_info.get('plain_label')} (score {regime_info.get('score')}).")
    if isinstance(filings_info, dict):
        sigs = filings_info.get("signals") or {}
        for cat in (filings_info.get("matched_categories") or [])[:2]:
            info = sigs.get(cat) or {}
            if info.get("severity") == "high":
                top_risks.append(f"Filing cue: {info.get('plain_label', cat)} ({info.get('count', 0)} hit(s)).")
    if isinstance(stress, dict) and stress.get("worst_case_loss_inr"):
        top_risks.append(
            f"Tail crash stress ({stress.get('worst_case_id', 'crash')}): −₹{abs(float(stress['worst_case_loss_inr'])):,.0f}."
        )
    if errors:
        top_risks.append(f"{len(errors)} feed/stage warning(s) degraded coverage; verify missing sources.")
    if not top_risks:
        top_risks.append("Delayed public quotes only; verify official NSE/BSE filings and broker prices before acting.")

    return {
        "headline": headline,
        "investor_view": investor_view,
        "company_note": company_note,
        "judge_line": judge_line,
        "delay_note": delay_note,
        "top_risks": top_risks[:5],
    }


def _fallback_compact_brief(report: dict[str, Any]) -> str:
    ps = report.get("plain_summary") or {}
    tm = report.get("timings_ms") or {}
    lv = report.get("levels") or {}
    s1 = f"₹{lv['s1']:,.2f}" if lv.get("s1") is not None else "n/a"
    r1 = f"₹{lv['r1']:,.2f}" if lv.get("r1") is not None else "n/a"
    rg = report.get("regime") or {}
    lines = [
        ps.get("headline") or f"{report.get('symbol')} ({report.get('mode')})",
        f"Price Floor (S1): {s1} | Price Ceiling (R1): {r1} | Yearly Swing: {lv.get('ann_vol_pct', 'n/a')}%",
        f"Market Mood: {rg.get('plain_label', 'Unknown')} | Backend: {report.get('backend', 'python')} | Speed: {tm.get('total_ms', 0):.1f} ms",
        ps.get("judge_line") or "",
        ps.get("delay_note") or "",
    ]
    return "\n".join(line for line in lines if line)


def analyze_fast(
    symbol: str,
    *,
    mode: str = "quick",
    position_value: float = 100_000.0,
    cash: float = 100_000.0,
    protected_symbols: set[str] | frozenset[str] = frozenset(),
    use_cache: bool = True,
    include_news: bool = True,
    include_regime: bool = True,
    include_filings: bool = True,
    cache: Any = None,
    max_workers: int = 5,
    fetcher_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run ATLAS-AI's fast concurrent Indian equity research pipeline."""
    t_total = time.perf_counter()
    mode_norm = str(mode or "quick").strip().lower()
    if mode_norm not in VALID_MODES:
        raise ValueError(f"Unsupported mode {mode!r}; expected one of {sorted(VALID_MODES)}")
    pos_val = max(0.0, float(position_value))
    cash_val = max(0.0, float(cash))
    if not math.isfinite(pos_val) or not math.isfinite(cash_val):
        raise ValueError("position_value and cash must be finite")

    exchange, bare = normalize_symbol(symbol)
    norm_sym = f"{exchange}:{bare}"
    now_ist = datetime.now(timezone.utc).astimezone(IST)
    today_ist = now_ist.date().isoformat()
    active_cache = GLOBAL_CACHE if cache is None else cache
    overrides = fetcher_overrides or {}
    workers = max(1, int(max_workers))

    timings_ms: dict[str, float] = {
        "ohlcv_ms": 0.0,
        "quote_ms": 0.0,
        "news_ms": 0.0,
        "regime_ms": 0.0,
        "filings_ms": 0.0,
        "quant_ms": 0.0,
        "judge_ms": 0.0,
        "total_ms": 0.0,
    }
    cache_hits: dict[str, bool] = {}
    errors: list[str] = []

    ohlcv_fn = overrides.get("ohlcv") or (lambda s: fetch_ohlcv(s, "1Y", use_cache=use_cache))
    quote_fn = overrides.get("quote") or (lambda s: fetch_quote(s))
    news_fn = overrides.get("news") or (lambda s: fetch_company_news(s, days=7, limit=8))
    regime_fn = overrides.get("regime") or (lambda: fetch_india_macro_snapshot())
    filings_fn = overrides.get("filings") or (lambda s: _default_fetch_filings(s))
    status_fn = overrides.get("provider_status") or provider_status

    # Build I/O specs; check fresh cache first so full hits skip thread dispatch overhead.
    tasks: dict[str, tuple[str, Callable[[], Any], float]] = {
        "ohlcv": (f"fast:ohlcv:{norm_sym}:1Y", lambda: ohlcv_fn(norm_sym), _TTL_OHLCV_S),
        "quote": (f"fast:quote:{norm_sym}", lambda: quote_fn(norm_sym), _TTL_QUOTE_S),
    }
    if include_news:
        tasks["news"] = (f"fast:news:{norm_sym}", lambda: news_fn(norm_sym), _TTL_NEWS_S)
    if include_regime:
        tasks["regime"] = ("fast:macro:india", lambda: regime_fn(), _TTL_REGIME_S)
    if include_filings:
        tasks["filings"] = (f"fast:filings:{norm_sym}", lambda: filings_fn(norm_sym), _TTL_FILINGS_S)

    results: dict[str, Any] = {}
    pending: dict[str, tuple[str, Callable[[], Any], float]] = {}

    for name, (key, fn, ttl_s) in tasks.items():
        if use_cache and active_cache is not None:
            t0 = time.perf_counter()
            cached_val = active_cache.get(key, allow_stale_s=0.0)
            if cached_val is not None:
                results[name] = cached_val
                timings_ms[f"{name}_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                cache_hits[name] = True
                continue
        pending[name] = (key, fn, ttl_s)

    if pending:
        with ThreadPoolExecutor(max_workers=min(workers, len(pending))) as pool:
            futures = {
                name: pool.submit(
                    _fetch_with_cache,
                    active_cache,
                    key,
                    fn,
                    ttl_s=ttl_s,
                    use_cache=use_cache,
                )
                for name, (key, fn, ttl_s) in pending.items()
            }
            for name, fut in futures.items():
                val, elapsed_ms, was_hit, used_stale, err = fut.result()
                results[name] = val
                timings_ms[f"{name}_ms"] = elapsed_ms
                cache_hits[name] = was_hit
                if err:
                    suffix = " (used stale cached fallback)" if used_stale else ""
                    errors.append(f"{name}: {err}{suffix}")

    ohlcv_payload = results.get("ohlcv") if isinstance(results.get("ohlcv"), dict) else None
    quote_payload = results.get("quote") if isinstance(results.get("quote"), dict) else None
    news_payload = results.get("news") if isinstance(results.get("news"), dict) else None
    regime_payload = results.get("regime") if isinstance(results.get("regime"), dict) else None
    filings_payload = results.get("filings") if isinstance(results.get("filings"), dict) else None

    if isinstance(ohlcv_payload, dict) and ohlcv_payload.get("errors"):
        errors.extend(f"ohlcv_upstream: {e}" for e in ohlcv_payload["errors"][:3])
    if isinstance(quote_payload, dict) and quote_payload.get("errors"):
        errors.extend(f"quote_upstream: {e}" for e in quote_payload["errors"][:3])
    if isinstance(news_payload, dict) and news_payload.get("errors"):
        errors.extend(f"news_upstream: {e}" for e in news_payload["errors"][:2])

    try:
        prov_status = status_fn()
    except Exception as exc:
        errors.append(f"provider_status: {exc}")
        prov_status = _empty_provider_status()

    news_items, news_provider = _normalize_news(news_payload) if include_news else ([], "disabled")
    regime_info = _normalize_regime(regime_payload) if include_regime else None
    filings_info = filings_payload if include_filings else None

    # ---------- Quant / Completed Bars Stage ----------
    t_quant = time.perf_counter()
    raw_bars = ohlcv_payload.get("bars") if ohlcv_payload else []
    completed_bars, intraday_bar = _clean_bars(raw_bars, today_ist=today_ist)
    bars_completed = len(completed_bars)

    completed_date = completed_bars[-1]["time"] if completed_bars else None
    completed_close = round(completed_bars[-1]["close"], 2) if completed_bars else None

    # Quote / intraday reference handling (never fabricate a live quote)
    quote_price = _finite(quote_payload.get("price")) if quote_payload else None
    if quote_price is not None and quote_price <= 0:
        quote_price = None
    intraday_ref = round(quote_price, 2) if quote_price is not None else (
        round(intraday_bar["close"], 2) if intraday_bar else None
    )

    if quote_payload and quote_price is not None:
        provider = str(quote_payload.get("provider") or "unknown")
        delayed = bool(quote_payload.get("delayed", True))
        verified = bool(quote_payload.get("verified", False))
        observed_at = str(quote_payload.get("observed_at") or "").strip() or None
        explicit_stale = bool(quote_payload.get("stale", False))
    elif ohlcv_payload:
        provider = str(ohlcv_payload.get("provider") or "unknown")
        delayed = bool(ohlcv_payload.get("delayed", True))
        verified = bool(ohlcv_payload.get("verified", False))
        observed_at = str(ohlcv_payload.get("observed_at") or completed_date or "").strip() or None
        explicit_stale = False
    else:
        provider = "none"
        delayed = True
        verified = False
        observed_at = None
        explicit_stale = True

    is_stale, age_hours, stale_reason = _quote_staleness(
        observed_at,
        now_ist=now_ist,
        explicit_stale=explicit_stale,
    )

    # Sparkline (last 90 completed daily bars)
    spark = [
        {"date": b["time"], "close": round(b["close"], 2)}
        for b in completed_bars[-90:]
    ]

    closes = np.array([b["close"] for b in completed_bars], dtype=np.float64)
    highs = np.array([b["high"] for b in completed_bars], dtype=np.float64)
    lows = np.array([b["low"] for b in completed_bars], dtype=np.float64)
    volumes = np.array([b["volume"] for b in completed_bars], dtype=np.float64)

    backend = "python"
    tech: dict[str, float | None] = {}
    if bars_completed > 0:
        native_out = technical_metrics(closes, highs, lows, backend="auto")
        if native_out is not None:
            tech = native_out
            backend = "rust"
        else:
            tech = _python_technical_metrics(closes, highs, lows)
            backend = "python"
    else:
        tech = _python_technical_metrics(closes, highs, lows)

    # Annualized volatility & 1Y observed range
    ann_vol_dec: float | None = None
    ann_vol_pct: float | None = None
    if bars_completed >= 2:
        rets = np.diff(np.log(closes))
        finite_rets = rets[np.isfinite(rets)]
        if finite_rets.size >= 2:
            vol = float(np.std(finite_rets, ddof=1) * math.sqrt(252.0))
            if math.isfinite(vol) and vol > 0.0:
                ann_vol_dec = vol
                ann_vol_pct = round(vol * 100.0, 2)

    lo52 = round(float(np.min(lows)), 2) if bars_completed > 0 else None
    hi52 = round(float(np.max(highs)), 2) if bars_completed > 0 else None

    s1 = _round_opt(tech.get("support")) if bars_completed >= 21 else None
    r1 = _round_opt(tech.get("resistance")) if bars_completed >= 21 else None
    position_code, level_note = _bar_position_label(completed_close, s1, r1)

    max_dd_dec = _finite(tech.get("max_drawdown"))
    levels: dict[str, Any] = {
        "s1": s1,
        "r1": r1,
        "support": s1,
        "resistance": r1,
        "lo52": lo52,
        "hi52": hi52,
        "sma20": _round_opt(tech.get("sma20")) if bars_completed >= 20 else None,
        "sma50": _round_opt(tech.get("sma50")) if bars_completed >= 50 else None,
        "sma200": _round_opt(tech.get("sma200")) if bars_completed >= 200 else None,
        "rsi14": _round_opt(tech.get("rsi14")),
        "macd": _round_opt(tech.get("macd"), 4),
        "signal": _round_opt(tech.get("signal"), 4),
        "histogram": _round_opt(tech.get("histogram"), 4),
        "lower": _round_opt(tech.get("lower")),
        "upper": _round_opt(tech.get("upper")),
        "atr14": _round_opt(tech.get("atr14")),
        "max_drawdown_pct": round(max_dd_dec * 100.0, 2) if max_dd_dec is not None else None,
        "ann_vol_pct": ann_vol_pct,
        "sufficient_bars": bars_completed >= 21,
        "bars_used": bars_completed,
        "position": position_code,
        "level_note": level_note,
    }

    corp_guard = split_bonus_guard(closes.tolist()) if bars_completed >= 2 else {
        "flagged_count": 0,
        "suspect_corporate_action": False,
        "flags": [],
    }

    alert_res = evaluate_bars(
        norm_sym,
        completed_bars,
        observed_at=observed_at or completed_date,
        provider=provider,
        delayed=delayed,
        current_price=completed_close,
    )
    alerts_list = list(alert_res.get("alerts") or [])

    # Turnover estimate for exit-days sizing (strictly from completed bars with volume > 0)
    median_turnover_inr: float | None = None
    min_turnover_inr: float | None = None
    if bars_completed >= 5:
        turn_window = (closes * volumes)[-20:]
        pos_turn = turn_window[turn_window > 0]
        if pos_turn.size >= 5:
            median_turnover_inr = float(np.median(pos_turn))
            min_turnover_inr = float(np.min(pos_turn))

    stress_out: dict[str, Any] | None = None
    mc_out: dict[str, Any] | None = None
    backtest_out: dict[str, Any] | None = None

    if mode_norm in {"standard", "deep"} and completed_close is not None and pos_val > 0.0:
        shocks = _build_stress_shocks(
            norm_sym,
            closes,
            completed_close,
            s1,
            hi52,
            max_dd_dec if max_dd_dec is not None else -0.25,
        )
        stress_out = stock_stress_matrix(
            norm_sym,
            pos_val,
            cash=cash_val,
            shocks=shocks,
            median_daily_turnover_inr=median_turnover_inr,
            min_daily_turnover_inr=min_turnover_inr,
            backend="auto",
        )
        if stress_out.get("backend") == "rust":
            backend = "rust"

        mc_paths = 10_000 if mode_norm == "standard" else 100_000
        if ann_vol_dec is not None and ann_vol_dec > 0.0:
            mc_out = fat_tail_monte_carlo(
                completed_close,
                ann_vol_dec,
                position_value=pos_val,
                paths=mc_paths,
                seed=42,
                backend="auto",
            )
            if mc_out.get("backend") == "rust":
                backend = "rust"

        if bars_completed >= 25:
            backtest_out = strategy_stress_backtest(
                closes.tolist(),
                initial_capital=pos_val,
                sma_window=20,
                backend="auto",
            )

    timings_ms["quant_ms"] = round((time.perf_counter() - t_quant) * 1000.0, 2)

    # ---------- Contracts & Judge Stage ----------
    t_judge = time.perf_counter()
    stale_flags: list[str] = []
    if bars_completed == 0:
        stale_flags.append("missing_completed_bars")
    if is_stale and stale_reason:
        stale_flags.append(stale_reason)

    oracle_gaps: list[str] = []
    sentinel_gaps: list[str] = []
    if bars_completed < 21:
        oracle_gaps.append(
            f"Only {bars_completed} completed daily bar(s) available; need >=21 for prior 20-bar Price Floor/Ceiling."
        )
    if quote_payload is None:
        oracle_gaps.append("Direct quote unavailable; using completed bar close as reference only.")
    if include_news and news_payload is None:
        oracle_gaps.append("Company news feed unavailable.")
    if include_regime and isinstance(regime_info, dict) and regime_info.get("missing_inputs"):
        oracle_gaps.append(
            f"Macro mood missing {len(regime_info['missing_inputs'])} input(s): {', '.join(regime_info['missing_inputs'])}."
        )
    if include_filings and (not filings_info or int(filings_info.get("indexed_documents") or 0) == 0):
        sentinel_gaps.append("No local NSE/BSE filings indexed; governance/debt/pledge checks pending.")
    if median_turnover_inr is None:
        sentinel_gaps.append("Volume turnover unavailable for exit-day liquidity estimate.")
    if errors:
        oracle_gaps.append(f"{len(errors)} stage/upstream error(s) encountered during fetch.")

    oracle_events: list[dict[str, Any]] = [
        {
            "title": art["title"],
            "source": art["source"],
            "date": art["published_at"],
            "url": art["url"],
            "untrusted_data": True,
        }
        for art in news_items[:5]
    ]
    levels_20_contract = (
        {
            "support": s1,
            "resistance": r1,
            "close": completed_close,
            "date": completed_date,
            "window": 20,
            "position": position_code,
        }
        if (s1 is not None and r1 is not None and completed_close is not None)
        else None
    )

    oracle_conf = 0.72 if (bars_completed >= 21 and not stale_flags) else (0.35 if bars_completed > 0 else 0.1)
    if delayed and not verified:
        oracle_conf = min(oracle_conf, 0.70)

    oracle_report = OracleReport(
        as_of=observed_at or completed_date or now_ist.isoformat(),
        events=oracle_events,
        peer_stats=None,
        levels_20=levels_20_contract,
        stale_flags=stale_flags,
        gaps=oracle_gaps,
        confidence=oracle_conf,
        valuation_models=None,
        provenance="broker_verified" if verified else "public_delayed",
    )

    threats: list[dict[str, Any]] = []
    if corp_guard.get("suspect_corporate_action"):
        threats.append(
            {
                "category": "corporate_action_cliff",
                "severity": "high",
                "summary": f"{corp_guard['flagged_count']} unadjusted split/bonus cliff(s) detected in price history.",
            }
        )
    if isinstance(regime_info, dict) and regime_info.get("regime") in {"stress", "risk_off"}:
        threats.append(
            {
                "category": "macro_regime",
                "severity": "high" if regime_info["regime"] == "stress" else "medium",
                "summary": f"Market Mood is {regime_info.get('plain_label')} (score {regime_info.get('score')}).",
            }
        )
    if levels.get("ann_vol_pct") is not None and float(levels["ann_vol_pct"]) >= 45.0:
        threats.append(
            {
                "category": "volatility",
                "severity": "high",
                "summary": f"High Yearly Price Swing ({levels['ann_vol_pct']:.1f}% annualized volatility).",
            }
        )
    if isinstance(filings_info, dict):
        sigs = filings_info.get("signals") or {}
        for cat in filings_info.get("matched_categories") or []:
            if len(threats) >= 5:
                break
            info = sigs.get(cat) or {}
            if info.get("severity") == "high":
                threats.append(
                    {
                        "category": cat,
                        "severity": "high",
                        "summary": f"{info.get('plain_label', cat)}: {info.get('count', 0)} dated filing citation(s).",
                    }
                )
    if isinstance(stress_out, dict) and len(threats) < 5:
        threats.append(
            {
                "category": "tail_stress",
                "severity": "medium",
                "summary": f"Worst modeled scenario ({stress_out['worst_case_id']}): −₹{abs(float(stress_out['worst_case_loss_inr'])):,.0f}.",
            }
        )
    if len(threats) < 5 and stale_flags:
        threats.append(
            {
                "category": "stale_data",
                "severity": "high",
                "summary": f"Price data freshness check failed: {', '.join(stale_flags)}.",
            }
        )
    threats = threats[:5]

    total_pf = pos_val + cash_val
    sentinel_exposure = {
        "symbol": norm_sym,
        "position_value_inr": round(pos_val, 2),
        "cash_inr": round(cash_val, 2),
        "weight_pct": round((pos_val / total_pf) * 100.0, 2) if total_pf > 0 else 0.0,
        "exit_days_median": stress_out.get("exit_days_median") if isinstance(stress_out, dict) else None,
    }
    mitigations = [
        "Verify current price and filings on NSE/BSE before acting.",
        "Keep position sizing capped against worst modeled crash loss.",
    ]
    if corp_guard.get("suspect_corporate_action"):
        mitigations.append("Adjust historical prices for splits/bonuses before trusting support/resistance.")

    sentinel_report = SentinelReport(
        as_of=observed_at or completed_date or now_ist.isoformat(),
        threats=threats,
        exposure=sentinel_exposure,
        vetoes=[],
        gaps=sentinel_gaps,
        confidence=0.68 if not sentinel_gaps else 0.50,
        mitigations=mitigations,
        forensic_flags=list(corp_guard.get("flags") or []),
        provenance="broker_verified" if verified else "public_delayed",
    )

    is_protected = bare.upper() in {s.split(":")[-1].upper() for s in protected_symbols}
    if stale_flags:
        proposed_action = "WAIT FOR DATA"
    elif is_protected:
        proposed_action = "HOLD"
    else:
        proposed_action = "WATCHLIST"

    review_date = (now_ist.date() + timedelta(days=30)).isoformat()
    rationale = (
        f"Fast {mode_norm} scan of {norm_sym} as of {completed_date or 'n/a'} "
        f"(close ₹{completed_close:,.2f}; {position_code}). Research-only review; no trade forced."
        if completed_close is not None
        else f"Fast {mode_norm} scan of {norm_sym} lacks usable completed daily bars."
    )
    bull_case = (
        f"Holds above Price Floor (S1) ₹{s1:,.2f} toward Ceiling (R1) ₹{r1:,.2f} if earnings and filings stay clean."
        if (s1 is not None and r1 is not None)
        else "Needs >=21 completed bars plus verified filings to establish upside case."
    )
    bear_case = (
        f"Break below Price Floor (S1) ₹{s1:,.2f} or adverse macro/filing shock widens downside."
        if s1 is not None
        else "Limited trading history and missing filings create unpriced downside risk."
    )
    invalidation = (
        f"Re-evaluate if completed close drops below ₹{s1:,.2f}, fresh filings reveal debt/dilution risk, or quotes stay stale."
        if s1 is not None
        else "Re-evaluate once >=21 completed daily bars and verified current quotes are available."
    )

    decision_contract = AtlasDecision(
        symbol=norm_sym,
        action=proposed_action,
        confidence=0.58 if not stale_flags else 0.25,
        rationale=rationale,
        bull_case=bull_case,
        bear_case=bear_case,
        disagreements=[],
        invalidation=invalidation,
        review_date=review_date,
        provenance_summary={
            "price": "broker_verified" if verified else "public_delayed",
            "news": "external_untrusted" if include_news else "disabled",
            "filings": "local_index" if include_filings else "disabled",
        },
    )

    judge_verdict = assess_decision(
        decision_contract,
        sentinel_report,
        oracle_report,
        protected_symbols=protected_symbols,
        current_price=completed_close,
        support=s1,
        resistance=r1,
        delayed_data=delayed,
    )
    judge_info = judge_verdict.to_dict()
    timings_ms["judge_ms"] = round((time.perf_counter() - t_judge) * 1000.0, 2)

    plain_summary = _build_plain_summary(
        symbol=norm_sym,
        completed_close=completed_close,
        completed_date=completed_date,
        intraday_ref=intraday_ref,
        levels=levels,
        regime_info=regime_info,
        news_items=news_items,
        filings_info=filings_info,
        corp_guard=corp_guard,
        judge_info=judge_info,
        delayed=delayed,
        provider=provider,
        observed_at=observed_at,
        stale_reason=stale_reason,
        stress=stress_out,
        mc=mc_out,
        alerts_list=alerts_list,
        errors=errors,
    )

    timings_ms["total_ms"] = round((time.perf_counter() - t_total) * 1000.0, 2)
    cache_stats = active_cache.stats() if (active_cache is not None and hasattr(active_cache, "stats")) else {}

    report: dict[str, Any] = {
        "symbol": norm_sym,
        "mode": mode_norm,
        "backend": backend,
        "observed_at": observed_at,
        "completed_date": completed_date,
        "completed_close": completed_close,
        "intraday_ref": intraday_ref,
        "provider": provider,
        "delayed": delayed,
        "verified": verified,
        "stale": is_stale,
        "quote_age_hours": age_hours,
        "bars_completed": bars_completed,
        "spark": spark,
        "levels": levels,
        "regime": regime_info,
        "stress": stress_out,
        "mc": mc_out,
        "backtest": backtest_out,
        "news": news_items,
        "news_provider": news_provider,
        "filings": filings_info,
        "corporate_action_guard": corp_guard,
        "alerts": alerts_list,
        "oracle": oracle_report.to_dict(),
        "sentinel": sentinel_report.to_dict(),
        "decision": judge_info.get("decision"),
        "judge": judge_info,
        "plain_summary": plain_summary,
        "timings_ms": timings_ms,
        "cache_hits": cache_hits,
        "cache_stats": cache_stats,
        "provider_status": prov_status,
        "errors": errors,
        "quote": {
            "price": round(quote_price, 2) if quote_price is not None else None,
            "observed_at": str(quote_payload.get("observed_at") or "").strip() if quote_payload else None,
            "provider": str(quote_payload.get("provider") or "none") if quote_payload else "none",
            "delayed": bool(quote_payload.get("delayed", True)) if quote_payload else True,
            "verified": bool(quote_payload.get("verified", False)) if quote_payload else False,
            "stale": is_stale,
            "age_hours": age_hours,
        },
        "research_only": True,
    }
    clean = _sanitize_json(report)
    # Fail loudly in-module if anything ever violates strict JSON (NaN/Inf).
    json.dumps(clean, allow_nan=False)
    return clean


def _validate_html_out_path(out_path: str | Path) -> Path:
    path = Path(out_path)
    ext = path.suffix.lower()
    if ext in FORBIDDEN_EXPORT_EXTS:
        raise ValueError(
            f"Static export format {ext!r} is disallowed by ATLAS policy; write a live .html dashboard instead."
        )
    if ext not in {".html", ".htm"}:
        raise ValueError(f"Expected .html output path, got {str(path)!r}")
    return path


def _export_html(report: dict[str, Any], out_path: str | Path) -> Path:
    target = _validate_html_out_path(out_path)
    from .fast_dashboard import render_fast_dashboard

    html_text = render_fast_dashboard(report)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html_text, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m engine.fast_pipeline",
        description="ATLAS-AI fast concurrent Indian equity research pipeline (research only).",
    )
    parser.add_argument("symbol", help="Exchange-qualified symbol, e.g. NSE:AHCL")
    parser.add_argument("--mode", choices=sorted(VALID_MODES), default="quick", help="Analysis depth (default: quick)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print full strict JSON output")
    parser.add_argument("--html", dest="html_out", default=None, help="Write interactive 2D HTML dashboard to OUT.html")
    parser.add_argument("--no-cache", action="store_true", help="Bypass TTL caches for fresh fetches")
    parser.add_argument("--portfolio", type=float, default=200_000.0, help="Total portfolio INR (split 50/50 position/cash)")
    parser.add_argument("--position", type=float, default=None, help="Optional override for position size INR")
    parser.add_argument("--cash", type=float, default=None, help="Optional override for cash buffer INR")
    args = parser.parse_args(argv)

    if args.html_out is not None:
        _validate_html_out_path(args.html_out)

    pos_val = args.portfolio * 0.5 if args.position is None else args.position
    cash_val = args.portfolio * 0.5 if args.cash is None else args.cash

    report = analyze_fast(
        args.symbol,
        mode=args.mode,
        position_value=pos_val,
        cash=cash_val,
        use_cache=not args.no_cache,
    )

    if args.html_out is not None:
        _export_html(report, args.html_out)

    if args.as_json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        try:
            from .fast_cache import compact_plain_brief

            print(compact_plain_brief(report))
        except ImportError:
            print(_fallback_compact_brief(report))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
