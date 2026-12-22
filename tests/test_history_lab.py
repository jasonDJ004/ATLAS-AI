"""Reproducible fictional prices and supervised quote streams only."""

import asyncio
from datetime import datetime, timedelta
import json

import numpy as np
import pandas as pd
import pytest

from engine import data_provider, history_lab as lab, history_store as store, seconds
from engine.monte_carlo import simulate, simulate_many


def prices(n=900):
    return pd.DataFrame(
        np.exp(np.random.default_rng(86).normal(0, 0.01, (n, 3)).cumsum(0)) * 100,
        columns=lab.COLUMNS,
        index=pd.bdate_range("2018-01-01", periods=n),
    )


@pytest.mark.parametrize("h", [1, 5, 20])
def test_trailing_holdout(h):
    p = prices(1600)
    result = lab.study(p, h)
    a = result["analogs"]
    assert a["sample_size"] == 30
    dates = sorted(p.index.get_loc(d) for d in a["matched_dates"])
    assert dates[-1] + h < len(p)
    assert np.diff(dates).min() >= h
    future = p.iloc[np.array(dates) + h].stock.values / p.iloc[dates].stock.values - 1
    assert np.median(future) == pytest.approx(a["outcomes"]["stock"]["median"])
    score = a["walk_forward"]
    assert 20 <= score["tests"] <= 60 and 0 <= score["interval_coverage"] <= 1
    assert (score["status"] == "LOWER TEST ERRORS") == (
        score["median_mae"] < score["no_change_mae"]
        and score["up_brier"] < score["historical_up_brier"]
    )
    json.dumps(result, allow_nan=False)


def test_future_prices_do_not_change_report():
    p = prices()
    cutoff = "2020-03-23"
    report = lab.study(p, as_of=cutoff)
    p.loc["2020-03-24":] *= 1000
    assert report == lab.study(p, as_of=cutoff)
    event = next(e for e in report["events"] if e["day"] == cutoff)
    assert all(v is None for v in event["following"].values())
    assert all(e["day"] <= cutoff for e in report["events"])


def test_old_and_missing_data():
    p = prices()
    p.loc["2020-03-24", "sector"] = np.nan
    p.iloc[-1, 0] = np.nan
    result = lab.study(p)
    event = next(e for e in result["events"] if e["day"] == "2020-03-23")
    assert event["following"]["sector"] is None
    assert event["following"]["stock"] == pytest.approx(
        p.loc["2020-03-30", "stock"] / p.loc["2020-03-23", "stock"] - 1
    )
    assert result["analogs"]["status"] == "WAIT FOR DATA"
    assert result["common_sessions"] == len(p) - 2


def test_gap_and_shock_reactions():
    p = prices(80)
    p.iloc[:] = 100.0
    p.iloc[40:] = [120.0, 90.0, 97.0]
    report = lab.study(p)
    move = report["shocks_2pct"]["market_down"]
    assert move["sessions"] == 1
    assert move["median_reaction"] == pytest.approx(
        dict(stock=0.2, sector=-0.1, market=-0.03)
    )
    event = report["events"][0]
    assert set(event["labels"]) == {"stock surge", "sector fall", "market fall"}
    assert lab.study(p.drop(p.index[32:40]))["events"] == []


def test_25_year_cap_and_short_series():
    p = prices(7000)
    p.index = pd.bdate_range("1996-01-01", periods=len(p))
    p.iloc[:-90, 1] = np.nan
    report = lab.study(p)
    assert report["coverage"]["stock"]["first"] >= str(
        (p.index[-1] - pd.DateOffset(years=25)).date()
    )
    assert report["coverage"]["sector"]["observations"] == 90
    assert report["analogs"]["status"] == "WAIT FOR DATA"


@pytest.mark.parametrize(
    "bad", ["duplicate", "reversed", "negative", "inf", "intraday"]
)
def test_reject_invalid_history(bad):
    p = prices(30)
    if bad == "duplicate":
        p = pd.concat([p, p.iloc[-1:]])
    if bad == "reversed":
        p = p.iloc[::-1]
    if bad == "negative":
        p.iloc[0, 1] = -1
    if bad == "inf":
        p.iloc[0, 2] = np.inf
    if bad == "intraday":
        p.index += pd.Timedelta(hours=1)
    with pytest.raises(ValueError):
        lab.study(p)


def test_private_store_and_mcp(tmp_path):
    pytest.importorskip("mcp")
    from engine import mcp_server as atlas
    from mcp.server.fastmcp.exceptions import ToolError

    store.save(
        tmp_path, "TEST", prices(70), "Example sector", "Example index", "synthetic"
    )
    result = store.study_saved(tmp_path, "NSE:TEST")
    assert result["source"] == "synthetic" and result["sector"] == "Example sector"
    with pytest.raises(ValueError):
        store.study_saved(tmp_path, "../TEST")

    async def check():
        token = atlas.accounts.set({"history": {"directory": str(tmp_path)}})
        try:
            assert (await atlas.historical_scenarios("TEST")) == result
            assert "history" not in atlas.list_brokers()["accounts"]
            with pytest.raises(ToolError):
                await atlas.historical_portfolio({"TEST": 20})
            store.save(tmp_path, "TEST", prices(320), "Sector", "Index", "synthetic")
            result_sim = await atlas.historical_portfolio({"NSE:TEST": 20}, cash=15)
            assert result_sim["initial"] == 35 and result_sim["n"] == 10000
            with pytest.raises(ToolError):
                await atlas.historical_scenarios("TEST", 3)
            atlas.accounts.set({})
            with pytest.raises(ToolError):
                await atlas.historical_scenarios("TEST")
        finally:
            atlas.accounts.reset(token)

    asyncio.run(check())


def test_archive_rejects_unmapped_symbol_before_download(tmp_path):
    pytest.importorskip("httpx")
    with pytest.raises(ValueError):
        store.archive(tmp_path, "NSE:UNKNOWN")
    with pytest.raises(ValueError):
        store.archive(tmp_path, "NSE:INFY", "../bad")


def test_historical_blocks_share_observed_prices_and_costs():
    p = prices(400)
    p["sector"] = p["stock"] * 2
    cases = [({"stock": 100}, 20, 1), ({"sector": 100}, 20, 1), ({}, 120, 0)]
    a, b, c = simulate_many(cases, p, months=1, n=8194, backend="python")
    assert a["initial"] == 121 and a["median"] == pytest.approx(b["median"])
    assert c["median"] == 120 and c["probability_loss"] == 0
    assert "historical" in a["model"] and a["observations"] == 399
    gross = p.stock.to_numpy()[21:] / p.stock.to_numpy()[:-21]
    sampled = (
        100 * gross[np.random.default_rng(42).integers(len(gross), size=8194)] + 20
    )
    assert a["mean"] == pytest.approx(sampled.mean())
    assert a["p5"] == pytest.approx(np.percentile(sampled, 5))
    assert simulate({"stock": 100}, p, 20, months=1, n=8194, entry_fees=1)[
        "median"
    ] == pytest.approx(a["median"])


def test_portfolio_gap_and_explicit_models():
    p = prices(400)
    p.iloc[:] = 10
    p.iloc[200:] = 1000
    p = p.drop(p.index[190:200])
    assert simulate({"stock": 100}, p, months=3)["mean"] == pytest.approx(100)
    assert (
        "Gaussian" in simulate({"stock": 100}, p, model="gaussian", months=1)["model"]
    )
    with pytest.raises(ValueError):
        simulate({"stock": 1}, p.iloc[:30], model="historical")
    with pytest.raises(ValueError):
        simulate({"stock": 1}, p, model="bogus")


@pytest.fixture
def clock(monkeypatch):
    t = [datetime(2025, 1, 2, 10, 0, tzinfo=data_provider.IST)]
    monkeypatch.setattr(data_provider, "now", lambda: t[0])
    monkeypatch.setattr(seconds, "now", lambda: t[0])

    def tick(price, delta=1):
        t[0] += timedelta(seconds=delta)
        return dict(
            timestamp=t[0].isoformat(), price=price, verified=True, source="test"
        )

    return tick


def test_one_second_scores_precede_training(clock):
    m = seconds.SecondMonitor("TEST")
    for i in range(32):
        r = m.update(clock(i + 1))
    assert r["matched"] == 30 and r["scored"] == 0
    assert r["next_second_probabilities"]["up"] == pytest.approx(31 / 33)
    m.update(clock(1))
    m.update(clock(2))
    result = m.snapshot()
    assert result["scored"] == 1
    assert result["brier"]["conditional"] == pytest.approx(
        ((1 / 33 - 1) ** 2 + (1 / 33) ** 2 + (31 / 33) ** 2)
    )
    clock(3)
    assert m.snapshot()["status"] == "WAIT FOR DATA"


def test_one_second_gaps_duplicates_and_silence(clock):
    m = seconds.SecondMonitor("TEST")
    for i in range(90):
        q = clock(100)
        m.update(q)
    assert m.snapshot()["status"] == "NO DEMONSTRATED EDGE"
    assert m.update(q)["status"] == "WAIT FOR DATA"
    count = len(m.scores)
    assert m.update(clock(300, 4))["status"] == "WAIT FOR DATA"
    assert len(m.scores) == count
    assert m.update(dict(clock(3), verified=False))["status"] == "WAIT FOR DATA"
    assert m.update(clock(5, 86400))["status"] == "WAIT FOR DATA"
    assert not m.transitions and not m.scores


def test_monitor_requires_authorization(monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.delenv("ATLAS_ACCOUNTS", raising=False)

    async def run():
        with pytest.raises(ValueError):
            await anext(seconds.monitor("TEST", "unconfigured", 5))

    asyncio.run(run())


def test_adjusted_portfolio_handoff(tmp_path):
    p = prices(420)
    for s in ("AAA", "BBB"):
        store.save(tmp_path, s, p, "Sector", "Broad", "fixture")
    series = store.portfolio_prices(["AAA", "BBB"], tmp_path, as_of="2019-04-01")
    assert series.index[-1] == pd.Timestamp("2019-04-01")
    assert "historical" in simulate({"AAA": 1, "BBB": 2}, series)["model"]
    p.iloc[48, 0] = np.nan
    store.save(tmp_path, "AAA", p, "Sector", "Broad", "fixture")
    with pytest.raises(ValueError):
        store.portfolio_prices(["AAA", "BBB"], tmp_path)


def test_quote_loop_with_fake_kite(monkeypatch, clock):
    pytest.importorskip("mcp")
    from engine import broker_mcp

    monkeypatch.setenv(
        "ATLAS_ACCOUNTS",
        json.dumps({"fixture": {"api_key": "demo", "access_token": "demo"}}),
    )

    async def mock(config, operation, args, *, session):
        assert not session.is_closed
        assert operation == "quotes" and args == {"instruments": ["NSE:TEST"]}
        return {"NSE:TEST": {"timestamp": clock(100)["timestamp"], "last_price": 100}}

    monkeypatch.setattr(broker_mcp, "kite_connect", mock)

    async def run():
        result = [row async for row in seconds.monitor("TEST", "fixture", 1)]
        assert result[0]["reason"] == "Need consecutive one-second observations"

    asyncio.run(run())
