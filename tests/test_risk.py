"""Entirely synthetic fixtures."""

import numpy as np
import pandas as pd
import pytest
from engine.risk_analysis import risk, score, liquidity, tail
from engine.stress_testing import stress
from engine.monte_carlo import simulate


@pytest.fixture
def closes():
    a = [100.0, 110.0, 88.0, 92.0, 91.0]
    return pd.DataFrame(dict(A=a, B=a, NIFTY=a))


def test_measures(closes):
    result = risk(dict(A=750, B=250), closes)
    assert result["beta"] == pytest.approx(1)
    assert result["correlation"]["A"]["B"] == pytest.approx(1)
    assert result["contribution"]["A"] == pytest.approx(0.75)
    assert result["es95"] == pytest.approx(200)
    assert result["max_drawdown"] == pytest.approx(-0.2)
    assert tail([1, 2, 3], 0.5)[1] == pytest.approx(8 / 3)
    assert liquidity(dict(A=100, B=10), dict(A=200)) == dict(A=5, B=None)


def test_missing(closes):
    with pytest.raises(ValueError):
        risk(dict(C=100), closes)
    closes.loc[1, "A"] = np.nan
    with pytest.raises(ValueError):
        simulate(dict(A=100), closes)


def test_scenarios(closes):
    a = simulate(dict(A=100), closes)
    assert simulate(dict(A=100), closes) == a
    assert simulate(dict(B=100), closes)["median"] == pytest.approx(a["median"])
    assert simulate({}, closes, cash=100)["probability_loss"] == 0
    assert simulate(dict(A=100), closes, seed=12) != a
    assert a["p5"] <= a["median"] <= a["p95"]


def test_shocks():
    results = stress(dict(A=750, B=250), dict(A="Bank", B="IT"), 500)
    assert len(results) == 11
    assert results["market_30"]["loss_fraction"] == pytest.approx(0.2)
    assert results["largest"]["loss"] == 225
    assert results["sector"]["loss"] == 300
    assert results["inr"]["loss"] == 27.5


def test_heuristic():
    result = score(dict(X=90), dict(X=8, Y=2))
    assert result == dict(score=82, confidence=0.8, category="Very High", missing=["Y"])
    assert score({}, dict(X=1))["score"] is None
