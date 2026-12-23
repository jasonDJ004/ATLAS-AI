"""Offline unit tests for engine.fast_cache."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
from unittest.mock import patch

import pytest

from engine.fast_cache import FastTTLCache, GLOBAL_CACHE, cached_call, compact_plain_brief


def test_set_get_hit_miss_delete_clear_and_none_value() -> None:
    cache = FastTTLCache(max_entries=4, default_ttl_s=30.0)

    assert cache.get("missing") is None
    assert cache.delete("missing") is False

    cache.set("k1", {"secret_payload": "do-not-leak-me"})
    cache.set("k_none", None)

    assert cache.get("k1") == {"secret_payload": "do-not-leak-me"}
    assert cache.get("k_none") is None  # valid stored None still counts as a hit

    st = cache.stats()
    assert st["entries"] == 2
    assert st["max_entries"] == 4
    assert st["hits"] == 2
    assert st["misses"] == 1
    assert st["stale_hits"] == 0
    assert st["evictions"] == 0
    assert st["hit_rate_pct"] == pytest.approx(66.67, abs=0.01)

    # stats() must never leak keys or cached payloads.
    serialized_stats = json.dumps(st)
    assert "k1" not in serialized_stats
    assert "secret_payload" not in serialized_stats
    assert "do-not-leak-me" not in serialized_stats

    assert cache.delete("k_none") is True
    assert cache.delete("k_none") is False
    assert cache.stats()["entries"] == 1

    cache.clear()
    assert cache.stats()["entries"] == 0
    assert cache.get("k1") is None


def test_ttl_expiration_and_stale_while_revalidate_grace() -> None:
    now = [100.0]
    with patch("engine.fast_cache.time.monotonic", side_effect=lambda: now[0]):
        cache = FastTTLCache(max_entries=10, default_ttl_s=10.0)
        cache.set("quote:NSE:AHCL", {"price": 123.45}, ttl_s=10.0)

        # Fresh hit
        now[0] = 105.0
        assert cache.get("quote:NSE:AHCL") == {"price": 123.45}

        # Expired on strict read (retained for future stale-while-revalidate caller)
        now[0] = 112.0
        assert cache.get("quote:NSE:AHCL") is None

        # Within stale grace window (expires_at=110, grace=5 -> valid until 115)
        assert cache.get("quote:NSE:AHCL", allow_stale_s=5.0) == {"price": 123.45}

        # Beyond grace window -> evicted and counted as miss
        now[0] = 116.0
        assert cache.get("quote:NSE:AHCL", allow_stale_s=5.0) is None

        st = cache.stats()
        assert st["hits"] == 1
        assert st["stale_hits"] == 1
        assert st["misses"] == 2
        assert st["entries"] == 0
        assert st["hit_rate_pct"] == pytest.approx(50.0, abs=0.01)


def test_ttl_zero_expires_immediately() -> None:
    cache = FastTTLCache(max_entries=4, default_ttl_s=0.0)
    cache.set("ephemeral", 42)
    assert cache.get("ephemeral") is None
    assert cache.get("ephemeral", allow_stale_s=1.0) == 42


def test_lru_eviction_order_and_update_refreshes_recency() -> None:
    cache = FastTTLCache(max_entries=2, default_ttl_s=60.0)
    cache.set("a", 1)
    cache.set("b", 2)

    # Touch "a" so "b" becomes least recently used.
    assert cache.get("a") == 1
    cache.set("c", 3)

    assert cache.get("b") is None
    assert cache.get("a") == 1
    assert cache.get("c") == 3

    # Overwriting "a" refreshes it so "c" is evicted next.
    cache.set("a", 10)
    cache.set("d", 4)
    assert cache.get("c") is None
    assert cache.get("a") == 10
    assert cache.get("d") == 4

    st = cache.stats()
    assert st["entries"] == 2
    assert st["evictions"] == 2


def test_thread_safety_under_16_concurrent_threads() -> None:
    cache = FastTTLCache(max_entries=32, default_ttl_s=30.0)
    errors: list[BaseException] = []

    def worker(tid: int) -> None:
        try:
            for i in range(150):
                key = f"k{(tid + i) % 48}"
                cache.set(key, {"tid": tid, "i": i}, ttl_s=30.0)
                val = cache.get(key)
                if val is not None:
                    assert isinstance(val, dict)
                if i % 17 == 0:
                    cache.delete(key)
                if i % 29 == 0:
                    st = cache.stats()
                    assert st["entries"] <= 32
                    assert st["max_entries"] == 32
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(worker, range(16)))

    assert not errors
    st = cache.stats()
    assert st["entries"] <= 32
    assert st["hits"] + st["stale_hits"] + st["misses"] > 0
    assert 0.0 <= st["hit_rate_pct"] <= 100.0


def test_cached_call_hit_miss_stale_and_timing_metadata() -> None:
    cache = FastTTLCache(max_entries=8, default_ttl_s=10.0)
    calls = 0

    def compute() -> dict[str, int]:
        nonlocal calls
        calls += 1
        time.sleep(0.015)
        return {"value": calls * 10}

    val1, meta1 = cached_call("item", compute, ttl_s=0.05, cache=cache)
    assert val1 == {"value": 10}
    assert meta1["cache_hit"] is False
    assert meta1["stale"] is False
    assert meta1["age_ms"] == 0.0
    assert meta1["elapsed_ms"] >= 10.0

    val2, meta2 = cached_call("item", compute, ttl_s=0.05, cache=cache)
    assert val2 == {"value": 10}
    assert meta2["cache_hit"] is True
    assert meta2["stale"] is False
    assert meta2["age_ms"] >= 0.0
    assert meta2["elapsed_ms"] >= 0.0
    assert calls == 1

    time.sleep(0.07)
    val3, meta3 = cached_call("item", compute, ttl_s=0.05, allow_stale_s=2.0, cache=cache)
    assert val3 == {"value": 10}
    assert meta3["cache_hit"] is True
    assert meta3["stale"] is True
    assert meta3["age_ms"] >= 50.0
    assert calls == 1

    # Strict call after expiry recomputes.
    val4, meta4 = cached_call("item", compute, ttl_s=1.0, allow_stale_s=0.0, cache=cache)
    assert val4 == {"value": 20}
    assert meta4["cache_hit"] is False
    assert meta4["stale"] is False
    assert calls == 2


def test_cached_call_inflight_dedup_and_error_propagation() -> None:
    cache = FastTTLCache(max_entries=8, default_ttl_s=30.0)
    lock = threading.Lock()
    calls = 0
    started = threading.Event()

    def slow_fn() -> str:
        nonlocal calls
        with lock:
            calls += 1
        started.set()
        time.sleep(0.05)
        return "coalesced-result"

    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(cached_call, "shared", slow_fn, ttl_s=30.0, cache=cache) for _ in range(12)]
        results = [f.result(timeout=5.0) for f in futs]

    assert calls == 1
    assert all(val == "coalesced-result" for val, _ in results)
    assert sum(1 for _, m in results if m["cache_hit"] is False) == 1
    assert sum(1 for _, m in results if m["cache_hit"] is True) == 11

    # Failed leader must not poison the cache or wedge followers.
    def boom() -> str:
        raise RuntimeError("upstream down")

    with pytest.raises(RuntimeError, match="upstream down"):
        cached_call("bad", boom, cache=cache)
    assert cache.get("bad") is None
    val, meta = cached_call("bad", lambda: "recovered", cache=cache)
    assert val == "recovered"
    assert meta["cache_hit"] is False


def test_cached_call_reentrant_same_key_no_deadlock() -> None:
    cache = FastTTLCache(max_entries=4, default_ttl_s=30.0)
    depth = [0]

    def nested() -> int:
        depth[0] += 1
        if depth[0] == 1:
            inner, _ = cached_call("reent", nested, cache=cache)
            return inner + 1
        return 41

    val, meta = cached_call("reent", nested, cache=cache)
    assert val == 42
    assert meta["cache_hit"] is False


def test_global_cache_and_validation() -> None:
    assert isinstance(GLOBAL_CACHE, FastTTLCache)
    assert GLOBAL_CACHE.stats()["max_entries"] >= 1

    with pytest.raises(ValueError):
        FastTTLCache(max_entries=0)
    with pytest.raises(ValueError):
        FastTTLCache(max_entries=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        FastTTLCache(default_ttl_s=-1.0)
    with pytest.raises(ValueError):
        FastTTLCache().set("x", 1, ttl_s=float("nan"))
    with pytest.raises(ValueError):
        FastTTLCache().get("x", allow_stale_s=-0.1)


def test_compact_plain_brief_full_and_minimal_reports() -> None:
    report = {
        "symbol": "NSE:AHCL",
        "mode": "standard",
        "completed_date": "2026-12-22",
        "completed_close": 1245.50,
        "intraday_ref": 1252.00,
        "provider": "yahoo_public",
        "delayed": True,
        "bars_completed": 248,
        "levels": {"s1": 1180.0, "r1": 1340.0, "rsi14": 54.2},
        "regime": {"plain_label": "Calm / Risk-On", "regime": "risk_on", "score": 32, "confidence": 0.78},
        "judge": {"verdict": "APPROVE_WITH_WARNINGS", "score": 74, "final_action": "WATCHLIST", "reward_risk": 1.44},
        "stress": {"position_value_inr": 100000.0, "exit_days_median": 2.3},
        "mc": {"fat_tail_jump": {"es99_loss": 41250.0}},
        "plain_summary": {
            "headline": "Price sits mid-channel with healthy trend.\nInjected fake line should flatten.",
            "judge_line": "Wait near floor for better upside vs drop.",
            "delay_note": "Public delayed feed (~15m); not broker-verified.",
            "top_risks": ["Thin volume on sharp down days"],
        },
        "timings_ms": {"total_ms": 142.8},
        "errors": ["news_feed timeout"],
    }

    brief = compact_plain_brief(report)
    lines = brief.splitlines()
    assert 1 <= len(lines) <= 10
    assert "NSE:AHCL" in brief
    assert "₹1,245.50" in brief
    assert "₹1,180.00" in brief
    assert "₹1,340.00" in brief
    assert "Price Floor (S1)" in brief
    assert "Price Ceiling (R1)" in brief
    assert "Market Mood (Regime): Calm / Risk-On" in brief
    assert "APPROVE_WITH_WARNINGS" in brief
    assert "₹41,250" in brief
    assert "142.8 ms" in brief
    assert "delayed" in brief.lower()
    assert "Research only" in brief

    # Minimal report with NaN/missing values must stay clean and <=10 lines.
    minimal = compact_plain_brief(
        {
            "symbol": "NSE:NEWIPO",
            "mode": "quick",
            "completed_close": float("nan"),
            "bars_completed": 8,
            "levels": {"s1": None, "r1": None},
        }
    )
    min_lines = minimal.splitlines()
    assert 1 <= len(min_lines) <= 10
    assert "nan" not in minimal.lower()
    assert "need 21 completed days; got 8" in minimal
