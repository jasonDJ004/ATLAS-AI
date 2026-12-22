"""Live interactive 2D HTML sensitivity charts. Static images and PDFs are disabled."""

from datetime import date
import json
from math import isfinite
from pathlib import Path
import re

TEMPLATE_PATH = Path(__file__).with_name("visuals_2d.html")
BLOCKED_FORMATS = frozenset({"png", "pdf", "svg", "jpg", "jpeg"})
DISABLED_MSG = (
    "Static image and PDF generation is disabled; use live interactive 2D HTML ('html')."
)

_AGENT_SCENARIO_META = {
    "normal_portfolio": ("ATLAS", "Normal Portfolio", "Portfolio"),
    "crash_stress": ("SENTINEL", "Crash Stress", "Crash"),
    "critical_veto": ("SENTINEL", "Critical Veto", "Veto"),
    "protected_sale_block": ("SENTINEL", "Protected Block", "Protect"),
    "stale_data_wait": ("ATLAS", "Stale Data WAIT", "Stale"),
    "peer_valuation_check": ("ORACLE", "Peer Valuation", "Peers"),
    "technical_20bar_range": ("ORACLE", "20-Bar Range", "20-Bar"),
    "screener_ranking": ("ORACLE", "Screener Rank", "Screener"),
    "intelligence_snapshot": ("ORACLE", "Intel Snapshot", "Intel"),
}


def _check_fmt(fmt):
    if not isinstance(fmt, str):
        raise ValueError(DISABLED_MSG)
    norm = fmt.strip().lower()
    if norm in BLOCKED_FORMATS:
        raise ValueError(DISABLED_MSG)
    if norm != "html":
        raise ValueError(DISABLED_MSG)
    return norm


def _amount(x):
    if (
        isinstance(x, bool)
        or not isinstance(x, (int, float))
        or not isfinite(x)
        or not 0 < x <= 1e15
    ):
        raise ValueError("Expected a positive finite number")
    return float(x)


def _safe_json(obj):
    raw = json.dumps(obj, allow_nan=False, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_2d_html(payload):
    """Inject a JSON-serializable 2D payload into the offline HTML5 Canvas viewer."""
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    marker = "__ATLAS_2D_DATA__"
    if marker not in template:
        raise RuntimeError("Missing data placeholder in visuals_2d.html")
    return template.replace(marker, _safe_json(payload), 1)


def _build_response(kind, title, as_of, synthetic, data, extra=None):
    payload = dict(
        kind=kind,
        title=title,
        as_of=as_of,
        synthetic=bool(synthetic),
        format="html",
        interactive_2d=True,
        data=data,
    )
    html = render_2d_html(payload)
    result = dict(payload, html=html)
    if extra:
        result.update(extra)
    return result


def _linspace(start, stop, count):
    if count <= 1:
        return [float(start)]
    step = (stop - start) / (count - 1)
    return [round(start + i * step, 4) for i in range(count)]


def valuation(symbol, as_of, price, eps, multiples, *, synthetic=False, fmt="html"):
    """Live 2D price surface over EPS changes and three explicit P/E assumptions."""
    _check_fmt(fmt)
    if not re.fullmatch(r"(?:NSE:|BSE:)?[A-Z0-9][A-Z0-9.&_-]{0,17}", symbol):
        raise ValueError("Use an exchange symbol")
    price, eps = _amount(price), _amount(eps)
    low, base, high = map(_amount, multiples)
    if not low < base < high:
        raise ValueError("Supply three increasing P/E assumptions")
    day = date.fromisoformat(as_of).strftime("%d %b %Y")
    points = [(-20, low), (0, base), (0, high)]
    scenarios = [
        dict(
            case=f"{'EPS −20%' if x else 'Flat EPS'}   /   {y:g}× P/E",
            eps_change=x,
            multiple=y,
            inr=round(eps * (1 + x / 100.0) * y, 4),
            percent=round(((eps * (1 + x / 100.0) * y) / price - 1.0) * 100.0, 4),
        )
        for x, y in points
    ]
    xs = _linspace(-30, 20, 15)
    ys = _linspace(low, high, 13)
    z_grid = [[round(eps * (1 + x / 100.0) * y, 2) for x in xs] for y in ys]
    data = dict(
        symbol=symbol,
        reference=price,
        eps=eps,
        xs=xs,
        ys=ys,
        z_grid=z_grid,
        scenarios=scenarios,
        subtitle="EPS shock × P/E multiple implied price surface vs current price plane.",
        footnote="Implied price = EPS × P/E. Dividends and charges excluded.",
    )
    return _build_response(
        "valuation",
        f"{symbol} · Implied Share Price",
        day,
        synthetic,
        data,
        extra=dict(scenarios=scenarios, reference=price),
    )


def stress(as_of, invested, *, synthetic=False, fmt="html"):
    """Live 2D portfolio crash surface × invested exposure, with cash excluded."""
    _check_fmt(fmt)
    invested = _amount(invested)
    day = date.fromisoformat(as_of).strftime("%d %b %Y")
    declines = (10, 20, 30)
    scenarios = [
        dict(
            case=f"{d}% decline",
            decline=d,
            inr=round(invested * d / 100.0, 4),
            percent=float(d),
        )
        for d in declines
    ]
    xs = _linspace(0, 100, 13)
    ys = _linspace(0, 40, 13)
    z_loss = [[round(invested * (x / 100.0) * (y / 100.0), 2) for x in xs] for y in ys]
    z_remaining = [[round(invested - v, 2) for v in row] for row in z_loss]
    data = dict(
        reference=invested,
        xs=xs,
        ys=ys,
        z_loss=z_loss,
        z_remaining=z_remaining,
        scenarios=scenarios,
        subtitle="Portfolio drawdown loss & remaining value vs invested baseline (cash excluded).",
        footnote="Loss = invested value × exposure retained × market decline. Uniform shock.",
    )
    return _build_response(
        "stress",
        "Portfolio · Market Decline Stress",
        day,
        synthetic,
        data,
        extra=dict(scenarios=scenarios, reference=invested),
    )


def peers(report, fmt="html"):
    """Live 2D direct peer comparison columns/scatter with peer median plane."""
    from .peers import LABELS

    _check_fmt(fmt)
    rows = report["rows"]
    main = rows[0]
    if len(rows) > 6:
        raise ValueError("Use the table for more than five peers")
    primary = report["primary"]
    risk_key = "gnpa" if main["model"] == "lender" else "debt_equity"
    keys = (primary, "roe", risk_key)
    if len(rows) < 3 or any(r["metrics"][k] is None for r in rows for k in keys):
        raise ValueError(
            "Need a target and at least two peers with complete chart axes"
        )
    points = []
    for r in rows:
        m = r["metrics"]
        points.append(
            dict(
                symbol=r["symbol"],
                issuer=r.get("issuer", r["symbol"]),
                primary=round(float(m[primary]), 4),
                roe_pct=round(float(m["roe"]) * 100.0, 2),
                risk_val=round(float(m[risk_key]) * (100.0 if risk_key == "gnpa" else 1.0), 4),
            )
        )
    median_primary = report.get("stats", {}).get(primary, {}).get("median")
    data = dict(
        symbol=main["symbol"],
        industry=main.get("industry", ""),
        primary_key=primary,
        primary_label=LABELS[primary],
        risk_label="GNPA (%)" if risk_key == "gnpa" else "D/E (×)",
        median_primary=round(float(median_primary), 4) if median_primary is not None else None,
        premium=report.get("premium"),
        points=points,
        subtitle=report.get("brief", ""),
        footnote=f"{main['period']} · {main['basis'].title()} · Peer median excludes the subject company.",
    )
    return _build_response(
        "peers",
        f"{main['symbol']} · Direct Peer Comparison",
        main["as_of"],
        report.get("synthetic", False),
        data,
        extra=dict(brief=report.get("brief", "")),
    )


def agents_compare(report, *, fmt="html", synthetic=True, as_of=None):
    """Convert engine.agent_bench output into a live 2D multi-agent comparison view."""
    _check_fmt(fmt)
    py = report["python"]
    rs = report.get("rust")
    speedup_map = report.get("speedup") or {}
    parity_map = (report.get("parity") or {}).get("scenarios") or {}
    day = date.fromisoformat(as_of).strftime("%d %b %Y") if as_of else date.today().strftime("%d %b %Y")

    rows = []
    for name, pm in py.get("metrics", {}).items():
        agent, label, short = _AGENT_SCENARIO_META.get(
            name, ("ATLAS", name.replace("_", " ").title(), name[:7])
        )
        rm = rs.get("metrics", {}).get(name) if isinstance(rs, dict) else None
        p_info = parity_map.get(name) or {}
        p_status = p_info.get("status", "n/a")
        py_vals = None
        if p_status != "skipped" and pm:
            py_vals = {
                k: round(float(pm[k]), 4)
                for k in ("p50", "p95", "p99", "mean")
                if k in pm and pm[k] is not None
            }
        rs_vals = None
        if rm:
            rs_vals = {
                k: round(float(rm[k]), 4)
                for k in ("p50", "p95", "p99", "mean")
                if k in rm and rm[k] is not None
            }
        sp = speedup_map.get(name)
        rows.append(
            dict(
                scenario=name,
                agent=agent,
                label=label,
                short=short,
                py=py_vals,
                rs=rs_vals,
                speedup=round(float(sp), 3) if sp is not None else None,
                parity=p_status.upper(),
            )
        )

    parity_all = report.get("parity")
    summary = dict(
        runs=py.get("runs"),
        paths=py.get("paths"),
        scenarios=len(rows),
        py_shared_ms=round(float(py.get("shared_total_ms", 0.0)), 2),
        rs_shared_ms=round(float(rs.get("shared_total_ms", 0.0)), 2) if isinstance(rs, dict) else None,
        shared_speedup=round(float(speedup_map["shared_total"]), 2) if "shared_total" in speedup_map else None,
        suite_speedup=round(float(speedup_map["suite_total"]), 2) if "suite_total" in speedup_map else None,
        parity="PASS" if (parity_all and parity_all.get("all_ok")) else ("FAIL" if parity_all else "n/a"),
    )
    data = dict(
        summary=summary,
        rows=rows,
        subtitle=(
            f"Python vs Rust latency & speedup across {summary['runs']} runs × "
            f"{summary['scenarios']} scenarios ({summary['paths']} MC paths)."
        ),
        footnote="Synthetic benchmark harness comparing Python and optional Rust backend.",
    )
    return _build_response(
        "agents",
        "ATLAS · SENTINEL · ORACLE Benchmark",
        day,
        synthetic,
        data,
        extra=dict(summary=summary),
    )


TIMEFRAMES = ("1D", "5D", "1M", "6M", "1Y", "3Y", "5Y")


def price_levels(
    symbol,
    as_of,
    *,
    series_by_tf=None,
    current_price=None,
    supports=None,
    resistances=None,
    default_tf="1M",
    subtitle="",
    footnote="",
    synthetic=False,
    fmt="html",
):
    """Live 2D price chart with 1D/5D/1M/6M/1Y/3Y/5Y tabs and overlaid Support/Resistance lines.

    Never fabricates missing bars: timeframes without verified points remain empty and are labeled
    honestly in the viewer.
    """
    _check_fmt(fmt)
    if not re.fullmatch(r"(?:NSE:|BSE:)?[A-Z0-9][A-Z0-9.&_-]{0,17}", symbol):
        raise ValueError("Use an exchange symbol")
    day = date.fromisoformat(as_of).strftime("%d %b %Y")
    cur = _amount(current_price) if current_price is not None else None

    clean_series = {}
    for tf in TIMEFRAMES:
        raw_pts = (series_by_tf or {}).get(tf) or []
        pts = []
        for p in raw_pts:
            if not isinstance(p, dict) or "t" not in p or "c" not in p:
                continue
            pts.append({"t": str(p["t"]), "c": round(_amount(p["c"]), 4)})
        clean_series[tf] = pts

    def _clean_levels(items, prefix):
        out = []
        for idx, item in enumerate(items or [], 1):
            if isinstance(item, dict):
                lbl = str(item.get("label") or f"{prefix}{idx}")
                val = round(_amount(item["price"]), 4)
            else:
                lbl = f"{prefix}{idx}"
                val = round(_amount(item), 4)
            out.append({"label": lbl, "price": val})
        return out

    sup = _clean_levels(supports, "S")
    res = _clean_levels(resistances, "R")

    chosen = default_tf if default_tf in TIMEFRAMES else "1M"
    if not clean_series[chosen]:
        for tf in TIMEFRAMES:
            if clean_series[tf]:
                chosen = tf
                break

    data = dict(
        symbol=symbol,
        timeframes=list(TIMEFRAMES),
        default_tf=chosen,
        current_price=round(cur, 4) if cur is not None else None,
        series=clean_series,
        supports=sup,
        resistances=res,
        subtitle=subtitle,
        footnote=footnote or "Only verified observations are plotted; missing timeframes are never invented.",
    )
    return _build_response(
        "price",
        f"{symbol} · Price with Support & Resistance",
        day,
        synthetic,
        data,
        extra=dict(supports=sup, resistances=res, default_tf=chosen),
    )


TRADING_TEMPLATE_PATH = Path(__file__).with_name("trading_chart.html")
LWC_BUNDLE_PATH = Path(__file__).with_name("vendor") / "lightweight-charts-4.2.3.js"


def trading_chart(
    symbol,
    as_of,
    *,
    title=None,
    series_by_tf=None,
    current_price=None,
    supports=None,
    resistances=None,
    exchanges=None,
    order_flow=None,
    markers=None,
    benchmark=None,
    default_tf="1Y",
    subtitle="",
    source="Real OHLCV",
    synthetic=False,
    fmt="html",
):
    """Render a self-contained TradingView Lightweight Charts v4.2.3 view with Tickertape-style UI.

    Inlines the vendored Apache-2.0 library so it works offline inside sandboxed chat iframes.
    Per-second buy/sell counts are only displayed when a verified live `order_flow` dict is passed.
    Static image/PDF formats remain strictly disabled.
    """
    _check_fmt(fmt)
    if not re.fullmatch(r"(?:NSE:|BSE:)?[A-Z0-9][A-Z0-9.&_-]{0,17}", symbol):
        raise ValueError("Use an exchange symbol")
    day = date.fromisoformat(as_of).strftime("%d %b %Y")
    cur = _amount(current_price) if current_price is not None else None

    def _clean_series_map(raw_map):
        out = {}
        for tf in TIMEFRAMES:
            raw_bars = (raw_map or {}).get(tf) or []
            seen = set()
            bars = []
            for b in raw_bars:
                if not isinstance(b, dict) or "time" not in b:
                    continue
                t = b["time"]
                if t in seen:
                    continue
                o, h, l, c = b.get("open"), b.get("high"), b.get("low"), b.get("close")
                if not all(isinstance(v, (int, float)) and isfinite(v) and v > 0 for v in (o, h, l, c)):
                    continue
                seen.add(t)
                vol = b.get("volume", 0)
                vol = float(vol) if isinstance(vol, (int, float)) and isfinite(vol) and vol >= 0 else 0.0
                bars.append(
                    {
                        "time": int(t) if isinstance(t, int) else str(t),
                        "open": round(float(o), 4),
                        "high": round(float(h), 4),
                        "low": round(float(l), 4),
                        "close": round(float(c), 4),
                        "volume": round(vol, 2),
                    }
                )
            out[tf] = bars
        return out

    clean_series = _clean_series_map(series_by_tf)
    clean_benchmark = None
    if isinstance(benchmark, dict) and benchmark.get("series_by_tf"):
        bm_series = _clean_series_map(benchmark.get("series_by_tf"))
        if any(bm_series.values()):
            clean_benchmark = {
                "label": str(benchmark.get("label") or "NIFTY 50"),
                "symbol": str(benchmark.get("symbol") or "^NSEI"),
                "series": bm_series,
            }

    def _clean_levels(items, prefix):
        out = []
        for idx, item in enumerate(items or [], 1):
            if isinstance(item, dict):
                lbl = str(item.get("label") or f"{prefix}{idx}")
                val = round(_amount(item["price"]), 4)
            else:
                lbl = f"{prefix}{idx}"
                val = round(_amount(item), 4)
            out.append({"label": lbl, "price": val})
        return out

    sup = _clean_levels(supports, "S")
    res = _clean_levels(resistances, "R")

    default_exch = "BSE" if symbol.startswith("BSE:") else "NSE"
    valid_exchanges = [
        str(e).upper() for e in (exchanges or [default_exch]) if str(e).upper() in {"NSE", "BSE"}
    ] or [default_exch]

    clean_flow = None
    if isinstance(order_flow, dict) and order_flow.get("live"):
        bps = order_flow.get("buy_per_sec")
        sps = order_flow.get("sell_per_sec")
        if all(isinstance(v, (int, float)) and isfinite(v) and v >= 0 for v in (bps, sps)):
            clean_flow = dict(
                live=True,
                buy_per_sec=round(float(bps), 2),
                sell_per_sec=round(float(sps), 2),
                as_of=str(order_flow.get("as_of") or day),
            )

    chosen = default_tf if default_tf in TIMEFRAMES and clean_series[default_tf] else None
    if chosen is None:
        for tf in ("1Y", "6M", "1M", "5D", "1D", "3Y", "5Y"):
            if clean_series[tf]:
                chosen = tf
                break
    chosen = chosen or "1Y"

    payload = dict(
        kind="trading",
        symbol=symbol,
        title=title or symbol,
        as_of=day,
        synthetic=bool(synthetic),
        format="html",
        interactive_2d=True,
        engine="lightweight-charts-4.2.3",
        source=source,
        subtitle=subtitle,
        exchanges=valid_exchanges,
        order_flow=clean_flow,
        markers=list(markers) if markers else [],
        benchmark=clean_benchmark,
        timeframes=list(TIMEFRAMES),
        default_tf=chosen,
        current_price=round(cur, 4) if cur is not None else None,
        series=clean_series,
        supports=sup,
        resistances=res,
    )
    tpl = TRADING_TEMPLATE_PATH.read_text(encoding="utf-8")
    bundle = LWC_BUNDLE_PATH.read_text(encoding="utf-8").replace("</script", "<\\/script")
    html = (
        tpl.replace("__ATLAS_LWC_BUNDLE__", bundle, 1)
        .replace("__ATLAS_TRADING_DATA__", _safe_json(payload), 1)
    )
    return dict(payload, data=payload, html=html)
