"""Offline, synthetic fixtures for the daily portfolio brief."""

import asyncio
import hashlib
import json
import sqlite3
from datetime import timedelta
import pytest

from engine import daily, market_data, market_router
from engine.data_provider import now


@pytest.fixture
def sample(tmp_path):
    path = tmp_path / "prices.sqlite"
    market_data.initialize(path)
    today = now().date()
    with sqlite3.connect(path) as db:
        for i in range(21):
            d = (today - timedelta(days=20 - i)).isoformat()
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?,?)", (d, "fixture", "fake", d, 3)
            )
            for s, last in [("ALPHA", 110.0), ("BETA", 90.0), ("FLAT", 100.0)]:
                c = last if i == 20 else 100.0
                db.execute(
                    "INSERT INTO prices VALUES(?,?,?,?,?,?,?)",
                    (
                        "NSE:" + s,
                        d,
                        c,
                        c + 2,
                        c - 2,
                        c,
                        250 if i == 20 and s == "ALPHA" else 100,
                    ),
                )
    book = tmp_path / "positions.csv"
    book.write_text(
        "symbol,quantity,average,sector\nALPHA,3,90,Tech\nBETA,1,100,Food\n"
    )
    return path, dict(
        portfolio_file=str(book),
        watchlist=["alpha", "NSE:ALPHA", "FLAT"],
        levels={"ALPHA": {"above": 105}, "BETA": {"below": 90}},
    )


def test_summary_and_risk(sample):
    result = daily.brief(*sample)
    p = result["portfolio"]
    assert p["invested"] == 370 and p["value"] == 420 and p["pnl"] == 50
    assert p["impact"] == 20 and p["impact_pct"] == 5
    assert p["trend"] == [400] * 20 + [420]
    assert len(p["trend"]) == len(result["dates"])
    assert p["trend"][-1] - p["trend"][-2] == p["impact"]
    assert p["sectors"]["Tech"] == pytest.approx(330 / 420)
    assert p["concentrated"] == ["NSE:ALPHA"]
    assert p["stress"]["market_10"]["loss"] == 42
    text = daily.describe(result)
    assert text.index("₹420") < text.index("Market ·")
    assert "Latest source · fixture" in text
    assert str(sample[0]) not in json.dumps(result, allow_nan=False)


def test_alerts_and_levels(sample):
    data = daily.brief(*sample)
    assert data["breadth"] == dict(advances=1, declines=1, flat=1, unmatched=0)
    assert len(data["tracked"]) == 3
    first = data["tracked"][0]
    assert first["resistance"] == 102 and first["support"] == 98
    assert first["signals"] == [
        "Large move",
        "Unusual volume",
        "Above prior 20 highs",
        "Crossed up ₹105",
    ]
    assert "Crossed down ₹90" in data["alerts"][1]["reasons"]
    assert data["unusual"][0]["volume_ratio"] == 2.5
    assert data["losers"][0]["twenty_pct"] == -10
    assert daily.brief(*sample, volume_multiple=3)["unusual"] == []


@pytest.mark.parametrize("offset", [0, 1, 8])
def test_incomplete_coverage(sample, offset):
    with sqlite3.connect(sample[0]) as db:
        db.execute(
            "DELETE FROM prices WHERE day=? AND symbol='NSE:ALPHA'",
            ((now().date() - timedelta(days=offset)).isoformat(),),
        )
    data = daily.brief(*sample)
    trend = data["portfolio"]["trend"]
    assert trend[-1 - offset] is None and trend.count(None) == 1
    if offset == 0:
        assert data["portfolio"]["value"] is None
        assert data["portfolio"]["stress"] == {}
        assert data["missing"] == ["NSE:ALPHA"]
    else:
        assert data["tracked"][0]["volume_ratio"] is None
    if offset == 1:
        assert data["portfolio"]["impact"] is None
        assert data["tracked"][0]["change_pct"] is None
        assert not data["alerts"][0]["symbol"] == "NSE:ALPHA"


def test_offline():
    result = daily.brief(None, {}, symbols=["INFY"])
    assert result["session"] is None and result["missing"] == ["NSE:INFY"]
    assert not result["alerts"] and result["warnings"]


def test_calendar_and_privacy(sample):
    path, config = sample
    config["calendar"] = [
        dict(
            date=(now().date() + timedelta(days=i)).isoformat(),
            symbol="TEST",
            title=str(i),
            source="https://example.org",
        )
        for i in (-1, 2, 8)
    ]
    report = daily.brief(path, config, symbols=["FLAT"], include_portfolio=False)
    assert [e["title"] for e in report["calendar"]] == ["2"]
    assert not report["portfolio"] and not report["alerts"]
    assert [r["symbol"] for r in report["tracked"]] == ["NSE:FLAT"]


@pytest.mark.parametrize(
    "options",
    [
        {"limit": 0},
        {"move_pct": float("nan")},
        {"volume_multiple": -1},
        {"symbols": ["../secrets"]},
    ],
)
def test_bad_inputs(sample, options):
    with pytest.raises(ValueError):
        daily.brief(*sample, **options)


def test_broker_all_or_nothing(sample):
    p = daily.brief(*sample)["portfolio"]
    q = {
        s: dict(timestamp=now().isoformat(), verified=True, source="demo", price=120)
        for s in p["holdings"]
    }
    assert daily.broker_values(p, q)["value"] == 480
    q["NSE:BETA"]["timestamp"] = (now() - timedelta(days=1)).isoformat()
    assert daily.broker_values(p, q) == {"missing": ["NSE:BETA"]}


def test_router(sample, monkeypatch):
    monkeypatch.setattr(market_data, "DB", sample[0])
    result = market_router._fetch_local_sqlite("NSE", "ALPHA", "1M")
    assert result["current_price"] == 110 and not result["verified"]


def test_http_and_mcp(sample):
    pytest.importorskip("mcp")
    import httpx
    from engine import mcp_server as atlas

    path, config = sample
    token = "synthetic" * 5
    bindings = {"charts": {"database": str(path)}, "daily": config}
    gateway = atlas.AccountGateway(
        atlas.server.streamable_http_app(),
        {
            hashlib.sha256(token.encode()).hexdigest(): bindings,
            hashlib.sha256(b"b" * 40).hexdigest(): {},
        },
    )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gateway), base_url="http://127.0.0.1:8765"
        ) as http:
            assert (await http.get("/daily")).status_code == 200
            assert (await http.post("/daily/data", json={})).status_code == 401
            http.headers["Authorization"] = "Bearer " + token
            assert (
                await http.post("/daily/data", json={"portfolio_file": "other.csv"})
            ).status_code == 400
            response = await http.post("/daily/data", json={})
            assert response.json()["portfolio"]["pnl"] == 50
            assert response.headers["cache-control"] == "no-store"
            http.headers["Authorization"] = "Bearer " + "b" * 40
            other = (await http.post("/daily/data", json={})).json()
            assert other["portfolio"] is None and other["session"] is None
            assert "ALPHA" not in str(other)
        atlas.accounts.set(bindings)
        result = await atlas.server.call_tool("daily_brief", {})
        assert result.meta["daily"]["portfolio"]["value"] == 420
        assert "₹420" in result.content[0].text

    asyncio.run(run())


def test_profile_overrides_and_crossings(sample, tmp_path):
    db, config = sample
    settings = tmp_path / "daily.json"
    settings.write_text(
        json.dumps(
            dict(
                watchlist=["BETA"],
                move_pct=15,
                levels={"BETA": {"below": 110}},
                concentration_pct=80,
            )
        )
    )
    config["settings_file"] = str(settings)
    report = daily.brief(db, config)
    assert report["watchlist"] == ["NSE:BETA"]
    assert not report["portfolio"]["concentrated"]
    assert report["tracked"][0]["signals"] == ["Below prior 20 lows"]
    override = daily.brief(
        db, config, symbols=["FLAT"], move_pct=1, include_portfolio=False
    )
    assert override["watchlist"] == ["NSE:FLAT"]
    assert not override["alerts"]


def test_ignores_future_and_flags_old_sessions(sample, monkeypatch):
    db, config = sample
    at = now()
    monkeypatch.setattr(daily, "now", lambda: at - timedelta(days=1))
    report = daily.brief(db, config)
    assert report["session"] == (at.date() - timedelta(days=1)).isoformat()
    assert not report["alerts"]
    monkeypatch.setattr(daily, "now", lambda: at + timedelta(days=5))
    assert any(
        "three calendar days" in msg for msg in daily.brief(db, config)["warnings"]
    )


def test_daily_reader_and_alerts(sample):
    result = daily.brief(*sample)
    summary = result["reader"]
    assert summary["headline"] == "Your portfolio rose by ₹20.00 (5.00%)."
    assert "ALPHA added ₹30.00" in summary["detail"]
    assert "BETA reduced the total by ₹10.00" in summary["detail"]
    assert daily.describe(result).startswith(summary["headline"])
    first, second = result["alerts"]
    assert "from ₹100.00 to ₹110.00" in first["explanation"]
    assert "2.50 times" in first["explanation"]
    assert "20-session high of ₹102.00" in first["explanation"]
    assert "Crossed below ₹90" in second["explanation"]
    public = daily.brief(*sample, include_portfolio=False)["reader"]
    assert "1 stock rose and 1 fell" in public["headline"]
    assert "BETA" not in str(public)


def test_reuse_market_without_reusing_profile_or_mutations(sample, monkeypatch):
    scans = []
    scan = daily._scan_market

    def counted(*args):
        scans.append(1)
        return scan(*args)

    monkeypatch.setattr(daily, "_scan_market", counted)
    first = daily.brief(*sample)
    first["breadth"]["advances"] = 99
    first["gainers"][0]["close"] = 999
    first["tracked"][0]["closes"][-1] = 999
    public = daily.brief(
        sample[0],
        {},
        symbols=["FLAT"],
        include_portfolio=False,
        volume_multiple=3,
        limit=1,
    )
    assert public["portfolio"] is None and public["watchlist"] == ["NSE:FLAT"]
    assert public["breadth"]["advances"] == 1
    assert public["gainers"][0]["close"] == 110
    assert public["unusual"] == [] and public["alerts"] == []
    # A change to the private CSV must be visible immediately.
    book = sample[1]["portfolio_file"]
    with open(book, "w") as f:
        f.write("symbol,quantity,average,sector\nALPHA,1,100,Tech\n")
    changed = daily.brief(*sample)
    assert changed["tracked"][0]["closes"][-1] == 110
    assert changed["portfolio"]["value"] == 110 and changed["unusual"]
    assert len(scans) == 1


@pytest.mark.parametrize("mode", ["DELETE", "WAL"])
def test_market_reloads_after_correction(sample, mode):
    with sqlite3.connect(sample[0]) as db:
        db.execute(f"PRAGMA journal_mode={mode}")
        assert daily.brief(*sample)["portfolio"]["value"] == 420
        db.execute(
            "UPDATE prices SET close=111 WHERE symbol='NSE:ALPHA' AND day=(SELECT max(day) FROM sessions)"
        )
        db.commit()
        updated = daily.brief(*sample)
        assert updated["portfolio"]["value"] == 423
        assert updated["tracked"][0]["closes"][-1] == 111
        db.execute("DELETE FROM sessions WHERE day=(SELECT max(day) FROM sessions)")
        db.commit()
        assert daily.brief(*sample)["portfolio"]["value"] == 400


def test_market_cache_isolated_by_archive(sample, tmp_path):
    other = tmp_path / "other.sqlite"
    with sqlite3.connect(sample[0]) as original, sqlite3.connect(other) as copy:
        original.backup(copy)
        copy.execute("UPDATE prices SET close=102 WHERE symbol='NSE:ALPHA'")
    assert daily.brief(*sample)["portfolio"]["value"] == 420
    assert daily.brief(other, sample[1])["portfolio"]["value"] == 396
