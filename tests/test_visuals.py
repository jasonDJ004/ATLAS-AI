"""Offline tests. Only write synthetic charts to isolated temporary directories."""

import pytest
from engine import visuals
from engine.demo import visual_demo
from engine.reporting import visual_brief


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(visuals, "ROOT", tmp_path)


def test_demo(tmp_path):
    result = visual_demo()
    assert result["chart"].read_bytes().startswith(b"\x89PNG")
    assert result["chart"].parent == tmp_path / "reports"
    assert "Synthetic" in result["brief"] and "₹150.00" in result["brief"]
    assert [x["inr"] for x in result["scenarios"]] == [50, 100, 150]
    assert not (tmp_path / "memory").exists()


def test_stock_cache(monkeypatch):
    stock = dict(symbol="DEMO", price=100, eps=10, multiples=[8, 10, 12])
    result = visual_brief("2026-01-01", stock=stock, synthetic=True)
    assert [x["inr"] for x in result["scenarios"]] == [64, 100, 120]
    assert result["scenarios"][0]["percent"] == pytest.approx(-36)
    assert (
        visual_brief("2026-01-02", stock=stock, synthetic=True)["chart"]
        != result["chart"]
    )
    monkeypatch.setattr(
        visuals, "write_private", lambda *args: pytest.fail("Repeated render")
    )
    assert visual_brief("2026-01-01", stock=stock, synthetic=True) == result


def test_pdf():
    assert visual_demo("pdf")["chart"].read_bytes().startswith(b"%PDF")


@pytest.mark.parametrize(
    "change",
    [
        dict(price=float("nan")),
        dict(eps=0),
        dict(symbol="../escape"),
        dict(multiples=(1, 3, 2)),
        dict(fmt="../pdf"),
        dict(as_of="invalid"),
    ],
)
def test_bad_input(change):
    args = dict(
        symbol="DEMO", as_of="2026-01-01", price=10, eps=1, multiples=(8, 10, 12)
    )
    with pytest.raises(ValueError):
        visuals.valuation(**{**args, **change})
