import os
from datetime import timedelta
import numpy as np
import pandas as pd
import pytest

from engine import data_provider, native_stats
from engine.monte_carlo import simulate, python_stats
from engine.stream import QuoteMonitor


def test_ticks(monkeypatch):
    clock = data_provider.now()
    monkeypatch.setattr(data_provider, "now", lambda: clock)
    monitor = QuoteMonitor(
        {"A": dict(quantity=2, average=10), "B": dict(quantity=1, average=20)}, cash=30
    )

    def tick(price, age=0):
        return dict(
            price=price,
            source="fixture",
            verified=True,
            timestamp=(clock - timedelta(seconds=age)).isoformat(),
        )

    updates = list(
        monitor.consume(
            [("A", tick(12, 500)), ("B", tick(30, 100)), ("A", tick(100, 600))]
        )
    )
    assert len(updates) == 2 and updates[0]["status"] == "WAIT FOR DATA"
    assert updates[1]["total_inr"] == 84
    for i in range(99, -1, -1):
        monitor.update("A", tick(14, i))
    assert len(monitor.times) <= 4
    assert monitor.snapshot()["unrealized_inr"] == 18
    with pytest.raises(ValueError):
        monitor.update("A", tick(20, 1000))
    clock += timedelta(seconds=850)
    assert monitor.snapshot()["missing_or_stale"] == ["B"]


def test_fallback(monkeypatch):
    monkeypatch.setenv("ATLAS_RUST", "1")

    def unavailable():
        raise OSError

    monkeypatch.setattr(native_stats, "_load", unavailable)
    assert native_stats.accelerated(np.ones(2), 1, "auto") is None
    with pytest.raises(RuntimeError):
        native_stats.accelerated(np.ones(2), 1, "rust")


native = pytest.mark.skipif(
    os.getenv("ATLAS_RUST") != "1" or not native_stats.library_path().exists(),
    reason="Optional Rust library not built",
)


@native
@pytest.mark.parametrize("size", [1, 2, 19, 20, 21, 30, 999, 10000, 1000000])
def test_parity(size):
    xs = np.random.default_rng(size).lognormal(8, 0.2, size)
    expected = python_stats(xs, 3000)
    result = native_stats.accelerated(xs, 3000, "rust")
    assert result == pytest.approx(expected, rel=1e-11, abs=1e-9)


@native
def test_simulation():
    prices = pd.DataFrame(dict(A=[10, 11, 9, 11], B=[20, 22, 18, 22]))
    for values, cash in [({}, 0), ({}, 200), ({"A": 2, "B": 1}, 3)]:
        py = simulate(values, prices, cash, backend="python")
        rust = simulate(values, prices, cash, backend="rust")
        for key, value in py.items():
            if isinstance(value, float):
                assert rust[key] == pytest.approx(value)
            elif key != "backend":
                assert rust[key] == value
