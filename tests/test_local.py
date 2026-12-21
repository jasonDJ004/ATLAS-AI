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


@pytest.mark.parametrize("backend", ["python", pytest.param("rust", marks=native)])
def test_joint_paths(backend):
    from engine.monte_carlo import simulate_many

    rng = np.random.default_rng(33)
    prices = pd.DataFrame(
        np.exp(rng.normal(0, 0.01, (100, 5)).cumsum(0)), columns=list("ABCDE")
    )
    cases = [
        ({"A": 123.4, "B": 54.3}, 11, 0),
        ({"C": 43.5}, 9, 0.3),
        ({"B": 232, "D": 333, "E": 50}, 40, 11.25),
        ({}, 73, 0),
    ]
    options = dict(n=8199, seed=71, months=6)
    joint = simulate_many(cases, prices, backend=backend, **options)
    for (values, cash, fees), result in zip(cases, joint, strict=True):
        expected = simulate(
            values, prices, cash, entry_fees=fees, backend="python", **options
        )
        assert result["backend"] == backend
        for key in (
            "mean",
            "median",
            "initial",
            "probability_loss",
            "es95",
            "p5",
            "p95",
        ):
            assert result[key] == pytest.approx(expected[key], rel=1e-11, abs=1e-9)


@pytest.mark.parametrize("extra", [0, 100])
def test_comparison_cash(extra):
    from engine.what_if import compare

    result = compare(
        {"A": dict(quantity=1, average=50, sector="IT")},
        dict(A=50, B=25, C=20),
        300,
        "B",
        "C",
        150,
        contribution=extra,
        protected=[],
        prices=pd.DataFrame(dict(A=[40, 42, 50], B=[25, 26, 25], C=[24, 21, 20])),
    )
    assert result["current"]["simulation"]["initial"] == 350
    for key in "ABC":
        assert result[key]["simulation"]["initial"] == pytest.approx(350 + extra)
    result["C"]["weights"].clear()
    assert result["current"]["weights"]


@native
def test_native_allocation_guard():
    with pytest.raises(ValueError):
        native_stats.value_batch(
            native_stats.functions("rust")[1], np.ones((2, 3)), np.ones((2, 2))
        )
