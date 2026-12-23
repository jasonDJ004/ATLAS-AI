"""Offline unit tests for engine.regime and engine.corporate_actions."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
import math
import pytest

from engine import corporate_actions as ca
from engine import regime

REQUIRED_SECTORS = {"Pharma/API", "Banks/NBFC", "IT", "Auto/Paint/Aviation", "Shipping"}


def _assert_strict_json(obj: object) -> None:
    dumped = json.dumps(obj, allow_nan=False)
    assert "NaN" not in dumped
    assert "Infinity" not in dumped


def _make_yahoo_payload(closes: list[float], *, spot: float | None = None, mkt_time: int = 1_766_500_200) -> dict:
    base_ts = mkt_time - (len(closes) - 1) * 86_400
    ts = [base_ts + i * 86_400 for i in range(len(closes))]
    meta: dict[str, object] = {"regularMarketTime": mkt_time}
    if spot is not None:
        meta["regularMarketPrice"] = spot
    return {
        "chart": {
            "result": [
                {
                    "meta": meta,
                    "timestamp": ts,
                    "indicators": {"quote": [{"close": closes}]},
                }
            ]
        }
    }


# ---------------------------------------------------------------------------
# engine.regime tests
# ---------------------------------------------------------------------------


def test_classify_all_four_regimes_and_plain_labels():
    risk_on = regime.classify_regime(
        {
            "india_vix": 11.8,
            "usd_inr_chg_20d_pct": -1.0,
            "brent_chg_20d_pct": -7.5,
            "gsec_10y_bp_chg_20d": -18.0,
            "fii_net_20d_cr": 22_000.0,
            "dii_net_20d_cr": 14_000.0,
            "nifty_chg_20d_pct": 6.2,
        }
    )
    assert risk_on["regime"] == "risk_on"
    assert risk_on["plain_label"] == "Calm & Rising"
    assert 30.0 <= risk_on["score"] <= 100.0
    assert risk_on["confidence"] == 1.0
    assert risk_on["missing_inputs"] == []

    range_bound = regime.classify_regime(
        {
            "india_vix": 15.8,
            "usd_inr_chg_20d_pct": 0.2,
            "brent_chg_20d_pct": 1.0,
            "gsec_10y_bp_chg_20d": 2.0,
            "fii_net_20d_cr": -2_000.0,
            "dii_net_20d_cr": 4_000.0,
            "nifty_chg_20d_pct": 0.8,
        }
    )
    assert range_bound["regime"] == "range_bound"
    assert range_bound["plain_label"] == "Sideways / Mixed"
    assert -20.0 <= range_bound["score"] < 30.0

    risk_off = regime.classify_regime(
        {
            "india_vix": 21.5,
            "usd_inr_chg_20d_pct": 1.4,
            "brent_chg_20d_pct": 7.5,
            "gsec_10y_bp_chg_20d": 15.0,
            "fii_net_20d_cr": -18_000.0,
            "dii_net_20d_cr": 10_000.0,
            "nifty_chg_20d_pct": -4.5,
        }
    )
    assert risk_off["regime"] == "risk_off"
    assert risk_off["plain_label"] == "Cautious Selling"
    assert -55.0 <= risk_off["score"] < -20.0

    stress = regime.classify_regime(
        {
            "india_vix": 32.5,
            "usd_inr_chg_20d_pct": 3.4,
            "brent_chg_20d_pct": 18.0,
            "gsec_10y_bp_chg_20d": 35.0,
            "fii_net_20d_cr": -45_000.0,
            "dii_net_20d_cr": 12_000.0,
            "nifty_chg_20d_pct": -11.0,
        }
    )
    assert stress["regime"] == "stress"
    assert stress["plain_label"] == "Panic / High Stress"
    assert -100.0 <= stress["score"] < -55.0

    for out in (risk_on, range_bound, risk_off, stress):
        _assert_strict_json(out)
        assert set(out["sector_impacts"].keys()) == REQUIRED_SECTORS
        assert out["tooltip"]
        for sig in out["signals"]:
            assert sig["plain_label"]
            assert sig["tooltip"]
            assert sig["reason"]
            assert math.isfinite(sig["value"])
            assert math.isfinite(sig["impact"])
        assert sum(s["impact"] for s in out["signals"]) == pytest.approx(out["score"], abs=0.1)


def test_regime_acute_vix_stress_guard():
    res = regime.classify_regime({"india_vix": 36.0, "dii_net_20d_cr": 20_000.0})
    assert res["regime"] == "stress"
    assert res["confidence"] < 0.5
    _assert_strict_json(res)


def test_regime_missing_input_confidence_decay_and_non_finite_handling():
    full = regime.classify_regime(
        {
            "india_vix": 14.0,
            "usd_inr_chg_20d_pct": 0.0,
            "brent_chg_20d_pct": 0.0,
            "gsec_10y_bp_chg_20d": 0.0,
            "fii_net_20d_cr": 0.0,
            "dii_net_20d_cr": 0.0,
            "nifty_chg_20d_pct": 0.0,
        }
    )
    four = regime.classify_regime(
        {
            "india_vix": 14.0,
            "usd_inr_chg_20d_pct": 0.0,
            "brent_chg_20d_pct": 0.0,
            "nifty_chg_20d_pct": 0.0,
        }
    )
    one = regime.classify_regime({"india_vix": 14.0})
    empty = regime.classify_regime(
        {
            "india_vix": float("nan"),
            "usd_inr_chg_20d_pct": float("inf"),
            "brent_chg_20d_pct": float("-inf"),
            "gsec_10y_bp_chg_20d": True,
            "fii_net_20d_cr": "bad",
            "dii_net_20d_cr": None,
            "nifty_chg_20d_pct": None,
        }
    )
    neg_vix = regime.classify_regime({"india_vix": -5.0})

    assert full["confidence"] == 1.0
    assert four["confidence"] == pytest.approx(0.67, abs=0.01)
    assert one["confidence"] == pytest.approx(0.25, abs=0.01)
    assert empty["confidence"] == 0.0
    assert full["confidence"] > four["confidence"] > one["confidence"] > empty["confidence"]
    assert len(empty["missing_inputs"]) == 7
    assert empty["score"] == 0.0
    assert "india_vix" in neg_vix["missing_inputs"]
    _assert_strict_json(empty)
    _assert_strict_json(four)


def test_regime_sector_impacts_factor_direction():
    res = regime.classify_regime(
        {
            "india_vix": 19.0,
            "usd_inr_chg_20d_pct": 2.0,   # weaker rupee -> helps Pharma/API & IT
            "brent_chg_20d_pct": 12.0,    # oil spike -> hurts Auto/Paint/Aviation
            "gsec_10y_bp_chg_20d": 18.0,  # rising yields -> hurts Banks/NBFC
            "fii_net_20d_cr": -20_000.0,
            "dii_net_20d_cr": 8_000.0,
            "nifty_chg_20d_pct": -3.0,
        }
    )
    impacts = res["sector_impacts"]
    assert set(impacts.keys()) == REQUIRED_SECTORS
    assert impacts["Auto/Paint/Aviation"]["stance"] == "headwind"
    assert impacts["Banks/NBFC"]["stance"] == "headwind"
    assert impacts["Pharma/API"]["stance"] in {"tailwind", "neutral"}
    for sector, body in impacts.items():
        assert body["plain_label"], f"missing plain_label for {sector}"
        assert body["tooltip"], f"missing tooltip for {sector}"
        assert body["guidance"], f"missing guidance for {sector}"
        assert isinstance(body["drivers"], list)
    _assert_strict_json(res)

    tailwind_banks = regime.classify_regime(
        {"gsec_10y_bp_chg_20d": -20.0, "fii_net_20d_cr": 15_000.0, "brent_chg_20d_pct": -10.0}
    )
    assert tailwind_banks["sector_impacts"]["Banks/NBFC"]["stance"] == "tailwind"
    assert tailwind_banks["sector_impacts"]["Auto/Paint/Aviation"]["stance"] == "tailwind"


def test_fetch_india_macro_snapshot_mocked_and_partial_errors():
    mkt_time = 1_766_500_200
    expected_ist = datetime.fromtimestamp(mkt_time, timezone.utc).astimezone(regime.IST).isoformat()

    def fake_fetch(ticker: str, timeout: int) -> dict:
        if ticker == "^INDIAVIX":
            return _make_yahoo_payload([14.0] * 25, spot=13.45, mkt_time=mkt_time)
        if ticker == "INR=X":
            closes = [85.0] * 4 + [85.0] + [86.7] * 20  # pairs[-21]=85.0, pairs[-1]=86.7 => +2.0%
            return _make_yahoo_payload(closes, mkt_time=mkt_time)
        if ticker == "BZ=F":
            return _make_yahoo_payload([75.0] * 10)  # too short (<21 bars) -> recorded in gaps
        if ticker == "^NSEI":
            raise TimeoutError("upstream timeout")
        raise AssertionError(f"Unexpected ticker: {ticker}")

    snap = regime.fetch_india_macro_snapshot(timeout=5, fetcher=fake_fetch)
    assert snap["delayed"] is True
    assert snap["verified"] is False
    assert snap["india_vix"] == pytest.approx(13.45)
    assert snap["usd_inr_chg_20d_pct"] == pytest.approx(2.0, abs=1e-4)
    assert snap["brent_chg_20d_pct"] is None
    assert snap["nifty_chg_20d_pct"] is None
    assert snap["as_of"] == expected_ist
    assert snap["observations"]["india_vix"]["observed_at"] == expected_ist
    assert snap["observations"]["india_vix"]["verified"] is False
    assert snap["observations"]["india_vix"]["delayed"] is True
    # 2 Yahoo errors + 3 non-Yahoo macro series gaps = 5 gaps
    assert any("BZ=F" in g for g in snap["gaps"])
    assert any("^NSEI" in g for g in snap["gaps"])
    assert any("gsec_10y_bp_chg_20d" in g for g in snap["gaps"])
    assert any("fii_net_20d_cr" in g for g in snap["gaps"])
    assert any("dii_net_20d_cr" in g for g in snap["gaps"])

    # Output feeds cleanly into classify_regime
    reg = regime.classify_regime(snap)
    assert reg["delayed"] is True
    assert reg["verified"] is False
    _assert_strict_json(snap)
    _assert_strict_json(reg)


# ---------------------------------------------------------------------------
# engine.corporate_actions tests
# ---------------------------------------------------------------------------


def _ahcl_actions() -> list[ca.CorporateAction]:
    return [
        ca.CorporateAction(
            symbol="NSE:AHCL",
            ex_date="2026-04-24",
            kind="bonus",
            ratio_num=1,
            ratio_den=1,
            note="1:1 bonus issue",
            source="NSE filing",
        ),
        ca.CorporateAction(
            symbol="NSE:AHCL",
            ex_date="2026-04-24",
            kind="split",
            ratio_num=5,
            ratio_den=1,
            note="1:5 stock split (FV 10 -> 2)",
            source="NSE filing",
        ),
    ]


def test_action_factor_ahcl_bonus_plus_split_and_validation():
    bonus = ca.CorporateAction("NSE:AHCL", "2026-04-24", "bonus", 1, 1)
    split = ca.CorporateAction("NSE:AHCL", "2026-04-24", "split", 5, 1)
    split_fv = ca.CorporateAction.split_by_face_value("NSE:AHCL", "2026-04-24", 10, 2)
    div = ca.CorporateAction("NSE:AHCL", "2026-06-01", "dividend", 1.5, 1)
    rights = ca.CorporateAction("NSE:AHCL", "2026-07-01", "rights", 1, 4)

    assert ca.action_factor([bonus]) == pytest.approx(2.0)
    assert ca.action_factor([split]) == pytest.approx(5.0)
    assert ca.action_factor([split_fv]) == pytest.approx(5.0)
    assert ca.action_factor([bonus, split]) == pytest.approx(10.0)
    assert ca.action_factor([bonus, split, div, rights]) == pytest.approx(10.0)
    assert ca.action_factor([ca.CorporateAction("NSE:X", "2026-01-01", "bonus", 1, 2)]) == pytest.approx(1.5)
    assert ca.action_factor([ca.CorporateAction("NSE:X", "2026-01-01", "split", 1, 5)]) == pytest.approx(0.2)

    assert bonus.to_dict()["plain_label"] == "Free Bonus Shares"
    assert split.to_dict()["plain_label"] == "Share Split"
    _assert_strict_json(bonus.to_dict())

    with pytest.raises(ValueError):
        ca.CorporateAction("NSE:X", "2026-01-01", "buyback", 1, 1)
    with pytest.raises(ValueError):
        ca.CorporateAction("NSE:X", "not-a-date", "split", 5, 1)
    with pytest.raises(ValueError):
        ca.CorporateAction("NSE:X", "2026-01-01", "split", 0, 1)
    with pytest.raises(ValueError):
        ca.CorporateAction("NSE:X", "2026-01-01", "bonus", float("nan"), 1)
    with pytest.raises(ValueError):
        ca.CorporateAction("NSE:X", "2026-01-01", "split", 5, 0)
    with pytest.raises(ValueError):
        ca.CorporateAction("NSE:X", "2026-01-01", "split", True, 1)


def test_adjust_ohlcv_bars_turnover_continuity_and_immutability():
    actions = _ahcl_actions()
    raw_bars = [
        {"time": "2026-04-22", "open": 250.0, "high": 265.0, "low": 245.0, "close": 260.0, "volume": 10_000.0},
        {"time": "2026-04-23", "open": 260.0, "high": 270.0, "low": 255.0, "close": 264.0, "volume": 12_500.0},
        {"time": "2026-04-24", "open": 26.4, "high": 27.5, "low": 25.8, "close": 26.8, "volume": 130_000.0},
        {"time": "2026-04-25", "open": 26.8, "high": 28.0, "low": 26.2, "close": 27.2, "volume": 140_000.0},
    ]
    snapshot_before = copy.deepcopy(raw_bars)

    adjusted = ca.adjust_ohlcv_bars(raw_bars, actions, symbol="AHCL")

    # Strict immutability
    assert raw_bars == snapshot_before
    assert adjusted is not raw_bars
    assert adjusted[0] is not raw_bars[0]

    # Pre-ex-date bars divided by 10x in price, multiplied by 10x in volume
    assert adjusted[0]["open"] == pytest.approx(25.0)
    assert adjusted[0]["high"] == pytest.approx(26.5)
    assert adjusted[0]["low"] == pytest.approx(24.5)
    assert adjusted[0]["close"] == pytest.approx(26.0)
    assert adjusted[0]["volume"] == pytest.approx(100_000.0)
    assert adjusted[1]["close"] == pytest.approx(26.4)
    assert adjusted[1]["volume"] == pytest.approx(125_000.0)

    # Ex-date and post-ex-date bars strictly untouched
    assert adjusted[2] == raw_bars[2]
    assert adjusted[3] == raw_bars[3]

    # Total traded INR turnover unchanged on every bar!
    for orig, adj in zip(raw_bars, adjusted):
        assert adj["close"] * adj["volume"] == pytest.approx(orig["close"] * orig["volume"], rel=1e-12)
        assert adj["open"] * adj["volume"] == pytest.approx(orig["open"] * orig["volume"], rel=1e-12)


def test_adjust_ohlcv_bars_chained_dates_and_epoch_ist():
    chained = [
        ca.CorporateAction("NSE:FOO", "2024-01-10", "bonus", 1, 1),  # 2x
        ca.CorporateAction("NSE:FOO", "2026-04-24", "split", 5, 1),  # 5x
    ]
    # 2026-04-23T15:30:00+05:30 -> IST date 2026-04-23 (< ex_date)
    pre_epoch = int(datetime(2026, 4, 23, 15, 30, tzinfo=regime.IST).timestamp())
    # 2026-04-24T00:15:00+05:30 -> UTC 2026-04-23T18:45, IST date 2026-04-24 (NOT < ex_date!)
    ex_epoch = int(datetime(2026, 4, 24, 0, 15, tzinfo=regime.IST).timestamp())
    bars = [
        {"time": "2023-12-20", "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 10.0},
        {"time": pre_epoch, "open": 50.0, "high": 50.0, "low": 50.0, "close": 50.0, "volume": 20.0},
        {"time": ex_epoch, "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 100.0},
    ]
    adj = ca.adjust_ohlcv_bars(bars, chained)
    assert adj[0]["close"] == pytest.approx(10.0)
    assert adj[0]["volume"] == pytest.approx(100.0)
    assert adj[1]["close"] == pytest.approx(10.0)
    assert adj[1]["volume"] == pytest.approx(100.0)
    assert adj[2]["close"] == pytest.approx(10.0)
    assert adj[2]["volume"] == pytest.approx(100.0)


def test_adjust_per_share_metric():
    actions = _ahcl_actions()
    assert ca.adjust_per_share_metric(50.0, actions, "2026-03-31") == pytest.approx(5.0)
    assert ca.adjust_per_share_metric(5.0, actions, "2026-04-24") == pytest.approx(5.0)
    assert ca.adjust_per_share_metric(5.0, actions, "2026-09-30") == pytest.approx(5.0)
    with pytest.raises(ValueError):
        ca.adjust_per_share_metric(float("nan"), actions, "2026-03-31")


def test_reconcile_vendor_eps_variants():
    actions = _ahcl_actions()

    matched = ca.reconcile_vendor_eps(5.00, 5.05, actions, label_a="Screener", label_b="BSE")
    assert matched["matched"] is True
    assert matched["mismatch_kind"] == "none"

    unadj_a = ca.reconcile_vendor_eps(50.0, 5.0, actions, label_a="Yahoo", label_b="BSE")
    assert unadj_a["matched"] is False
    assert unadj_a["mismatch_kind"] == "split_bonus_unadjusted"
    assert unadj_a["suspected_unadjusted"] == "Yahoo"
    assert unadj_a["expected_factor"] == pytest.approx(10.0)
    assert unadj_a["adjusted_eps_a"] == pytest.approx(5.0)

    unadj_b = ca.reconcile_vendor_eps(5.0, 50.0, actions, label_a="BSE", label_b="Screener")
    assert unadj_b["matched"] is False
    assert unadj_b["mismatch_kind"] == "split_bonus_unadjusted"
    assert unadj_b["suspected_unadjusted"] == "Screener"

    neg_unadj = ca.reconcile_vendor_eps(-50.0, -5.0, actions)
    assert neg_unadj["mismatch_kind"] == "split_bonus_unadjusted"

    partial = ca.reconcile_vendor_eps(25.0, 5.0, actions, label_a="FeedA", label_b="BSE")
    assert partial["matched"] is False
    assert partial["mismatch_kind"] == "partial_corporate_action"
    assert "split" in partial["matched_partial_action"]

    sign = ca.reconcile_vendor_eps(5.0, -5.0, actions)
    assert sign["mismatch_kind"] == "sign_mismatch"

    other = ca.reconcile_vendor_eps(12.0, 8.0, actions)
    assert other["mismatch_kind"] == "other_discrepancy"

    missing = ca.reconcile_vendor_eps(None, 5.0, actions)
    assert missing["mismatch_kind"] == "missing_input"

    zero_match = ca.reconcile_vendor_eps(0.0, 0.0, actions)
    assert zero_match["matched"] is True

    zero_gap = ca.reconcile_vendor_eps(0.0, 5.0, actions)
    assert zero_gap["mismatch_kind"] == "other_discrepancy"

    for res in (matched, unadj_a, unadj_b, neg_unadj, partial, sign, other, missing, zero_match, zero_gap):
        assert res["plain_label"]
        assert res["tooltip"]
        _assert_strict_json(res)

    with pytest.raises(ValueError):
        ca.reconcile_vendor_eps(float("nan"), 5.0, actions)
