"""Offline privacy regression tests."""
import os
import pytest
from engine import session
from engine.data_provider import now, verified, read
from engine.portfolio import holdings, realized
from engine.storage import checked, write_private
from engine.demo import demo


@pytest.mark.parametrize("reader", [holdings, realized])
def test_local_only(tmp_path, reader):
    for url in ["https://example.invalid/book.csv", "file:///tmp/book.csv"]:
        with pytest.raises(ValueError):
            reader(url)
    big = tmp_path / "big.csv"
    with big.open("wb") as f:
        f.truncate(10_000_001)
    with pytest.raises(ValueError):
        reader(big)


@pytest.mark.parametrize("symbol,sector", [("=1+1", "IT"), ("AAA", "@x"), ("B\nC", "IT")])
def test_unsafe_cells(symbol, sector):
    with pytest.raises(ValueError):
        holdings([dict(symbol=symbol, sector=sector, quantity=1, average=1)])


def test_quote_types():
    quote = dict(source="fixture", price=1, timestamp=now().isoformat(), verified=True)
    assert verified(quote)
    assert not verified(dict(quote, price=True))
    assert not verified(dict(quote, source="  "))


def test_project_boundary(tmp_path):
    with pytest.raises(ValueError):
        read("../outside.json")
    with pytest.raises(ValueError):
        checked(tmp_path.parent / "outside.json", tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_private_files(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "ROOT", tmp_path)
    (tmp_path / "config").mkdir()
    session.initialize()
    path = tmp_path / "memory/investment_profile.json"
    write_private(path, "original")
    session.initialize()
    assert path.read_text() == "original"
    assert path.stat().st_mode & 0o077 == 0
    assert path.parent.stat().st_mode & 0o077 == 0
    link = tmp_path / "reports/linked.md"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        write_private(link, "overwrite")
    outside = tmp_path / "redirect"
    outside.symlink_to(path.parent, target_is_directory=True)
    with pytest.raises(ValueError):
        write_private(outside / "investment_profile.json", "overwrite")
    assert path.read_text() == "original"


def test_public_demo():
    result = demo()
    assert "Synthetic" in result["label"]
    assert result["scenarios"]["A"]["loss_on_30pct_crash"] == 225
    assert result["scenarios"]["C"]["cash"] == 300
