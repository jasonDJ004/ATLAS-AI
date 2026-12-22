import pytest
from engine import visuals
from engine.demo import peer_demo
from engine.peers import annual_row, compare_sector, markdown


def fixture():
    return peer_demo()["rows"]


def test_direct_median():
    result = peer_demo()
    assert result["stats"]["pe"] == dict(count=3, median=11, gap=-3)
    assert result["premium"] == pytest.approx(-3 / 11)
    assert "27.3%" in markdown(result)
    assert "Synthetic" in markdown(result)


@pytest.mark.parametrize(
    "field,value",
    [
        ("industry", "Steel"),
        ("sector", "Energy"),
        ("period", "TTM"),
        ("as_of", "2025-06-29"),
        ("basis", "standalone"),
        ("published", "2025-07-01"),
        ("source", "file:///tmp/book"),
        ("model", "lender"),
        ("metrics", None),
    ],
)
def test_mismatch(field, value):
    target, a, b, c = fixture()
    result = compare_sector(target, [a, dict(b, **{field: value})])
    assert result["stats"]["pe"]["count"] == 1
    assert result["premium"] is None
    assert len(result["excluded"]) == 1


def test_aliases_and_losses():
    t, a, b, c = fixture()
    alias = dict(a, symbol="BSE:1234")
    b["metrics"]["pe"] = -1
    result = compare_sector(t, [t, a, alias, b, c])
    assert len(result["excluded"]) == 2
    assert result["stats"]["pe"]["median"] == 12
    assert result["stats"]["roe"]["count"] == 3
    assert "—" in markdown(result)


def test_lender():
    t, a, b, c = fixture()
    for i, r in enumerate([t, a, b, c]):
        r.update(model="lender", industry="Banking")
        r["metrics"].update(pb=1 + i, gnpa=0.02)
    result = compare_sector(t, [a, b, c])
    assert result["primary"] == "pb" and result["stats"]["pb"]["median"] == 3
    assert "GNPA" in markdown(result)
    assert "debt_equity" not in result["stats"]


def test_annual_input():
    row = annual_row("NSE:TEST", {2024: dict(eps=2), 2025: dict(eps=3)}, 30)
    assert row["period"] == "FY2025"
    assert row["metrics"]["pe"] == 10
    assert row["metrics"]["eps_growth"] == 0.5


def test_local_graph():
    report = peer_demo()
    result = visuals.peers(report)
    assert result["format"] == "html"
    assert result["interactive_2d"] is True
    assert result["kind"] == "peers"
    assert 'id="atlas-2d-data"' in result["html"]
    for blocked in ("png", "pdf", "svg", "jpg"):
        with pytest.raises(ValueError):
            visuals.peers(report, fmt=blocked)
    report["rows"][1]["metrics"]["roe"] = None
    with pytest.raises(ValueError):
        visuals.peers(report)


def test_unknown_sector_never_matches():
    t, a, b, c = fixture()
    report = compare_sector(t, [a, b, dict(c, sector="Unknown"), None])
    assert len(report["excluded"]) == 2
    with pytest.raises(ValueError):
        compare_sector(dict(t, industry="N/A"), [a, b])
