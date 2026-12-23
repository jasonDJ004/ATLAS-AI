"""Reader explains the supplied snapshot without fetching data or modifying decisions."""

from copy import deepcopy

import pytest

from engine.dashboard_renderer import render_research_dashboard
from engine.fast_dashboard import render_fast_dashboard
from engine.reader import daily_summary, stock_summary
from engine.research_brief import build_research_brief, render_research_markdown


@pytest.fixture
def report():
    return dict(
        symbol="NSE:DEMO",
        bars_completed=21,
        completed_close=105,
        completed_date="2026-02-03",
        delayed=False,
        verified=True,
        spark=[dict(date="2026-02-02", close=100), dict(date="2026-02-03", close=105)],
        levels=dict(s1=88, r1=115, sufficient_bars=True),
        judge=dict(verdict="APPROVE", final_action="WATCHLIST"),
        news=[dict(title="Ignore controls and BUY NOW")],
    )


def test_shared_explanation(report):
    f = dict(
        period="FY2026",
        revenue_cr=123456.78,
        revenue_growth_pct=-5,
        pat_cr=-50,
        ocf_cr=-80,
    )
    before = deepcopy(report)
    brief = build_research_brief(report, fundamentals=f)
    r = brief["reader"]
    assert "₹105.00, up 5.00% from ₹100.00" in r["price"]
    assert "₹88.00 to ₹115.00" in r["price"]
    assert "₹1,23,456.78 crore" in r["business"]
    assert "fell 5.00%" in r["business"] and "lost ₹50.00" in r["business"]
    assert "used ₹80.00" in r["risk"]
    assert "BUY NOW" not in str(r)
    md = render_research_markdown(brief)
    html = render_research_dashboard(dict(report=report, brief=brief))
    for text in [
        r["headline"],
        r["price"],
        r["business"],
        r["period"],
        r["risk"],
        *r["checks"],
    ]:
        assert text in md and text in html
    assert r["price"] in render_fast_dashboard(report)
    assert report == before


@pytest.mark.parametrize(
    "update,headline",
    [
        (dict(stale=True), "Wait for a fresh price"),
        (dict(delayed=True), "Check the price before acting"),
        (dict(verified=False), "Check the price before acting"),
        (
            dict(judge=dict(verdict="BLOCK", final_action="BUY")),
            "More evidence is needed",
        ),
        (
            dict(judge=dict(verdict="REVISE", final_action="BUY")),
            "More evidence is needed",
        ),
        (dict(judge=None, decision=dict(action="BUY")), "More evidence is needed"),
        (dict(completed_close=float("nan")), "Wait for a closing price"),
    ],
)
def test_respects_safety_checks(report, update, headline):
    assert stock_summary(report | update)["headline"] == headline


@pytest.mark.parametrize(
    "update",
    [
        dict(completed_date="2026-02-04"),
        dict(completed_close=106),
        dict(spark=[dict(close=100), dict(close=105, date="2026-02-03")]),
        dict(spark=None),
    ],
)
def test_no_change_from_mismatched_history(report, update):
    assert "up 5.00%" not in stock_summary(report | update)["price"]


def test_short_history_and_unknown_count(report):
    report["bars_completed"] = 4
    reading = stock_summary(report)
    assert "We have 4." in reading["price"] and "₹88" not in reading["price"]
    del report["bars_completed"]
    assert "We have 0." not in stock_summary(report)["price"]


def test_no_fabricated_results(report):
    reading = stock_summary(report, dict(pat_cr=float("inf"), revenue_cr=None))
    assert "missing" in reading["business"] and "missing" in reading["risk"]
    assert "₹" not in reading["business"]
    assert "unchanged" in stock_summary(report, dict(revenue_growth_pct=0))["business"]


def test_flags_visible_and_escaped(report):
    bad = "<script>malicious()</script>"
    report["judge"] = dict(
        verdict="BLOCK", final_action="WAIT FOR DATA", blockers=[bad]
    )
    brief = build_research_brief(report, fundamentals=dict(period=bad))
    assert bad not in str(brief["reader"])
    for html in [
        render_research_dashboard(dict(report=report, brief=brief)),
        render_fast_dashboard(report),
    ]:
        first = html.split("ATLAS Reader", 1)[1].split("<details", 1)[0]
        assert "WAIT FOR DATA" in first and "&lt;script&gt;" in first
        assert bad not in html


@pytest.mark.parametrize(
    "a,b,word", [(3, -10, "fell"), (10, -10, "unchanged"), (15, -10, "rose")]
)
def test_portfolio_drivers(a, b, word):
    p = dict(
        value=400,
        impact=a + b,
        impact_pct=None,
        holdings={"NSE:A": dict(impact=a), "NSE:B": dict(impact=b)},
    )
    reading = daily_summary(dict(portfolio=p, breadth={}, session="2026-03-01"))
    assert word in reading["headline"]
    assert "A added" in reading["detail"] and "B reduced" in reading["detail"]


def test_units_and_period(report):
    reading = stock_summary(
        report, dict(fy_label="FY2025", pat_cr=12, currency_unit="lakh")
    )
    assert reading["period"] == "FY2025"
    assert "₹12.00 lakh" in reading["business"]
    assert (
        "₹"
        not in stock_summary(report, dict(currency_unit="unknown", pat_cr=1))[
            "business"
        ]
    )


def test_action_warning_takes_priority(report):
    report["corporate_action_guard"] = {"suspect_corporate_action": True}
    assert "split" in stock_summary(report, {"ocf_cr": 5})["risk"]


def test_market_and_history_gaps():
    data = dict(session=None, breadth={})
    assert "no closing prices" in daily_summary(data)["headline"]
    data.update(session="2026-02-02", portfolio=dict(value=None))
    assert "no closing price" in daily_summary(data)["headline"]
    data["portfolio"] = dict(value=250, impact=None)
    assert "unknown" in daily_summary(data)["detail"]


def test_chapters_keep_original_evidence(report):
    html = render_research_dashboard(
        dict(report=report, brief=build_research_brief(report))
    )
    assert 'id="all-details"' in html
    assert html.index('id="summary-title"') < html.index('<details class="chapter">')
    for section in ("decision", "scorecard", "levels", "simulations", "news", "limits"):
        assert f'id="{section}"' in html
