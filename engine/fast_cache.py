"""Thread-safe LRU + TTL cache, in-flight deduplication, and plain-English brief.

Pure Python standard library only: zero external packages, zero network calls,
and zero secret handling. Designed for ATLAS-AI's fast equity research pipeline.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
import math
import threading
import time
from typing import Any, TypeVar

T = TypeVar("T")

_MISSING = object()


@dataclass(slots=True)
class _CacheEntry:
    value: Any
    stored_at: float
    expires_at: float


@dataclass(slots=True)
class _InFlight:
    event: threading.Event = field(default_factory=threading.Event)
    owner_tid: int = 0
    value: Any = None
    stored_at: float = 0.0
    error: BaseException | None = None
    has_error: bool = False


class FastTTLCache:
    """Thread-safe OrderedDict LRU + TTL cache with stale-while-revalidate grace."""

    def __init__(self, max_entries: int = 512, default_ttl_s: float = 60.0) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise ValueError("max_entries must be an integer >= 1")
        ttl = float(default_ttl_s)
        if not math.isfinite(ttl) or ttl < 0.0:
            raise ValueError("default_ttl_s must be a finite number >= 0")

        self._max_entries = max_entries
        self._default_ttl_s = ttl
        self._lock = threading.RLock()
        self._items: OrderedDict[Hashable, _CacheEntry] = OrderedDict()
        self._inflight: dict[Hashable, _InFlight] = {}
        self._hits = 0
        self._misses = 0
        self._stale_hits = 0
        self._evictions = 0

    def _get_locked(
        self,
        key: Hashable,
        *,
        allow_stale_s: float = 0.0,
        now: float | None = None,
        count_miss: bool = True,
    ) -> tuple[bool, Any, bool, float]:
        """Look up a key while holding ``self._lock``.

        Returns ``(found, value, is_stale, age_ms)``. Entries expired beyond a
        strict lookup are retained so a later caller with ``allow_stale_s > 0``
        can still serve stale data within its grace window; capacity stays
        strictly bounded by ``max_entries`` via LRU eviction on ``set()``.
        """
        grace = float(allow_stale_s)
        if not math.isfinite(grace) or grace < 0.0:
            raise ValueError("allow_stale_s must be a finite number >= 0")

        entry = self._items.get(key)
        if entry is None:
            if count_miss:
                self._misses += 1
            return False, None, False, 0.0

        ts = time.monotonic() if now is None else now
        age_ms = max(0.0, (ts - entry.stored_at) * 1000.0)

        if ts < entry.expires_at:
            self._items.move_to_end(key)
            self._hits += 1
            return True, entry.value, False, age_ms

        if grace > 0.0 and ts < entry.expires_at + grace:
            self._items.move_to_end(key)
            self._stale_hits += 1
            return True, entry.value, True, age_ms

        if grace > 0.0:
            self._items.pop(key, None)
        if count_miss:
            self._misses += 1
        return False, None, False, age_ms

    def get(self, key: Hashable, *, allow_stale_s: float = 0.0) -> Any | None:
        """Return cached value if fresh, or stale within ``allow_stale_s`` grace."""
        with self._lock:
            found, value, _, _ = self._get_locked(key, allow_stale_s=allow_stale_s)
            return value if found else None

    def probe_fresh(self, key: Hashable) -> Any | None:
        """Fast path before worker dispatch. Only the eventual leader counts a miss."""
        with self._lock:
            found, value, _, _ = self._get_locked(key, count_miss=False)
            return value if found else None

    def set(self, key: Hashable, value: Any, ttl_s: float | None = None) -> None:
        """Insert or update a cached value with LRU eviction over ``max_entries``."""
        ttl = self._default_ttl_s if ttl_s is None else float(ttl_s)
        if not math.isfinite(ttl) or ttl < 0.0:
            raise ValueError("ttl_s must be a finite number >= 0")

        now = time.monotonic()
        entry = _CacheEntry(value=value, stored_at=now, expires_at=now + ttl)
        with self._lock:
            if key in self._items:
                self._items[key] = entry
                self._items.move_to_end(key)
            else:
                self._items[key] = entry
                while len(self._items) > self._max_entries:
                    self._items.popitem(last=False)
                    self._evictions += 1

    def delete(self, key: Hashable) -> bool:
        """Remove ``key`` if present and return whether it existed."""
        with self._lock:
            return self._items.pop(key, _MISSING) is not _MISSING

    def clear(self) -> None:
        """Clear all stored entries (lifetime hit/miss/eviction counters persist)."""
        with self._lock:
            self._items.clear()

    def stats(self) -> dict[str, Any]:
        """Return aggregate cache telemetry without exposing keys or payloads."""
        with self._lock:
            total = self._hits + self._stale_hits + self._misses
            # Both fresh hits and grace-window stale hits avoid recomputation.
            hit_rate_pct = round(((self._hits + self._stale_hits) * 100.0) / total, 2) if total else 0.0
            return {
                "entries": len(self._items),
                "max_entries": self._max_entries,
                "hits": self._hits,
                "misses": self._misses,
                "stale_hits": self._stale_hits,
                "evictions": self._evictions,
                "hit_rate_pct": hit_rate_pct,
            }

    def _call_with_dedup(
        self,
        key: Hashable,
        fn: Callable[[], T],
        *,
        ttl_s: float,
        allow_stale_s: float,
    ) -> tuple[T, dict[str, Any]]:
        """Execute ``cached_call`` with deadlock-free per-key in-flight coalescing."""
        t0 = time.perf_counter()
        tid = threading.get_ident()
        flight: _InFlight | None = None
        is_leader = False

        with self._lock:
            found, value, stale, age_ms = self._get_locked(
                key,
                allow_stale_s=allow_stale_s,
                count_miss=False,
            )
            if found:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return value, {
                    "cache_hit": True,
                    "stale": stale,
                    "age_ms": round(age_ms, 3),
                    "elapsed_ms": round(elapsed_ms, 3),
                }

            existing = self._inflight.get(key)
            if existing is None:
                self._misses += 1
                flight = _InFlight(owner_tid=tid)
                self._inflight[key] = flight
                is_leader = True
            elif existing.owner_tid == tid:
                # Re-entrant same-thread, same-key call: avoid self-deadlock.
                self._misses += 1
                flight = None
            else:
                flight = existing

        if flight is None:
            result = fn()
            self.set(key, result, ttl_s=ttl_s)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return result, {
                "cache_hit": False,
                "stale": False,
                "age_ms": 0.0,
                "elapsed_ms": round(elapsed_ms, 3),
            }

        if is_leader:
            try:
                result = fn()
                stored_at = time.monotonic()
                self.set(key, result, ttl_s=ttl_s)
                flight.value = result
                flight.stored_at = stored_at
            except BaseException as exc:
                flight.error = exc
                flight.has_error = True
                raise
            finally:
                with self._lock:
                    if self._inflight.get(key) is flight:
                        self._inflight.pop(key, None)
                    flight.event.set()

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return result, {
                "cache_hit": False,
                "stale": False,
                "age_ms": 0.0,
                "elapsed_ms": round(elapsed_ms, 3),
            }

        flight.event.wait()
        if flight.has_error and flight.error is not None:
            raise flight.error

        with self._lock:
            self._hits += 1
        age_ms = max(0.0, (time.monotonic() - flight.stored_at) * 1000.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return flight.value, {
            "cache_hit": True,
            "stale": False,
            "age_ms": round(age_ms, 3),
            "elapsed_ms": round(elapsed_ms, 3),
        }


GLOBAL_CACHE = FastTTLCache()


def cached_call(
    key: Hashable,
    fn: Callable[[], T],
    *,
    ttl_s: float = 60.0,
    allow_stale_s: float = 0.0,
    cache: FastTTLCache | None = None,
) -> tuple[T, dict[str, Any]]:
    """Fetch ``key`` from cache or invoke ``fn()`` once and store the result.

    Returns ``(value, meta)`` with keys ``cache_hit``, ``stale``, ``age_ms``,
    and ``elapsed_ms``. When using a ``FastTTLCache`` instance, concurrent
    misses for the same key coalesce onto a single ``fn()`` execution without
    holding the global cache lock during ``fn()``.
    """
    target = GLOBAL_CACHE if cache is None else cache
    if isinstance(target, FastTTLCache):
        return target._call_with_dedup(
            key,
            fn,
            ttl_s=ttl_s,
            allow_stale_s=allow_stale_s,
        )

    t0 = time.perf_counter()
    hit = target.get(key, allow_stale_s=allow_stale_s)
    if hit is not None:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return hit, {
            "cache_hit": True,
            "stale": False,
            "age_ms": 0.0,
            "elapsed_ms": round(elapsed_ms, 3),
        }

    result = fn()
    target.set(key, result, ttl_s=ttl_s)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return result, {
        "cache_hit": False,
        "stale": False,
        "age_ms": 0.0,
        "elapsed_ms": round(elapsed_ms, 3),
    }


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _clean_text(value: Any, *, max_len: int = 120) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= max_len:
        return text
    return text[: max_len - 3].rstrip() + "..."


def _fmt_inr(value: Any, *, decimals: int = 2) -> str:
    num = _finite_float(value)
    if num is None:
        return "N/A"
    sign = "-" if num < 0 else ""
    abs_val = abs(num)
    formatted = f"{abs_val:.{decimals}f}"
    if decimals > 0:
        int_part, frac_part = formatted.split(".")
        frac_suffix = "." + frac_part
    else:
        int_part = formatted
        frac_suffix = ""

    if len(int_part) > 3:
        tail = int_part[-3:]
        head = int_part[:-3]
        groups: list[str] = []
        while len(head) > 2:
            groups.append(head[-2:])
            head = head[:-2]
        if head:
            groups.append(head)
        int_part = ",".join(reversed(groups)) + "," + tail
    return f"{sign}₹{int_part}{frac_suffix}"


def _as_dict(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def compact_plain_brief(report: dict[str, Any]) -> str:
    """Render a beginner-friendly <=10-line plain-English summary for a fast report."""
    data = _as_dict(report)
    symbol = _clean_text(data.get("symbol") or "UNKNOWN", max_len=32)
    mode = _clean_text(data.get("mode") or "quick", max_len=16).upper()
    completed_date = _clean_text(data.get("completed_date") or "date N/A", max_len=24)
    close_str = _fmt_inr(data.get("completed_close"), decimals=2)

    intraday_ref = _finite_float(data.get("intraday_ref"))
    ref_suffix = f" | Indicative price {_fmt_inr(intraday_ref, decimals=2)}" if intraday_ref is not None else ""

    levels = _as_dict(data.get("levels"))
    regime = _as_dict(data.get("regime"))
    judge = _as_dict(data.get("judge"))
    stress = _as_dict(data.get("stress"))
    mc = _as_dict(data.get("mc"))
    plain = _as_dict(data.get("plain_summary"))
    timings = _as_dict(data.get("timings_ms"))
    errors = data.get("errors") if isinstance(data.get("errors"), list) else []

    s1 = _finite_float(levels.get("s1"))
    r1 = _finite_float(levels.get("r1"))
    bars_completed = data.get("bars_completed")
    if s1 is None or r1 is None:
        bar_note = f" (need 21 completed days; got {bars_completed})" if isinstance(bars_completed, int) else ""
        floor_ceil = f"Price Floor (S1): N/A | Price Ceiling (R1): N/A{bar_note}"
    else:
        floor_ceil = f"Price Floor (S1): {_fmt_inr(s1)} | Price Ceiling (R1): {_fmt_inr(r1)}"

    rr = _finite_float(judge.get("reward_risk"))
    rsi = _finite_float(levels.get("rsi14"))
    level_extras: list[str] = []
    if rr is not None:
        level_extras.append(f"Gain vs Drop (R:R): {rr:.2f}x")
    if rsi is not None:
        level_extras.append(f"Speed Meter (RSI 14): {rsi:.1f}")
    levels_line = " | ".join([floor_ceil, *level_extras])

    mood_label = _clean_text(regime.get("plain_label") or regime.get("regime") or "Unavailable", max_len=40)
    mood_score = _finite_float(regime.get("score"))
    mood_conf = _finite_float(regime.get("confidence"))
    mood_parts = [f"Market Mood (Regime): {mood_label}"]
    if mood_score is not None:
        mood_parts.append(f"score {mood_score:+.0f}/100")
    if mood_conf is not None:
        conf_pct = mood_conf * 100.0 if 0.0 <= mood_conf <= 1.0 else mood_conf
        mood_parts.append(f"confidence {conf_pct:.0f}%")
    mood_line = mood_parts[0] if len(mood_parts) == 1 else f"{mood_parts[0]} ({', '.join(mood_parts[1:])})"

    verdict = _clean_text(judge.get("verdict") or "WAIT FOR DATA", max_len=28)
    j_score = _finite_float(judge.get("score"))
    action = _clean_text(judge.get("final_action") or "HOLD", max_len=24)
    judge_note = _clean_text(plain.get("judge_line") or "", max_len=95)
    score_txt = f" ({j_score:.0f}/100)" if j_score is not None else ""
    judge_line = f"Judge Check: {verdict}{score_txt} -> Action: {action}"
    if judge_note:
        judge_line += f" | {judge_note}"

    lines = [
        f"{symbol} ({mode}) | Last Close: {close_str} on {completed_date}{ref_suffix}",
        levels_line,
        mood_line,
        judge_line,
    ]

    headline = _clean_text(plain.get("headline") or "", max_len=120)
    if headline:
        lines.append(f"Plain Take: {headline}")

    top_risks = plain.get("top_risks") if isinstance(plain.get("top_risks"), list) else []
    if top_risks:
        lines.append(f"Main Risk: {_clean_text(top_risks[0], max_len=120)}")

    risk_parts: list[str] = []
    pos_inr = _finite_float(stress.get("position_value_inr"))
    if pos_inr is not None:
        risk_parts.append(f"Position: {_fmt_inr(pos_inr, decimals=0)}")
    fat_tail = _as_dict(mc.get("fat_tail_jump"))
    es99 = None
    for src, k in (
        (fat_tail, "es99_loss"),
        (fat_tail, "es_99_inr"),
        (fat_tail, "es99_loss_inr"),
        (mc, "es99_loss_inr"),
    ):
        es99 = _finite_float(src.get(k))
        if es99 is not None:
            break
    if es99 is not None:
        risk_parts.append(f"Worst-Case Avg Loss (ES 99%): {_fmt_inr(abs(es99), decimals=0)}")
    exit_days = _finite_float(stress.get("exit_days_median"))
    if exit_days is not None:
        risk_parts.append(f"Days to Sell Safely (ADV): {exit_days:.1f}d")
    if risk_parts:
        lines.append("Risk Check: " + " | ".join(risk_parts))

    if errors:
        first_err = _clean_text(errors[0], max_len=90)
        lines.append(f"Data Gaps: {len(errors)} feed issue(s) — {first_err}")

    total_ms = _finite_float(timings.get("total_ms"))
    speed_txt = f"{total_ms:.1f} ms" if total_ms is not None else "N/A"
    provider = _clean_text(data.get("provider") or "unknown source", max_len=30)
    delayed = data.get("delayed")
    delay_default = (
        f"Delayed public quote via {provider}"
        if delayed is not False
        else f"Quote via {provider}"
    )
    delay_note = _clean_text(plain.get("delay_note") or delay_default, max_len=110)
    lines.append(f"Speed: {speed_txt} | Delay Note: {delay_note} | Research only (no orders).")

    return "\n".join(lines[:10])
