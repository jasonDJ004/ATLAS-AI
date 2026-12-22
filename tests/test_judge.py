from engine.contracts import AtlasDecision, OracleReport, SentinelReport
from engine.judge import assess_decision


def _base_oracle(**kw):
    defaults = dict(
        as_of="2026-12-22",
        events=[{"summary": "Order win", "direction": "positive"}],
        peer_stats={"valid_count": 3, "premium": -0.08},
        levels_20={"close": 100.0, "support": 95.0, "resistance": 112.0},
        stale_flags=[],
        gaps=[],
        confidence=0.75,
        provenance="broker_verified",
    )
    defaults.update(kw)
    return OracleReport(**defaults)


def _base_sentinel(**kw):
    defaults = dict(
        as_of="2026-12-22",
        threats=[{"title": "Sector margin pressure", "severity": "medium"}],
        exposure={"weight_pct": 8.0, "exit_days": 1.2},
        vetoes=[],
        gaps=[],
        confidence=0.75,
        provenance="code_computed",
    )
    defaults.update(kw)
    return SentinelReport(**defaults)


def _base_decision(**kw):
    defaults = dict(
        symbol="NSE:TEST",
        action="BUY",
        confidence=0.70,
        rationale="Strong order book, 8% discount to peers, and favorable 2.4x R:R near support.",
        bull_case="Order book expansion and margin recovery.",
        bear_case="Working capital cycle could stretch in H2.",
        invalidation="Daily close below ₹94.00 or order cancellation.",
        review_date="2027-03-22",
    )
    defaults.update(kw)
    return AtlasDecision(**defaults)


def test_judge_approves_complete_well_supported_buy():
    v = assess_decision(_base_decision(), _base_sentinel(), _base_oracle())
    assert v.verdict == "APPROVE"
    assert v.score == 100
    assert v.final_action == "BUY"
    assert v.reward_risk == 2.4
    assert not v.blockers
    assert not v.warnings


def test_judge_blocks_stale_data_to_wait():
    oracle = _base_oracle(stale_flags=["quote_older_than_1d"])
    v = assess_decision(_base_decision(), _base_sentinel(), oracle)
    assert v.verdict == "BLOCK"
    assert v.final_action == "WAIT FOR DATA"
    assert any("stale_data" in b for b in v.blockers)


def test_judge_blocks_critical_veto_on_buy():
    sentinel = _base_sentinel(vetoes=["auditor_resignation"])
    v = assess_decision(_base_decision(action="ACCUMULATE"), sentinel, _base_oracle())
    assert v.verdict == "BLOCK"
    assert v.final_action == "AVOID"
    assert any("critical_veto" in b for b in v.blockers)


def test_judge_blocks_sell_on_protected_holding():
    v = assess_decision(
        _base_decision(symbol="NSE:TATASILVER", action="SELL"),
        _base_sentinel(),
        _base_oracle(),
        protected_symbols={"TATASILVER"},
    )
    assert v.verdict == "BLOCK"
    assert v.final_action == "HOLD"
    assert any("protected_holding" in b for b in v.blockers)


def test_judge_revises_missing_invalidation_and_counter_case():
    dec = _base_decision(bear_case="", invalidation="")
    v = assess_decision(dec, _base_sentinel(), _base_oracle())
    assert v.verdict == "REVISE"
    assert any("missing_counter_case" in w for w in v.warnings)
    assert any("missing_invalidation" in w for w in v.warnings)


def test_judge_caps_overconfidence_and_warns_poor_rr():
    oracle = _base_oracle(
        gaps=["missing_q3_cashflow"],
        levels_20={"close": 110.0, "support": 95.0, "resistance": 112.0},
        peer_stats={"valid_count": 1},
        provenance="public_delayed",
    )
    v = assess_decision(_base_decision(confidence=0.90), _base_sentinel(), oracle, delayed_data=True)
    assert v.verdict == "APPROVE_WITH_WARNINGS"
    assert v.adjusted_confidence <= 0.72
    assert any("overconfident_with_gaps" in w for w in v.warnings)
    assert any("weak_reward_risk" in w for w in v.warnings)
    assert any("near_resistance" in w for w in v.warnings)
    assert any("thin_peer_set" in w for w in v.warnings)
    assert any("delayed_public_data" in w for w in v.warnings)
