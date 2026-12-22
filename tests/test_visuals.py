"""Offline tests for live interactive 2D HTML charts (no static image or PDF export)."""

import json
import re

import pytest
from engine import visuals
from engine.demo import peer_demo, visual_demo
from engine.reporting import visual_brief


def _extract_embedded_json(html: str) -> dict:
    match = re.search(
        r'<script[^>]+id="atlas-2d-data"[^>]*>(.*?)</script>',
        html,
        flags=re.DOTALL,
    )
    assert match is not None, "Missing atlas-2d-data embedded JSON script tag"
    return json.loads(match.group(1))


def _assert_live_2d_html(result: dict, expected_kind: str):
    assert result["kind"] == expected_kind
    assert result["format"] == "html"
    assert result["interactive_2d"] is True
    html = result["html"]
    assert isinstance(html, str) and "<canvas" in html
    assert "http://" not in html and "https://" not in html
    assert "b'\\x89PNG'" not in repr(result)
    assert not html.lstrip().startswith("%PDF")
    payload = _extract_embedded_json(html)
    assert payload["kind"] == expected_kind


def test_demo_live_2d_html(tmp_path):
    result = visual_demo(fmt="html")
    _assert_live_2d_html(result, "stress")
    assert "Synthetic" in result["brief"] and "₹150.00" in result["brief"]
    assert [x["inr"] for x in result["scenarios"]] == [50, 100, 150]
    assert not (tmp_path / "memory").exists()
    assert not (tmp_path / "reports").exists()
    assert not list(tmp_path.rglob("*.png"))
    assert not list(tmp_path.rglob("*.pdf"))


def test_valuation_live_2d_html(tmp_path):
    stock = dict(symbol="DEMO", price=100, eps=10, multiples=[8, 10, 12])
    result = visual_brief("2026-01-01", stock=stock, synthetic=True)
    _assert_live_2d_html(result, "valuation")
    assert [x["inr"] for x in result["scenarios"]] == [64, 100, 120]
    assert result["scenarios"][0]["percent"] == pytest.approx(-36)
    assert not list(tmp_path.rglob("*.png"))
    assert not list(tmp_path.rglob("*.pdf"))


def test_peers_live_2d_html():
    report = peer_demo()
    result = visuals.peers(report, fmt="html")
    _assert_live_2d_html(result, "peers")
    assert result["brief"]


def test_agents_compare_live_2d_html():
    sample_report = dict(
        python=dict(
            runs=10,
            paths=500,
            passed=20,
            total_cases=20,
            failed=0,
            shared_total_ms=100.0,
            suite_total_ms=100.0,
            metrics={
                "normal_portfolio": dict(mean=5.0, p50=4.8, p95=6.0, p99=6.5, total_ms=50.0),
                "technical_20bar_range": dict(mean=20.0, p50=19.0, p95=24.0, p99=25.0, total_ms=200.0),
            },
        ),
        rust=dict(
            runs=10,
            paths=500,
            passed=20,
            total_cases=20,
            failed=0,
            shared_total_ms=60.0,
            suite_total_ms=65.0,
            metrics={
                "normal_portfolio": dict(mean=4.5, p50=4.4, p95=5.2, p99=5.5, total_ms=45.0),
                "technical_20bar_range": dict(mean=5.0, p50=4.8, p95=6.0, p99=6.2, total_ms=50.0),
            },
        ),
        parity=dict(
            all_ok=True,
            tol=1e-4,
            scenarios={
                "normal_portfolio": dict(status="pass", max_abs_diff=0.0),
                "technical_20bar_range": dict(status="pass", max_abs_diff=0.0),
            },
        ),
        speedup=dict(
            normal_portfolio=1.111,
            technical_20bar_range=4.0,
            shared_total=1.667,
            suite_total=1.538,
        ),
    )
    result = visuals.agents_compare(sample_report, fmt="html", as_of="2026-01-01")
    _assert_live_2d_html(result, "agents")


@pytest.mark.parametrize("fmt", ["png", "pdf", "svg", "jpg", "jpeg", "PNG", "PDF", "../pdf"])
def test_static_formats_blocked(fmt):
    with pytest.raises(ValueError):
        visual_demo(fmt=fmt)
    with pytest.raises(ValueError):
        visuals.valuation(
            symbol="DEMO", as_of="2026-01-01", price=10, eps=1, multiples=(8, 10, 12), fmt=fmt
        )
    with pytest.raises(ValueError):
        visuals.stress("2026-01-01", 1000, fmt=fmt)
    with pytest.raises(ValueError):
        visuals.peers(peer_demo(), fmt=fmt)
    with pytest.raises(ValueError):
        visuals.price_levels("NSE:DEMO", "2026-12-22", current_price=100, fmt=fmt)


def test_price_levels_live_2d_html():
    result = visuals.price_levels(
        "NSE:DEMO",
        "2026-12-22",
        current_price=25.09,
        series_by_tf={
            "1M": [
                {"t": "2026-12-01", "c": 24.93},
                {"t": "2026-12-11", "c": 26.28},
                {"t": "2026-12-22", "c": 25.09},
            ],
            "5D": [
                {"t": "2026-12-16", "c": 25.43},
                {"t": "2026-12-18", "c": 25.73},
                {"t": "2026-12-22", "c": 25.09},
            ],
        },
        supports=[{"label": "S1 Supertrend", "price": 24.55}, {"label": "S2 100-DMA", "price": 22.63}],
        resistances=[{"label": "R1 50-DMA", "price": 26.63}, {"label": "R2 High", "price": 27.10}],
        default_tf="1M",
        synthetic=True,
        fmt="html",
    )
    _assert_live_2d_html(result, "price")
    assert result["data"]["timeframes"] == ["1D", "5D", "1M", "6M", "1Y", "3Y", "5Y"]
    assert len(result["data"]["supports"]) == 2
    assert len(result["data"]["resistances"]) == 2


def test_trading_chart_live_2d_html():
    result = visuals.trading_chart(
        "NSE:DEMO",
        "2026-12-22",
        title="Demo Corp",
        current_price=102.0,
        series_by_tf={
            "1M": [
                {"time": "2026-12-01", "open": 98.0, "high": 100.0, "low": 97.0, "close": 99.5, "volume": 100000},
                {"time": "2026-12-22", "open": 100.0, "high": 103.0, "low": 99.0, "close": 102.0, "volume": 120000},
            ]
        },
        supports=[{"label": "S1 20-bar", "price": 97.0}],
        resistances=[{"label": "R1 20-bar", "price": 103.0}],
        default_tf="1M",
        synthetic=True,
        fmt="html",
    )
    assert result["kind"] == "trading"
    assert result["engine"] == "lightweight-charts-4.2.3"
    assert result["interactive_2d"] is True
    assert result["exchanges"] == ["NSE"]
    assert result["order_flow"] is None
    assert "LightweightCharts" in result["html"]
    assert 'id="atlas-trading-data"' in result["html"]
    live = visuals.trading_chart(
        "NSE:DEMO",
        "2026-12-22",
        exchanges=["NSE", "BSE"],
        order_flow={"live": True, "buy_per_sec": 4.2, "sell_per_sec": 2.8, "as_of": "11:15 IST"},
        fmt="html",
    )
    assert live["exchanges"] == ["NSE", "BSE"]
    assert live["order_flow"]["buy_per_sec"] == 4.2
    assert live["order_flow"]["sell_per_sec"] == 2.8
    with pytest.raises(ValueError):
        visuals.trading_chart("NSE:DEMO", "2026-12-22", fmt="png")
    with pytest.raises(ValueError):
        visuals.trading_chart("NSE:DEMO", "2026-12-22", fmt="pdf")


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
