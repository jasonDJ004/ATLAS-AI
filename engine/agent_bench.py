"""Deterministic multi-agent synthetic simulation & benchmark harness.

Exercises ATLAS (synthesis/what-if/decisioning), SENTINEL (risk/stress/veto/MC),
and ORACLE (fundamentals/peers/technicals/screener/intelligence) using ONLY
synthetic data. Never reads personal files, broker credentials, or networks.

Usage:
    python3 -m engine.agent_bench --runs 100 --paths 2000
    ATLAS_RUST=1 python3 -m engine.agent_bench --runs 100 --paths 2000 --json
"""

from __future__ import annotations

import argparse
from datetime import timedelta
import json
import math
import os
from time import perf_counter
from typing import Any, Callable

import numpy as np
import pandas as pd

from .data_provider import now, opportunity, settings
from .fundamentals import fundamentals
from .monte_carlo import simulate
from .native_stats import functions as native_functions
from .peers import compare_sector
from .portfolio import holdings
from .risk_analysis import liquidity, risk, score as risk_score, tail
from .screener import screen
from .stress_testing import stress
from .technical_analysis import level_brief, technical
from .what_if import compare, scenario

DEFAULT_RUNS = 100
DEFAULT_PATHS = 2000
DEFAULT_SEED = 42


def _make_fixtures(seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Build deterministic, fully synthetic fixtures for all agent workflows."""
    rng = np.random.default_rng(seed)
    at = now()
    sessions = pd.bdate_range("2025-01-01", periods=253)

    # Multi-asset correlated daily adjusted close series (normal regime)
    factors = rng.normal(0.0006, 0.012, size=(len(sessions), 4))
    market = factors[:, 0]
    price_matrix = np.column_stack(
        [
            100.0 * np.exp(np.cumsum(0.8 * market + 0.6 * factors[:, 1])),
            150.0 * np.exp(np.cumsum(0.6 * market + 0.8 * factors[:, 2])),
            80.0 * np.exp(np.cumsum(1.1 * market + 0.5 * factors[:, 3])),
            20000.0 * np.exp(np.cumsum(market)),
        ]
    )
    prices = pd.DataFrame(
        price_matrix,
        index=sessions,
        columns=["DEMO1", "DEMO2", "DEMO3", "NIFTY"],
    )

    # Crash regime (sharp drawdown & elevated volatility)
    crash_shock = np.linspace(0.0, -0.008, len(sessions))
    crash_rng = np.random.default_rng(seed + 1)
    crash_matrix = np.column_stack(
        [
            100.0 * np.exp(np.cumsum(crash_shock + crash_rng.normal(0, 0.03, len(sessions)))),
            150.0 * np.exp(np.cumsum(crash_shock * 0.7 + crash_rng.normal(0, 0.025, len(sessions)))),
            20000.0 * np.exp(np.cumsum(crash_shock * 0.8 + crash_rng.normal(0, 0.022, len(sessions)))),
        ]
    )
    crash_prices = pd.DataFrame(
        crash_matrix,
        index=sessions,
        columns=["DEMO1", "DEMO2", "NIFTY"],
    )

    # OHLCV bars for ORACLE technical analysis (253 complete bars)
    t_rng = np.random.default_rng(seed + 7)
    close = 125.0 * np.exp(np.cumsum(t_rng.normal(0.0008, 0.015, len(sessions))))
    opening = np.r_[125.0, close[:-1]] * t_rng.uniform(0.994, 1.006, len(sessions))
    bars = pd.DataFrame(
        dict(
            open=opening,
            close=close,
            high=np.maximum(opening, close) * t_rng.uniform(1.001, 1.012, len(sessions)),
            low=np.minimum(opening, close) * t_rng.uniform(0.988, 0.999, len(sessions)),
            volume=t_rng.integers(100_000, 1_500_000, len(sessions)),
        ),
        index=sessions,
    )
    short_bars = bars.iloc[-15:].copy()

    # Portfolio book & quotes
    book = holdings(
        [
            dict(symbol="DEMO1", quantity=40, average=90, sector="IT"),
            dict(symbol="DEMO2", quantity=20, average=140, sector="Bank"),
        ]
    )
    quotes = {"DEMO1": 105.0, "DEMO2": 155.0, "DEMO3": 85.0}
    sectors = {"DEMO1": "IT", "DEMO2": "Bank", "DEMO3": "Pharma"}

    # Peer comparison universe
    def peer_row(sym, issuer, sector, pe, roe, debt, growth, as_of="2025-06-30"):
        return dict(
            symbol=sym,
            issuer=issuer,
            sector=sector,
            industry="Software",
            model="company",
            basis="consolidated",
            period="FY2025",
            as_of=as_of,
            published="2025-05-15",
            source="https://example.invalid/filing",
            metrics=dict(
                pe=pe,
                pb=pe / 4.0,
                roe=roe,
                debt_equity=debt,
                eps_growth=growth,
                dividend_yield=0.015,
                roce=roe * 0.9,
                margin=0.21,
                ev_ebitda=pe * 0.72,
            ),
        )

    peer_target = peer_row("NSE:DEMOT", "Target Soft Ltd", "IT", 18.0, 0.24, 0.10, 0.14)
    peer_universe = [
        peer_row("NSE:DEMOP1", "Peer One Ltd", "IT", 22.0, 0.20, 0.20, 0.11),
        peer_row("NSE:DEMOP2", "Peer Two Ltd", "IT", 24.0, 0.22, 0.15, 0.13),
        peer_row("NSE:DEMOP3", "Peer Three Ltd", "IT", 26.0, 0.19, 0.30, 0.09),
        peer_row("NSE:DEMOBANK", "Other Sector Ltd", "Bank", 12.0, 0.15, 2.0, 0.10),
        peer_row("BSE:DEMOP1", "Peer One Ltd", "IT", 22.0, 0.20, 0.20, 0.11),  # duplicate
    ]

    # Fundamentals input (company & lender)
    company_records = {
        2023: dict(revenue=900, ebit=180, profit=130, equity=650, capital_employed=800, eps=13, bvps=65, dps=2, shares=10, debt=150, interest=12, ev=2200, ebitda=220, ocf=160, capex=40, promoter=0.62, pledge=0.01),
        2024: dict(revenue=1000, ebit=210, profit=155, equity=720, capital_employed=860, eps=15.5, bvps=72, dps=2.5, shares=10, debt=140, interest=11, ev=2400, ebitda=250, ocf=185, capex=45, promoter=0.62, pledge=0.0),
        2025: dict(revenue=1150, ebit=253, profit=190, equity=820, capital_employed=950, eps=19, bvps=82, dps=3.0, shares=10, debt=120, interest=10, ev=2700, ebitda=300, ocf=220, capex=50, promoter=0.63, pledge=0.0),
    }

    # Screener candidate universe
    fresh_quote = dict(timestamp=at.isoformat(), source="synthetic", verified=True, price=100.0)
    stale_quote = dict(
        timestamp=(at - timedelta(hours=2)).isoformat(),
        source="synthetic",
        verified=True,
        price=100.0,
    )
    opp_keys = list(settings["opportunity"])
    candidates = []
    for i in range(40):
        comps = {k: 45.0 + ((i * 7 + j * 3) % 50) for j, k in enumerate(opp_keys)}
        candidates.append(
            dict(
                symbol=f"NSE:SCR{i:02d}",
                components=comps,
                quote=dict(fresh_quote, price=100.0 + i) if i % 10 != 0 else stale_quote,
                complete=i % 13 != 0,
                critical=i % 17 == 0,
            )
        )

    # Intelligence snapshot (smaller 65-session window for fast 100x iteration)
    intel_days = [(at.date() - timedelta(days=i)).isoformat() for i in range(65, 0, -1)]
    intel_stocks = []
    for i in range(6):
        intel_stocks.append(
            dict(
                symbol=f"NSE:INTEL{i}",
                sector="IT",
                industry="Software",
                quote=dict(timestamp=at.isoformat(), source="synthetic", verified=True, price=200.0 + i),
                critical=False,
                complete=True,
                components={k: 60.0 + i * 3 for k in opp_keys},
                closes=[100.0 + j * (0.5 + 0.1 * i) + (j % 3) for j in range(65)],
                sector_closes=[100.0 + j * 0.4 + (j % 2) * 1.5 for j in range(65)],
                sector_weights={intel_days[0]: 0.08},
            )
        )
    intel_event_ts = intel_days[-2] + "T16:00:00+05:30"
    intel_snapshot = dict(
        as_of=at.isoformat(),
        sessions=intel_days,
        stocks=intel_stocks,
        nifty50=[100.0 + j * 0.35 + (j % 2) for j in range(65)],
        sources=["synthetic"],
        events=[
            dict(
                event="Synthetic quarterly results beat",
                date=intel_event_ts,
                disclosed=intel_event_ts,
                source="https://example.invalid/results",
                stocks=["NSE:INTEL5"],
                scope="company",
                sector="IT",
                impact="positive",
                short="margin expansion",
                long="order book growth",
                severity="medium",
                confidence="high",
                mechanism="utilization",
            )
        ],
        filings=[
            dict(
                symbol="NSE:INTEL5",
                period="2024-12-31",
                group="FII/FPI",
                pct=18.0,
                disclosed="2025-01-15T18:00:00+05:30",
                source="https://example.invalid/shp1",
                names=["Synthetic Fund A"],
            ),
            dict(
                symbol="NSE:INTEL5",
                period="2025-03-31",
                group="FII/FPI",
                pct=19.5,
                disclosed="2025-04-15T18:00:00+05:30",
                source="https://example.invalid/shp2",
                names=["Synthetic Fund A"],
            ),
        ],
    )

    return dict(
        at=at,
        prices=prices,
        crash_prices=crash_prices,
        bars=bars,
        short_bars=short_bars,
        book=book,
        quotes=quotes,
        sectors=sectors,
        peer_target=peer_target,
        peer_universe=peer_universe,
        company_records=company_records,
        fresh_quote=fresh_quote,
        stale_quote=stale_quote,
        candidates=candidates,
        intel_snapshot=intel_snapshot,
    )


def _percentiles(samples_ms: list[float]) -> dict[str, float]:
    arr = np.asarray(samples_ms, dtype=np.float64)
    return dict(
        mean=float(arr.mean()),
        p50=float(np.percentile(arr, 50)),
        p95=float(np.percentile(arr, 95)),
        p99=float(np.percentile(arr, 99)),
        total_ms=float(arr.sum()),
    )


def _scenario_normal_portfolio(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    cases = compare(
        fx["book"],
        fx["quotes"],
        cash=5000.0,
        target="DEMO2",
        alternative="DEMO3",
        budget=2500.0,
        contribution=1000.0,
        prices=fx["prices"],
        sectors=fx["sectors"],
        protected=[],
        n=paths,
        seed=seed,
        backend=backend,
    )
    a = cases["A"]
    assert set(cases) >= {"current", "A", "B", "C"}
    assert a["total"] > 0 and a["cash"] >= 0
    assert a["risk"] is not None and a["simulation"] is not None
    sim = a["simulation"]
    assert sim["p5"] <= sim["median"] <= sim["p95"]
    return dict(
        hhi=round(a["hhi"], 6),
        volatility=round(a["risk"]["volatility"], 6),
        max_drawdown=round(a["risk"]["max_drawdown"], 6),
        es95_risk=round(a["risk"]["es95"], 4),
        mc_p5=round(sim["p5"], 4),
        mc_median=round(sim["median"], 4),
        mc_p95=round(sim["p95"], 4),
        mc_mean=round(sim["mean"], 4),
        mc_es95=round(sim["es95"], 4),
        mc_loss_prob=round(sim["probability_loss"], 6),
        backend=sim["backend"],
    )


def _scenario_crash_stress(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    values = {"DEMO1": 6000.0, "DEMO2": 4000.0}
    sectors = {"DEMO1": "IT", "DEMO2": "Bank"}
    s = stress(values, sectors, cash=1000.0)
    assert s["market_30"]["loss"] == 3000.0
    assert s["market_20"]["loss"] == 2000.0
    assert s["market_10"]["loss"] == 1000.0
    r = risk(values, fx["crash_prices"], cash=1000.0)
    mc = simulate(values, fx["crash_prices"], cash=1000.0, months=12, n=paths, seed=seed, backend=backend)
    assert r["max_drawdown"] < 0
    assert r["es99"] >= r["es95"] >= 0
    assert mc["p5"] <= mc["median"] <= mc["p95"]
    return dict(
        market_30_loss=s["market_30"]["loss"],
        sector_loss=s["sector"]["loss"],
        volatility=round(r["volatility"], 6),
        var95=round(r["var95"], 4),
        es95=round(r["es95"], 4),
        var99=round(r["var99"], 4),
        es99=round(r["es99"], 4),
        max_drawdown=round(r["max_drawdown"], 6),
        mc_median=round(mc["median"], 4),
        mc_es95=round(mc["es95"], 4),
        backend=mc["backend"],
    )


def _scenario_critical_veto(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    opp_keys = list(settings["opportunity"])
    comps = dict.fromkeys(opp_keys, 92.0)
    res = opportunity(comps, fx["fresh_quote"], complete=True, critical=True)
    assert "Critical risk" in res["interpretation"], f"Veto failed: {res}"
    # Also verify concentrated portfolio risk score + liquidity check
    conc = scenario(
        holdings([dict(symbol="DEMO1", quantity=90, average=90, sector="IT"), dict(symbol="DEMO2", quantity=5, average=140, sector="Bank")]),
        fx["quotes"],
        cash=100.0,
        protected=[],
    )
    assert conc["hhi"] > 0.5
    liq = liquidity({"DEMO1": 9450.0, "DEMO2": 775.0}, {"DEMO1": 5000.0, "DEMO2": 20000.0})
    assert liq["DEMO1"] > liq["DEMO2"]
    return dict(
        veto_label=res["interpretation"],
        score=res["score"],
        hhi=round(conc["hhi"], 6),
        exit_days_demo1=round(liq["DEMO1"], 4),
    )


def _scenario_protected_block(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    blocked = False
    try:
        scenario(
            fx["book"],
            fx["quotes"],
            cash=1000.0,
            orders={"DEMO1": -5},
            protected=["DEMO1"],
        )
    except ValueError as exc:
        blocked = "Protected holding" in str(exc)
    assert blocked, "Protected holding sale was NOT blocked!"
    # Selling non-protected holding must succeed
    ok = scenario(
        fx["book"],
        fx["quotes"],
        cash=1000.0,
        orders={"DEMO2": -2},
        protected=["DEMO1"],
    )
    assert ok["total"] > 0
    return dict(protected_sale_blocked=blocked, non_protected_cash=round(ok["cash"], 2))


def _scenario_stale_data_wait(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    opp_keys = list(settings["opportunity"])
    comps = dict.fromkeys(opp_keys, 90.0)
    res = opportunity(comps, fx["stale_quote"], complete=True, critical=False)
    assert res["interpretation"] == "WAIT FOR DATA", f"Stale quote allowed: {res}"
    scr = screen(
        [dict(symbol="NSE:STALE1", components=comps, quote=fx["stale_quote"], complete=True, critical=False)],
        backend=backend,
    )
    assert scr["eligible"] == 0 and len(scr["excluded"]) == 1
    return dict(label=res["interpretation"], excluded_count=len(scr["excluded"]))


def _scenario_peer_valuation(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    f = fundamentals(fx["company_records"], price=342.0, financial=False)
    assert f["pe"] is not None and f["roe"] is not None
    report = compare_sector(fx["peer_target"], fx["peer_universe"], synthetic=True)
    assert report["stats"]["pe"]["count"] == 3
    assert len(report["excluded"]) == 2
    assert math.isclose(report["stats"]["pe"]["median"], 24.0, rel_tol=1e-9)
    return dict(
        pe_median=round(report["stats"]["pe"]["median"], 6),
        pe_gap=round(report["stats"]["pe"]["gap"], 6),
        pe_premium=round(report["premium"], 6),
        excluded=len(report["excluded"]),
        fund_pe=round(f["pe"], 4),
    )


def _scenario_technical_range(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    bars = fx["bars"]
    t = technical(bars, nifty=fx["prices"]["NIFTY"])
    brief = level_brief(bars["close"].iloc[-1], t["support"], t["resistance"])
    assert "Prior 20 bars" in brief
    # Prior 20 bars strictly exclude the latest bar
    expected_sup = float(bars["low"].iloc[-21:-1].min())
    expected_res = float(bars["high"].iloc[-21:-1].max())
    assert math.isclose(t["support"], expected_sup, rel_tol=1e-12)
    assert math.isclose(t["resistance"], expected_res, rel_tol=1e-12)
    # Insufficient history (<21 bars) must degrade gracefully
    short_t = technical(fx["short_bars"])
    short_brief = level_brief(fx["short_bars"]["close"].iloc[-1], short_t["support"], short_t["resistance"])
    assert "unavailable" in short_brief.lower()
    return dict(
        sma20=round(t["sma20"], 6),
        rsi14=round(t["rsi14"], 6),
        macd=round(t["macd"], 6),
        atr14=round(t["atr14"], 6),
        support=round(t["support"], 6),
        resistance=round(t["resistance"], 6),
        relative20=round(t["relative20"], 6) if t["relative20"] is not None else None,
        short_unavailable=short_t["support"] is None,
    )


def _scenario_screener_ranking(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    res = screen(fx["candidates"], limit=5, backend=backend)
    assert res["eligible"] > 0 and len(res["shortlist"]) == 5
    scores = [r["score"] for r in res["shortlist"]]
    assert scores == sorted(scores, reverse=True)
    return dict(
        eligible=res["eligible"],
        excluded=len(res["excluded"]),
        top_symbols=[r["symbol"] for r in res["shortlist"]],
        top_scores=scores,
        backend=res["backend"],
    )


def _scenario_intelligence_snapshot(fx: dict[str, Any], backend: str, paths: int, seed: int) -> dict[str, Any]:
    # intelligence.analyze relies on libatlas_stats.so (atlas_history_v1/atlas_ownership_v1)
    if backend == "python":
        return dict(skipped=True, reason="intelligence.analyze requires native atlas_history_v1")
    from .intelligence import analyze

    report = analyze(fx["intel_snapshot"])
    assert len(report["stocks"]) == 5
    top = report["stocks"]["NSE:INTEL5"]
    assert 21 in top["periods"]
    assert report["ownership"]["FII/FPI"]["increases"] == ["NSE:INTEL5"]
    return dict(
        selected=list(report["stocks"]),
        ret_21=round(top["periods"][21]["stock"], 6),
        news_count=len(top["news"]),
    )


SCENARIOS: dict[str, Callable[[dict[str, Any], str, int, int], dict[str, Any]]] = {
    "normal_portfolio": _scenario_normal_portfolio,
    "crash_stress": _scenario_crash_stress,
    "critical_veto": _scenario_critical_veto,
    "protected_sale_block": _scenario_protected_block,
    "stale_data_wait": _scenario_stale_data_wait,
    "peer_valuation_check": _scenario_peer_valuation,
    "technical_20bar_range": _scenario_technical_range,
    "screener_ranking": _scenario_screener_ranking,
    "intelligence_snapshot": _scenario_intelligence_snapshot,
}


def run_suite(
    runs: int = DEFAULT_RUNS,
    paths: int = DEFAULT_PATHS,
    backend: str = "python",
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Run all scenarios `runs` times under the requested backend."""
    if backend not in ("python", "rust"):
        raise ValueError("backend must be 'python' or 'rust'")
    if runs < 1 or paths < 1:
        raise ValueError("runs and paths must be positive")
    fx = _make_fixtures(seed)
    timings: dict[str, list[float]] = {name: [] for name in SCENARIOS}
    passed = 0
    failed = 0
    failures: list[dict[str, str]] = []
    last_outputs: dict[str, dict[str, Any]] = {}

    prev_env = os.environ.get("ATLAS_RUST")
    os.environ["ATLAS_RUST"] = "1" if backend == "rust" else "0"
    try:
        # Single warmup round (untimed) so library loading does not skew p95/p99
        for name, fn in SCENARIOS.items():
            fn(fx, backend, paths, seed)

        suite_start = perf_counter()
        for i in range(runs):
            round_seed = seed + i
            for name, fn in SCENARIOS.items():
                t0 = perf_counter()
                try:
                    out = fn(fx, backend, paths, round_seed)
                    passed += 1
                    if i == 0:
                        last_outputs[name] = out
                except Exception as exc:  # pragma: no cover - surfaced in report
                    failed += 1
                    failures.append(dict(round=str(i), scenario=name, error=str(exc)))
                timings[name].append((perf_counter() - t0) * 1000.0)
        suite_ms = (perf_counter() - suite_start) * 1000.0
    finally:
        if prev_env is None:
            os.environ.pop("ATLAS_RUST", None)
        else:
            os.environ["ATLAS_RUST"] = prev_env

    metrics = {name: _percentiles(vals) for name, vals in timings.items()}
    shared_total_ms = sum(
        metrics[name]["total_ms"] for name in SCENARIOS if name != "intelligence_snapshot"
    )
    return dict(
        backend=backend,
        runs=runs,
        paths=paths,
        seed=seed,
        total_cases=runs * len(SCENARIOS),
        passed=passed,
        failed=failed,
        failures=failures,
        suite_total_ms=suite_ms,
        shared_total_ms=shared_total_ms,
        metrics=metrics,
        sample_outputs=last_outputs,
    )


def compare_outputs(
    py_out: dict[str, dict[str, Any]],
    rs_out: dict[str, dict[str, Any]],
    tol: float = 1e-4,
) -> dict[str, Any]:
    """Compare numeric fields between Python and Rust outputs for parity."""
    checks: dict[str, dict[str, Any]] = {}
    all_ok = True
    for name, pv in py_out.items():
        rv = rs_out.get(name, {})
        if pv.get("skipped") or rv.get("skipped"):
            checks[name] = dict(status="skipped", max_abs_diff=0.0)
            continue
        max_diff = 0.0
        mismatches = []
        for k, a in pv.items():
            if k == "backend":
                continue
            b = rv.get(k)
            if isinstance(a, (int, float)) and not isinstance(a, bool):
                if not isinstance(b, (int, float)):
                    mismatches.append(f"{k}: type mismatch {a!r} vs {b!r}")
                    continue
                diff = abs(float(a) - float(b))
                max_diff = max(max_diff, diff)
                scale = max(1.0, abs(float(a)))
                if diff > tol * scale:
                    mismatches.append(f"{k}: {a} vs {b} (diff={diff:.3e})")
            elif a != b:
                mismatches.append(f"{k}: {a!r} vs {b!r}")
        ok = len(mismatches) == 0
        all_ok = all_ok and ok
        checks[name] = dict(
            status="pass" if ok else "fail",
            max_abs_diff=max_diff,
            mismatches=mismatches,
        )
    return dict(all_ok=all_ok, tol=tol, scenarios=checks)


def compare_backends(
    runs: int = DEFAULT_RUNS,
    paths: int = DEFAULT_PATHS,
    seed: int = DEFAULT_SEED,
    tol: float = 1e-4,
) -> dict[str, Any]:
    """Run full benchmark under Python and Rust (when available) and compute speedup."""
    py = run_suite(runs=runs, paths=paths, backend="python", seed=seed)
    rust_available = native_functions("rust") if os.getenv("ATLAS_RUST") == "1" else None
    if os.getenv("ATLAS_RUST") != "1":
        try:
            import ctypes
            from .native_stats import library_path

            ctypes.CDLL(str(library_path()))
            rust_available = True
        except Exception:
            rust_available = False
    if not rust_available:
        return dict(python=py, rust=None, parity=None, speedup=None)

    rs = run_suite(runs=runs, paths=paths, backend="rust", seed=seed)
    parity = compare_outputs(py["sample_outputs"], rs["sample_outputs"], tol=tol)
    speedup = {
        name: round(py["metrics"][name]["mean"] / max(rs["metrics"][name]["mean"], 1e-9), 3)
        for name in SCENARIOS
        if name != "intelligence_snapshot"
    }
    speedup["shared_total"] = round(py["shared_total_ms"] / max(rs["shared_total_ms"], 1e-9), 3)
    speedup["suite_total"] = round(py["suite_total_ms"] / max(rs["suite_total_ms"], 1e-9), 3)
    return dict(python=py, rust=rs, parity=parity, speedup=speedup)


def _format_table(report: dict[str, Any]) -> str:
    py = report["python"]
    rs = report["rust"]
    lines = [
        f"ATLAS-AI Multi-Agent Simulation Benchmark ({py['runs']} runs x {len(SCENARIOS)} scenarios, {py['paths']} MC paths, synthetic only)",
        f"Python: {py['passed']}/{py['total_cases']} passed, {py['failed']} failed, shared {py['shared_total_ms']:.2f} ms, total {py['suite_total_ms']:.2f} ms",
    ]
    if rs is None:
        lines.append("Rust: native library not built — run `python3 -m engine.build_native`")
        return "\n".join(lines)
    lines.append(
        f"Rust:   {rs['passed']}/{rs['total_cases']} passed, {rs['failed']} failed, shared {rs['shared_total_ms']:.2f} ms, total {rs['suite_total_ms']:.2f} ms "
        f"(shared speedup {report['speedup']['shared_total']:.2f}x | suite {report['speedup']['suite_total']:.2f}x)"
    )
    lines.append(f"Parity: {'PASS' if report['parity']['all_ok'] else 'FAIL'} (tol={report['parity']['tol']})")
    lines.append("")
    lines.append(
        f"{'Scenario':<24} {'Py p50':>9} {'Py p95':>9} {'Py p99':>9} {'Rs p50':>9} {'Rs p95':>9} {'Rs p99':>9} {'Speedup':>8} {'Parity':>7}"
    )
    lines.append("-" * 102)
    for name in SCENARIOS:
        pm = py["metrics"][name]
        rm = rs["metrics"][name]
        sp = f"{report['speedup'][name]:.2f}x" if name in report["speedup"] else "n/a"
        pa = report["parity"]["scenarios"][name]["status"].upper()
        lines.append(
            f"{name:<24} {pm['p50']:>8.3f}m {pm['p95']:>8.3f}m {pm['p99']:>8.3f}m "
            f"{rm['p50']:>8.3f}m {rm['p95']:>8.3f}m {rm['p99']:>8.3f}m {sp:>8} {pa:>7}"
        )
    return "\n".join(lines)


def export_3d_html(report: dict[str, Any], path: str) -> str:
    """Write live interactive 3D comparison HTML via engine.visuals.agents_compare."""
    from pathlib import Path
    from .visuals import agents_compare

    target = Path(path)
    if target.suffix.lower() not in (".html", ".htm"):
        raise ValueError("Only .html/.htm output is permitted; PNG/PDF/SVG/JPG exports are disabled.")
    payload = agents_compare(report, fmt="html", synthetic=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload["html"], encoding="utf-8")
    return str(target)


def main() -> None:
    parser = argparse.ArgumentParser(description="ATLAS-AI 100x multi-agent benchmark harness")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    parser.add_argument("--paths", type=int, default=DEFAULT_PATHS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--export-3d-html", dest="export_3d_html", default=None)
    args = parser.parse_args()
    report = compare_backends(runs=args.runs, paths=args.paths, seed=args.seed)
    if args.export_3d_html:
        written = export_3d_html(report, args.export_3d_html)
        if not args.json:
            print(f"Live 3D HTML exported to {written}")
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print(_format_table(report))


if __name__ == "__main__":
    main()
