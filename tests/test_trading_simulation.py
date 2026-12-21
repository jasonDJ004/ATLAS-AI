"""Synthetic paper trades with independent cash and exposure expectations."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from engine import data_provider
from engine.what_if import scenario


SYMBOL = "NSE:DEMO"
FEE_RATES = dict(brokerage=0, exchange=0, sebi=0, gst=0, stt=.01, stamp=.005, dp=2)


def book(quantity):
    return {SYMBOL: dict(quantity=quantity, average=40, sector="IT")}


@pytest.mark.parametrize("price", [20, 50, 100, 200, 500])
@pytest.mark.parametrize("quantity", [1, 2, 5, 10, 20, 50])
@pytest.mark.parametrize("side", [1, -1], ids=["buy", "sell"])
@pytest.mark.parametrize("contribution", [0, 250])
def test_paper_trade_accounting(price, quantity, side, contribution):
    original = book(50)
    before = deepcopy(original)
    trade_value = quantity * price
    fee = trade_value * .015 if side == 1 else trade_value * .01 + 2
    cash = 30_000
    result = scenario(
        original, {SYMBOL: price}, cash, {SYMBOL: quantity * side},
        protected=[], contribution=contribution, rates={SYMBOL: FEE_RATES},
    )
    exposure = (50 + quantity * side) * price
    assert result["charges"] == pytest.approx(fee)
    assert result["cash"] == pytest.approx(cash + contribution - side * trade_value - fee)
    assert result["invested_value"] == exposure
    assert result["total"] == pytest.approx(50 * price + cash + contribution - fee)
    assert result["stress"]["market_30"]["loss"] == pytest.approx(exposure * .30)
    assert sum(result["weights"].values()) == pytest.approx(exposure / result["total"])
    assert original == before


@pytest.mark.parametrize("price", [20, 50, 100, 200, 500])
@pytest.mark.parametrize("quantity", [1, 2, 5, 10])
@pytest.mark.parametrize("guard", ["cash", "shares", "protected"])
def test_order_rejection(price, quantity, guard):
    original = book(quantity)
    before = deepcopy(original)
    delta, cash, protected = {
        "cash": (quantity, quantity * price, []),
        "shares": (-quantity - 1, 1000, []),
        "protected": (-quantity, 1000, ["DEMO"]),
    }[guard]
    with pytest.raises(ValueError, match={
        "cash": "Insufficient cash", "shares": "Insufficient shares",
        "protected": "Protected holding",
    }[guard]):
        scenario(original, {SYMBOL: price}, cash, {SYMBOL: delta},
                 protected=protected, rates={SYMBOL: FEE_RATES})
    assert original == before


@pytest.mark.parametrize("age", [-1, 0, 899, 900, 901])
@pytest.mark.parametrize("proof", ["verified", "unverified", "no_source", "bad_price"])
def test_decision_quote_gate(monkeypatch, age, proof):
    now = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    monkeypatch.setattr(data_provider, "now", lambda: now)
    quote = dict(
        timestamp=(now - timedelta(seconds=age)).isoformat(),
        source="synthetic fixture" if proof != "no_source" else "",
        verified=proof != "unverified",
        price=50 if proof != "bad_price" else 0,
    )
    components = dict.fromkeys(data_provider.settings["opportunity"], 90)
    result = data_provider.opportunity(components, quote, complete=True)
    expected = "Strong buy candidate" if proof == "verified" and 0 <= age <= 900 else "WAIT FOR DATA"
    assert result["interpretation"] == expected


def test_multi_session_round_trip():
    initial = {}
    purchase = scenario(initial, {SYMBOL: 50}, 1000, {SYMBOL: 10},
                        protected=[], rates={SYMBOL: FEE_RATES})
    sale = scenario(book(10), {SYMBOL: 60}, purchase["cash"], {SYMBOL: -10},
                    protected=[], rates={SYMBOL: FEE_RATES})
    assert sale["invested_value"] == 0
    assert sale["cash"] == pytest.approx(1000 + 100 - 7.5 - 8)
    assert initial == {}
