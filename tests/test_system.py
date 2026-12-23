"""Synthetic fixtures only."""

import copy, tomllib
from datetime import timedelta
import numpy as np, pandas as pd, pytest
from engine.data_provider import ROOT, read, now, opportunity, broker
from engine.portfolio import holdings, adjust, summary, realized
from engine.position_sizing import affordable
from engine.transaction_costs import charges
from engine.what_if import scenario, compare
from engine.reporting import review
import engine.reporting as reporting

book = holdings(
    [
        dict(symbol="A", quantity=2, average=80, sector="IT"),
        dict(symbol="A", quantity=3, average=90, sector="IT"),
    ]
)
quotes = dict(A=100, B=50, C=25)


def test_accounting(tmp_path):
    row = book["A"]
    assert row["average"] == 86
    assert adjust(row, 2)["quantity"] == 10
    assert adjust(row, 3)["average"] == 86 / 3
    assert summary(book, {})["value"] is None
    assert summary(book, quotes)["pnl"] == 70
    p = tmp_path / "transactions.csv"
    p.write_text(
        "timestamp,symbol,side,quantity,price,charges\n2020-01-01,A,BUY,5,80,0\n2020-01-02,A,BONUS,2,0,0\n2020-01-03,A,SELL,3,50,1\n"
    )
    assert realized(p) == 29


def test_import(tmp_path):
    p = tmp_path / "holdings.csv"
    p.write_text("Instrument,Qty.,Avg. cost,LTP\nA,2,45,71\n")
    assert holdings(p, "NSE")["NSE:A"]["quantity"] == 2


def test_expenses():
    assert charges(1, 100) == 0.12
    assert charges(-1, 100) > 15
    assert affordable(100, 100) == 0 and affordable(201, 100) == 2
    with pytest.raises(ValueError):
        scenario(book, quotes, 50, {"B": 1}, protected=[])
    with pytest.raises(ValueError):
        scenario(book, quotes, 100, {"A": -1}, protected=["A"])


def fixture(n=10000):
    prices = pd.DataFrame(
        np.exp(np.random.default_rng(42).normal(0.0001, 0.012, (300, 4)).cumsum(0))
        * 100,
        columns=["A", "B", "C", "NIFTY"],
        index=pd.bdate_range("2020-01-01", periods=300),
    )
    return compare(
        book,
        quotes,
        300,
        "B",
        "C",
        260,
        quantity=5,
        prices=prices,
        protected=[],
        n=n,
        sectors={"B": "Bank", "C": "ETF"},
    )


def test_comparison():
    original = copy.deepcopy(book)
    results = fixture()
    assert book == original and results["C"] == results["current"]
    for r in results.values():
        assert r["total"] + r["charges"] == pytest.approx(800)
        assert r["weights"]["A"] == pytest.approx(500 / r["total"])
    assert results["A"]["stress"]["market_30"]["loss"] == 225
    assert scenario(book, quotes, 0, contribution=100, protected=[])["total"] == 600


def test_gate():
    components = dict.fromkeys(read("config/settings.json")["opportunity"], 95)
    q = dict(verified=True, source="fixture", price=10, timestamp=now().isoformat())
    for invalid in [
        None,
        {},
        dict(q, timestamp=(now() - timedelta(hours=1)).isoformat()),
        dict(q, verified=False),
    ]:
        assert (
            opportunity(components, invalid, complete=True)["interpretation"]
            == "WAIT FOR DATA"
        )
    assert (
        "block"
        in opportunity(components, q, complete=True, critical=True)["interpretation"]
    )
    assert "Strong" in opportunity(components, q, complete=True)["interpretation"]


def test_read_only():
    for op in ["place", "modify", "cancel"]:
        with pytest.raises(PermissionError):
            broker(op, {op: lambda: 1})
    assert broker("funds", {"funds": lambda: 2}) == 2


def test_agents():
    agents = list((ROOT / ".codex/agents").glob("*.toml"))
    assert {path.stem for path in agents} == {"oracle", "sentinel", "judge", "reader"}
    for path in agents:
        config = tomllib.loads(path.read_text())
        assert (
            config["name"] == path.stem
            and config["description"]
            and config["developer_instructions"]
        )
    assert "in parallel" in (ROOT / "AGENTS.md").read_text()


def test_review():
    p = pd.DataFrame(
        dict(A=[1, 10, 11, 4], NIFTY=[1, 10, 10, 50]),
        index=pd.date_range("2020-01-01", periods=4),
    )
    result = review(
        p,
        [
            dict(
                symbol="A",
                timestamp="2020-01-01T12:00:00+05:30",
                review_date="2020-01-03",
                action="BUY",
            )
        ],
    )
    assert result["successful"] == 1 and result["relative"] == pytest.approx(0.1)


def test_files(tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "ROOT", tmp_path)
    (tmp_path / "memory").mkdir()
    reporting.log("lessons", note="fixture")
    out = reporting.save("Synthetic", {"A": 1})
    assert out.with_suffix(".html").exists()
    assert not out.with_suffix(".png").exists()


def test_import_pledged():
    rows = [{"Symbol":"AAA","Quantity Available":0,"Quantity Pledged (Margin)":2,"Average Price":20}]
    assert holdings(rows)["AAA"]["quantity"] == 2


def test_snapshot(monkeypatch,tmp_path):
    import engine.session as session
    monkeypatch.setattr(session,"initialize",lambda:None)
    monkeypatch.setattr(session,"read",lambda path:[])
    monkeypatch.setattr(session,"realized",lambda:None)
    profile=dict(cash=300,budget=260,horizon="1y",risk_tolerance="moderate")
    q=dict(price=100,source="fixture",verified=True,timestamp=now().isoformat())
    result=session.snapshot({"A":q},book,profile,protected=[])
    assert result["analysis"]["total"]==800 and result["pnl"]==70
    assert session.snapshot({},book,profile)["status"]=="WAIT FOR DATA"
    assert fixture(100)["A"]["simulation"]["initial"]==800


def test_sell_all():
    result=scenario(book,quotes,0,{"A":-5},protected=[])
    assert result["stock_count"]==0 and result["cash"]==500-charges(-5,100)
