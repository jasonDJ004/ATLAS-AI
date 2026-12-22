"""Synthetic research snapshots only."""

import json
import os
import sys
from datetime import timedelta

import pytest

from engine.data_provider import now, settings
from engine.intelligence import analyze, main, markdown

pytestmark = pytest.mark.skipif(
    os.getenv("ATLAS_RUST") != "1", reason="Requires native library"
)


@pytest.fixture
def snapshot():
    at = now()
    days = [(at.date() - timedelta(days=i)).isoformat() for i in range(253, 0, -1)]
    stocks = []
    for i in range(7):
        stocks.append(
            dict(
                symbol=f"NSE:DEMO{i}",
                sector="Demo",
                industry="Test",
                quote=dict(
                    timestamp=at.isoformat(),
                    source="synthetic",
                    verified=True,
                    price=352 + i,
                ),
                critical=False,
                complete=True,
                components=dict.fromkeys(settings["opportunity"], 50 + i),
                closes=list(range(100 + i, 353 + i)),
                sector_closes=[100 + j % 2 * 5 for j in range(253)],
                sector_weights={days[0]: 0.1},
            )
        )
    return dict(
        as_of=at.isoformat(),
        sessions=days,
        stocks=stocks,
        nifty50=[100 + j % 2 for j in range(253)],
        sources=["synthetic"],
    )


def test_rank_and_metrics(snapshot):
    report = analyze(snapshot)
    assert list(report["stocks"]) == [f"NSE:DEMO{i}" for i in range(6, 1, -1)]
    s = report["stocks"]["NSE:DEMO6"]
    p = s["periods"][252]
    assert p["excess_sector"] == pytest.approx(252 / 106)
    assert p["estimated_contribution"] == pytest.approx(0.1 * 252 / 106)
    assert len(p["peers"]) == 6
    assert s["simulations"]["bull"][20]["warning"]
    assert s["simulations"]["sector crash"][5]["windows"] > 10
    assert s["simulations"]["bad day"][60]["loss_probability"] == 0
    assert analyze(snapshot, ["NSE:DEMO6"])["stocks"]["NSE:DEMO6"] == s
    assert "Nifty 50" in markdown(report)
    json.dumps(report, allow_nan=False)


def test_manual_and_invalid(snapshot):
    s = snapshot["stocks"][0]
    s["quote"]["timestamp"] = (now() - timedelta(days=7)).isoformat()
    s.pop("closes")
    report = analyze(snapshot, [s["symbol"]])
    assert report["excluded"][0]["symbol"] == s["symbol"]
    assert not report["stocks"][s["symbol"]]["screen"]
    assert "Missing lookbacks" in markdown(report)
    with pytest.raises(ValueError):
        analyze(snapshot, ["NSE:MISSING"])
    s["closes"] = [100]
    with pytest.raises(ValueError):
        analyze(snapshot, [s["symbol"]])


def test_ownership(snapshot):
    def filing(i, period, pct):
        return dict(
            symbol=f"NSE:DEMO{i}",
            period=period,
            group="FII/FPI",
            pct=pct,
            disclosed=period + "T18:00:00+05:30",
            source="https://example.org/demo",
            names=["Demo fund"],
        )

    snapshot["filings"] = [
        filing(i, d, p)
        for i, p in enumerate((20, 10, 15))
        for d, p in [("2023-12-31", 12), ("2024-03-31", p)]
    ]
    snapshot["filings"].append(
        dict(
            filing(1, "2024-06-30", 90),
            disclosed=(now() + timedelta(days=1)).isoformat(),
        )
    )
    snapshot["filings"].append(filing(3, "2024-06-30", 2))
    report = analyze(snapshot, ["NSE:DEMO1"])
    f = report["ownership"]["FII/FPI"]
    assert f["increases"] == ["NSE:DEMO0", "NSE:DEMO2"]
    assert f["reductions"] == ["NSE:DEMO1"]
    assert f["holdings"][-1]["change_pp"] is None
    assert "Demo fund" in markdown(report)


def test_disclosure_timing(snapshot):
    stamp = snapshot["sessions"][-2] + "T16:00:00+05:30"
    event = dict(
        event="Demo",
        date=stamp,
        disclosed=stamp,
        source="https://example.org",
        stocks=["NSE:DEMO1"],
        scope="sector",
        sector="Demo",
        impact="negative",
        short="cost",
        long="margin",
        severity="high",
        confidence="low",
        mechanism="input prices",
    )
    snapshot["events"] = [
        event,
        event,
        dict(event, event="future", disclosed=(now() + timedelta(days=1)).isoformat()),
    ]
    r = analyze(snapshot, ["NSE:DEMO0"])
    news = r["stocks"]["NSE:DEMO0"]["news"]
    assert len(news) == 1 and news[0]["observed"]["session"] == snapshot["sessions"][-1]
    assert "input prices" in markdown(r)
    assert r["stocks"]["NSE:DEMO0"]["reactions"]["negative"]["sessions"] == 1


@pytest.mark.parametrize("manual", [False, True])
def test_cli(snapshot, tmp_path, monkeypatch, capsys, manual):
    path = tmp_path / "demo.json"
    path.write_text(json.dumps(snapshot))
    monkeypatch.setattr(
        sys,
        "argv",
        ["intelligence", str(path)]
        + (["--symbols", "NSE:DEMO0", "--json"] if manual else []),
    )
    main()
    result = capsys.readouterr().out
    if manual:
        assert list(json.loads(result)["stocks"]) == ["NSE:DEMO0"]
    else:
        assert "## NSE:DEMO6" in result and "## NSE:DEMO0" not in result


def test_session_order_and_duplicate_peers(snapshot):
    for s in snapshot["stocks"][1:]:
        s["issuer"] = "same issuer"
    p = analyze(snapshot, ["NSE:DEMO0"])["stocks"]["NSE:DEMO0"]["periods"][5]
    assert len(p["peers"]) == 1 and p["peer_median"] is None
    snapshot["sessions"].reverse()
    with pytest.raises(ValueError):
        analyze(snapshot)
