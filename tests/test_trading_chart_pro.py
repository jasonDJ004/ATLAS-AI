"""Tests for institutional Pro upgrades in engine/trading_chart.html."""

from pathlib import Path
import re
import shutil
import subprocess

import pytest

from engine import visuals

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "engine" / "trading_chart.html"

REQUIRED_TOOLBAR_IDS = (
    "btn-area",
    "btn-candle",
    "btn-line",
    "btn-sma",
    "btn-ema",
    "btn-bb",
    "btn-vwap",
    "btn-fib",
    "btn-sr",
    "btn-vol",
    "btn-rsi",
    "btn-macd",
    "btn-bm",
    "btn-zout",
    "btn-zin",
    "btn-fit",
    "btn-save",
    "btn-theme",
)


def _sample_bars():
    return [
        {
            "time": f"2026-12-{d:02d}",
            "open": 100.0 + d * 1.5,
            "high": 102.0 + d * 1.6,
            "low": 98.5 + d * 1.4,
            "close": 101.0 + d * 1.5,
            "volume": 10000 + d * 500,
        }
        for d in range(1, 26)
    ]


def _render_sample():
    bars = _sample_bars()
    bm = [
        {
            "time": b["time"],
            "open": 24000.0 + i * 20,
            "high": 24060.0 + i * 20,
            "low": 23940.0 + i * 20,
            "close": 24020.0 + i * 20,
            "volume": 0,
        }
        for i, b in enumerate(bars)
    ]
    return visuals.trading_chart(
        "NSE:DEMO",
        "2026-12-23",
        title="Demo Terminal",
        current_price=bars[-1]["close"],
        series_by_tf={"1M": bars, "1Y": bars},
        supports=[{"label": "S1 20-bar Low", "price": 105.0}],
        resistances=[{"label": "R1 20-bar High", "price": 145.0}],
        benchmark={"label": "NIFTY 50", "symbol": "^NSEI", "series_by_tf": {"1M": bm, "1Y": bm}},
        markers=[
            {
                "time": bars[10]["time"],
                "position": "aboveBar",
                "color": "#f59e0b",
                "shape": "arrowDown",
                "text": "R1 Test",
                "note": "Tested resistance",
            }
        ],
        default_tf="1M",
        synthetic=True,
        fmt="html",
    )


def _extract_last_inline_script(html: str) -> str:
    scripts = re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", html, flags=re.DOTALL | re.IGNORECASE)
    assert scripts, "No <script> tags found"
    return scripts[-1]


def test_trading_chart_pro_controls_and_features():
    res = _render_sample()
    html = res["html"]

    assert res["kind"] == "trading"
    assert res["format"] == "html"
    assert res["interactive_2d"] is True

    # New Pro toggles and indicator/retracement helpers
    assert 'id="btn-vwap"' in html
    assert 'id="btn-fib"' in html
    assert "calcVWAP" in html
    assert "calcFibLevels" in html
    for ratio in ("0.236", "0.382", "0.5", "0.618"):
        assert ratio in html, f"Missing Fibonacci ratio {ratio}"

    # Live crosshair Floor/Ceiling distance & VWAP readout strings
    assert "to Ceiling (R1)" in html
    assert "to Floor (S1)" in html
    assert "VWAP n/a (no vol)" in html
    assert "Avg Fair Price" in html
    assert "Pullback Levels" in html

    # Existing core functionality preserved
    assert "S/R: Auto" in html
    assert "S/R: Daily" in html
    assert "S/R: Off" in html
    assert "vs NIFTY" in html
    assert 'id="events-bar"' in html
    assert 'id="rsi-pane"' in html
    assert 'id="macd-pane"' in html
    assert "Save HTML" in html
    assert "inBenchmarkMode" in html


def test_every_toolbar_button_has_plain_english_tooltip():
    html = _render_sample()["html"]
    for btn_id in REQUIRED_TOOLBAR_IDS:
        m = re.search(rf'<button[^>]*id="{re.escape(btn_id)}"[^>]*>', html)
        assert m is not None, f"Missing toolbar button #{btn_id}"
        tag = m.group(0)
        tm = re.search(r'title="([^"]+)"', tag)
        assert tm is not None and len(tm.group(1).strip()) >= 12, (
            f"Button #{btn_id} is missing a helpful plain-English title tooltip: {tag}"
        )


def test_zero_svg_zero_external_cdn_and_no_static_exports():
    html = _render_sample()["html"]
    bundle = visuals.LWC_BUNDLE_PATH.read_text(encoding="utf-8").replace("</script", "<\\/script")
    non_vendor_html = html.replace(bundle, "")

    assert "<svg" not in non_vendor_html.lower()
    assert "<img" not in non_vendor_html.lower()
    assert not re.search(r'<script[^>]+src\s*=', html, flags=re.IGNORECASE)
    assert not re.search(r'<link[^>]+href\s*=\s*["\']https?://', html, flags=re.IGNORECASE)
    assert not re.search(r'url\(\s*["\']?https?://', html, flags=re.IGNORECASE)

    # Template itself must have zero external URLs or SVGs
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    assert "http://" not in tpl
    assert "https://" not in tpl
    assert "<svg" not in tpl.lower()
    assert "<img" not in tpl.lower()


@pytest.mark.parametrize("fmt", ["png", "pdf", "svg", "jpg", "jpeg"])
def test_static_formats_remain_blocked(fmt):
    with pytest.raises(ValueError):
        visuals.trading_chart("NSE:DEMO", "2026-12-23", fmt=fmt)


def test_inline_script_node_syntax_and_indicator_math(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    # 1. Validate syntax on the rendered final inline script
    rendered_html = _render_sample()["html"]
    rendered_js = _extract_last_inline_script(rendered_html)
    js_file = tmp_path / "trading_chart_inline.js"
    js_file.write_text(rendered_js, encoding="utf-8")
    proc = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True)
    assert proc.returncode == 0, f"node --check failed on rendered script: {proc.stderr}"

    # 2. Validate syntax on the source template's final inline script too
    tpl_js = _extract_last_inline_script(TEMPLATE_PATH.read_text(encoding="utf-8"))
    tpl_js_file = tmp_path / "trading_chart_tpl.js"
    tpl_js_file.write_text(tpl_js, encoding="utf-8")
    proc_tpl = subprocess.run([node, "--check", str(tpl_js_file)], capture_output=True, text=True)
    assert proc_tpl.returncode == 0, f"node --check failed on template script: {proc_tpl.stderr}"

    # 3. Verify calcVWAP & calcFibLevels math directly in Node
    m_start = tpl_js.index("const FIB_RATIOS =")
    m_end = tpl_js.index("function updateFibTooltip()")
    snippet = tpl_js[m_start:m_end]
    runner = f"""
const assert = require("assert");
{snippet}
// Zero volume hides gracefully
assert.deepStrictEqual(calcVWAP([
  {{ time: "2026-12-01", high: 110, low: 90, close: 100, volume: 0 }},
  {{ time: "2026-12-02", high: 120, low: 100, close: 110, volume: 0 }},
]), []);
// Leading zero volume skipped, cumulative typical*vol / vol exact
const vw = calcVWAP([
  {{ time: "d0", high: 50, low: 50, close: 50, volume: 0 }},
  {{ time: "d1", high: 105, low: 95, close: 100, volume: 100 }},
  {{ time: "d2", high: 130, low: 110, close: 120, volume: 300 }},
]);
assert.strictEqual(vw.length, 2);
assert.strictEqual(vw[0].time, "d1");
assert(Math.abs(vw[0].value - 100) < 1e-9);
assert(Math.abs(vw[1].value - 115) < 1e-9);

// Upswing Fib (100 -> 200)
const fibUp = calcFibLevels([
  {{ low: 100, high: 110 }},
  {{ low: 150, high: 200 }},
]);
assert.strictEqual(fibUp.upswing, true);
assert(Math.abs(fibUp.levels[0].price - 176.4) < 1e-9);
assert(Math.abs(fibUp.levels[1].price - 161.8) < 1e-9);
assert(Math.abs(fibUp.levels[2].price - 150.0) < 1e-9);
assert(Math.abs(fibUp.levels[3].price - 138.2) < 1e-9);

// Downswing Fib (200 -> 100)
const fibDn = calcFibLevels([
  {{ low: 190, high: 200 }},
  {{ low: 100, high: 150 }},
]);
assert.strictEqual(fibDn.upswing, false);
assert(Math.abs(fibDn.levels[0].price - 123.6) < 1e-9);
assert(Math.abs(fibDn.levels[1].price - 138.2) < 1e-9);
assert(Math.abs(fibDn.levels[2].price - 150.0) < 1e-9);
assert(Math.abs(fibDn.levels[3].price - 161.8) < 1e-9);

// Flat range returns null
assert.strictEqual(calcFibLevels([{{ low: 100, high: 100 }}, {{ low: 100, high: 100 }}]), null);
console.log("OK");
"""
    math_proc = subprocess.run([node, "-e", runner], capture_output=True, text=True)
    assert math_proc.returncode == 0, f"JS indicator math check failed: {math_proc.stderr}"
    assert "OK" in math_proc.stdout
