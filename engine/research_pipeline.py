"""Unified Stock Research Dossier pipeline for ATLAS-AI.

Combines:
- `engine.fast_pipeline.analyze_fast` (concurrent, cached, Rust-accelerated quant)
- `engine.research_brief` (plain-language memo, 5-factor scorecard, Markdown)
- `engine.beginner_guide` (5-step walkthrough & metric explainers)
- `engine.equity_stress` (regime replay, SIP vs Lump-Sum, horizon risk cone, recovery math)

Research only — never places orders, requests secrets, fabricates missing quotes
or volatility, or exports static images/PDFs.
"""

from __future__ import annotations

import argparse
from decimal import Decimal
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np

from .beginner_guide import explain_metric, walkthrough_steps
from .equity_stress import (
    horizon_risk_cone,
    recovery_table,
    replay_regime_shocks,
    sip_vs_lumpsum_sim,
)
from .fast_pipeline import FORBIDDEN_EXPORT_EXTS, VALID_MODES, analyze_fast
from .research_brief import build_research_brief, render_research_markdown

__all__ = ["run_stock_research", "main"]


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _sanitize_json(obj: Any) -> Any:
    """Recursively convert numpy/non-finite/special values into strict RFC 8259 JSON types."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (float, np.floating, Decimal)):
        try:
            num = float(obj)
        except (TypeError, ValueError, ArithmeticError):
            return None
        return num if math.isfinite(num) else None
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_sanitize_json(v) for v in obj]
    return str(obj)


def _extract_explained_metrics(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Return beginner-friendly metric explanations for available report metrics."""
    levels = report.get("levels") if isinstance(report.get("levels"), dict) else {}
    judge = report.get("judge") if isinstance(report.get("judge"), dict) else {}
    stress = report.get("stress") if isinstance(report.get("stress"), dict) else {}

    px = _finite(report.get("completed_close"))
    s1 = _finite(levels.get("s1"))
    r1 = _finite(levels.get("r1"))

    reward_risk = _finite(judge.get("reward_risk"))
    if reward_risk is None and px is not None and s1 is not None and r1 is not None and px > s1 and r1 > px:
        reward_risk = round((r1 - px) / (px - s1), 2)

    channel_pct = _finite(judge.get("channel_pct"))
    if channel_pct is None and px is not None and s1 is not None and r1 is not None and r1 > s1:
        channel_pct = round(((px - s1) / (r1 - s1)) * 100.0, 1)

    metric_values: list[tuple[str, float | None]] = [
        ("rsi14", _finite(levels.get("rsi14"))),
        ("ann_vol_pct", _finite(levels.get("ann_vol_pct"))),
        ("reward_risk", reward_risk),
        ("channel_pct", channel_pct),
        ("exit_days", _finite(stress.get("exit_days_median"))),
        ("max_drawdown_pct", _finite(levels.get("max_drawdown_pct"))),
    ]

    out: list[dict[str, Any]] = []
    for key, val in metric_values:
        if val is None:
            continue
        explained = explain_metric(key, val)
        out.append({"key": key, **explained})
    return out


def _validate_out_path(out_path: str | Path, *, allowed_exts: frozenset[str], label: str) -> Path:
    path = Path(out_path)
    ext = path.suffix.lower()
    if ext in FORBIDDEN_EXPORT_EXTS:
        raise ValueError(
            f"Static export format {ext!r} is disallowed by ATLAS policy; "
            f"use a live interactive .html or .md output instead."
        )
    if ext not in allowed_exts:
        allowed = "/".join(sorted(allowed_exts))
        raise ValueError(f"Expected {allowed} output path for {label}, got {str(path)!r}")
    return path


def run_stock_research(
    symbol: str,
    *,
    mode: str = "standard",
    position_value: float = 100_000.0,
    cash: float = 100_000.0,
    protected_symbols: set[str] | frozenset[str] = frozenset(),
    fundamentals: dict[str, Any] | None = None,
    corporate_actions: list[dict[str, Any]] | None = None,
    filing_signals: dict[str, Any] | None = None,
    use_cache: bool = True,
    fetcher_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the unified ATLAS-AI Stock Research Dossier pipeline.

    Returns a strictly JSON-serializable dict (`allow_nan=False`) containing the
    fast pipeline report, plain-language research brief & Markdown memo,
    5-step beginner walkthrough, explained metrics, and (for `standard`/`deep`
    modes when price and volatility are finite & positive) stress/simulation outputs.
    """
    mode_norm = str(mode).strip().lower()
    if mode_norm not in VALID_MODES:
        raise ValueError(f"Invalid mode {mode!r}; expected one of {sorted(VALID_MODES)}")

    t_total = time.perf_counter()

    t_pipe = time.perf_counter()
    report = analyze_fast(
        symbol,
        mode=mode_norm,
        position_value=position_value,
        cash=cash,
        protected_symbols=protected_symbols,
        use_cache=use_cache,
        fetcher_overrides=fetcher_overrides,
    )
    pipeline_ms = round((time.perf_counter() - t_pipe) * 1000.0, 2)

    t_research = time.perf_counter()
    brief = build_research_brief(
        report,
        fundamentals=fundamentals,
        corporate_actions=corporate_actions,
        filing_signals=filing_signals,
    )
    brief_markdown = render_research_markdown(brief)
    walkthrough = walkthrough_steps(report)
    explained_metrics = _extract_explained_metrics(report)

    levels = report.get("levels") if isinstance(report.get("levels"), dict) else {}
    px = _finite(report.get("completed_close"))
    ann_vol_pct = _finite(levels.get("ann_vol_pct"))

    regime_replay: dict[str, Any] | None = None
    sip_vs_lumpsum: dict[str, Any] | None = None
    risk_cone: dict[str, Any] | None = None
    recovery: dict[str, Any] | None = None

    if (
        mode_norm in ("standard", "deep")
        and px is not None
        and px > 0.0
        and ann_vol_pct is not None
        and ann_vol_pct > 0.0
        and position_value > 0.0
    ):
        ann_vol = ann_vol_pct / 100.0
        sim_paths = 10_000 if mode_norm == "standard" else 25_000
        regime_replay = replay_regime_shocks(
            report["symbol"],
            position_value,
            beta=1.0,
            ann_vol=ann_vol,
            cash=cash,
        )
        sip_vs_lumpsum = sip_vs_lumpsum_sim(
            px,
            ann_vol,
            position_value,
            drift_ann=0.0,
            months=12,
            sip_installments=6,
            paths=sim_paths,
            seed=42,
        )
        risk_cone = horizon_risk_cone(
            px,
            ann_vol,
            position_value=position_value,
            drift_ann=0.0,
            paths=sim_paths,
            seed=42,
        )
        recovery = recovery_table(position_value=position_value)

    research_ms = round((time.perf_counter() - t_research) * 1000.0, 2)
    total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)

    dossier: dict[str, Any] = {
        "symbol": report["symbol"],
        "mode": mode_norm,
        "report": report,
        "brief": brief,
        "brief_markdown": brief_markdown,
        "walkthrough": walkthrough,
        "explained_metrics": explained_metrics,
        "simulations": {
            "regime_replay": regime_replay,
            "sip_vs_lumpsum": sip_vs_lumpsum,
            "risk_cone": risk_cone,
            "recovery": recovery,
        },
        "provenance": brief["provenance"],
        "timings_ms": {
            "pipeline_ms": pipeline_ms,
            "research_ms": research_ms,
            "total_ms": total_ms,
        },
        "errors": list(report.get("errors", [])),
    }

    clean = _sanitize_json(dossier)
    json.dumps(clean, allow_nan=False)
    return clean


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m engine.research_pipeline",
        description="ATLAS-AI unified Stock Research Dossier builder (research only).",
    )
    parser.add_argument("symbol", help="Exchange-qualified symbol, e.g. NSE:AHCL")
    parser.add_argument(
        "--mode",
        choices=sorted(VALID_MODES),
        default="standard",
        help="Research depth (default: standard)",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print strict JSON dossier to stdout")
    parser.add_argument("--md", dest="md_out", default=None, help="Write Markdown research memo to OUT.md")
    parser.add_argument(
        "--html",
        dest="html_out",
        default=None,
        help="Write live interactive 2D HTML dashboard to OUT.html",
    )
    parser.add_argument("--no-cache", action="store_true", help="Bypass TTL caches for fresh fetches")
    parser.add_argument("--position", type=float, default=100_000.0, help="Position size INR (default: 100000)")
    parser.add_argument("--cash", type=float, default=100_000.0, help="Cash buffer INR (default: 100000)")
    args = parser.parse_args(argv)

    md_path: Path | None = None
    html_path: Path | None = None
    if args.md_out is not None:
        md_path = _validate_out_path(args.md_out, allowed_exts=frozenset({".md", ".markdown", ".txt"}), label="--md")
    if args.html_out is not None:
        html_path = _validate_out_path(args.html_out, allowed_exts=frozenset({".html", ".htm"}), label="--html")

    dossier = run_stock_research(
        args.symbol,
        mode=args.mode,
        position_value=args.position,
        cash=args.cash,
        use_cache=not args.no_cache,
    )

    if md_path is not None:
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(dossier["brief_markdown"], encoding="utf-8")

    if html_path is not None:
        from .dashboard_renderer import write_research_dashboard

        write_research_dashboard(dossier, html_path)

    if args.as_json:
        print(json.dumps(dossier, indent=2, allow_nan=False))
    else:
        print(dossier["brief_markdown"])
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
