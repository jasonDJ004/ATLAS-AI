"""India macro regime classifier & delayed public snapshot fetcher (research-only).

Pure standard library (zero external dependencies, no secrets, never sends private
portfolio data externally). Follows ATLAS plain-language UI rules: every technical
macro indicator carries a plain-English primary label and short tooltip explanation.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from typing import Any, Callable
import urllib.parse
import urllib.request

from .data_provider import IST

REGIME_META: dict[str, dict[str, str]] = {
    "risk_on": {
        "plain_label": "Calm & Rising",
        "tooltip": "Low market fear and supportive flows/macro trends; broad pullbacks tend to find buyers.",
    },
    "range_bound": {
        "plain_label": "Sideways / Mixed",
        "tooltip": "Conflicting macro signals; stock-picking and valuation discipline matter more than market direction.",
    },
    "risk_off": {
        "plain_label": "Cautious Selling",
        "tooltip": "Rising fear, weaker rupee, higher oil/yields, or foreign selling; favor strong balance sheets and cash flow.",
    },
    "stress": {
        "plain_label": "Panic / High Stress",
        "tooltip": "Acute volatility or broad macro shock; expect sharp price gaps, wider spreads, and forced selling.",
    },
}

# Weights sum to 100.0 so a complete snapshot produces a direct -100..+100 score.
INPUT_SPECS: dict[str, dict[str, Any]] = {
    "india_vix": {
        "weight": 25.0,
        "plain_label": "Market Fear Gauge",
        "technical_label": "India VIX",
        "unit": "index",
        "tooltip": "Expected 30-day swing in Nifty 50; under 14 is calm, above 20 is nervous, above 30 signals panic.",
    },
    "nifty_chg_20d_pct": {
        "weight": 18.0,
        "plain_label": "20-Day Market Trend",
        "technical_label": "Nifty 50 20d %",
        "unit": "%",
        "tooltip": "How much India's main 50-stock index moved over the last ~20 trading days.",
    },
    "fii_net_20d_cr": {
        "weight": 15.0,
        "plain_label": "Foreign Investor Flows",
        "technical_label": "FII/FPI 20d Net (₹ Cr)",
        "unit": "₹ Cr",
        "tooltip": "Net shares bought (+) or sold (-) by overseas institutional investors over ~20 sessions.",
    },
    "usd_inr_chg_20d_pct": {
        "weight": 12.0,
        "plain_label": "Rupee Move vs Dollar",
        "technical_label": "USD/INR 20d %",
        "unit": "%",
        "tooltip": "Positive % means the rupee weakened vs USD (helps exporters, raises import costs and foreign-investor FX drag).",
    },
    "brent_chg_20d_pct": {
        "weight": 12.0,
        "plain_label": "Oil Price Swing",
        "technical_label": "Brent Crude 20d %",
        "unit": "%",
        "tooltip": "India imports most crude oil; sharp spikes raise inflation and squeeze fuel/paint/aviation margins.",
    },
    "gsec_10y_bp_chg_20d": {
        "weight": 10.0,
        "plain_label": "Govt Borrowing Yield Move",
        "technical_label": "10Y G-Sec 20d bps",
        "unit": "bps",
        "tooltip": "Change in India's 10-year government bond yield (100 bps = 1%); rising yields pressure stock valuations and bond books.",
    },
    "dii_net_20d_cr": {
        "weight": 8.0,
        "plain_label": "Domestic Fund Flows",
        "technical_label": "DII 20d Net (₹ Cr)",
        "unit": "₹ Cr",
        "tooltip": "Net shares bought (+) or sold (-) by Indian mutual funds, insurers, and pensions; cushions foreign selling.",
    },
}

_YAHOO_MACRO_TICKERS: dict[str, dict[str, str]] = {
    "india_vix": {"ticker": "^INDIAVIX", "mode": "level"},
    "usd_inr_chg_20d_pct": {"ticker": "INR=X", "mode": "chg_20d_pct"},
    "brent_chg_20d_pct": {"ticker": "BZ=F", "mode": "chg_20d_pct"},
    "nifty_chg_20d_pct": {"ticker": "^NSEI", "mode": "chg_20d_pct"},
}

_NON_YAHOO_GAPS: dict[str, str] = {
    "gsec_10y_bp_chg_20d": "gsec_10y_bp_chg_20d: not on Yahoo chart feed; supply RBI/CCIL 10Y G-Sec 20d bps change",
    "fii_net_20d_cr": "fii_net_20d_cr: not on Yahoo chart feed; supply NSE/NSDL FII/FPI 20d net ₹ Cr flow",
    "dii_net_20d_cr": "dii_net_20d_cr: not on Yahoo chart feed; supply NSE/AMFI DII 20d net ₹ Cr flow",
}


def _finite_number(val: Any, *, positive_only: bool = False) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    if positive_only and num <= 0.0:
        return None
    return num


def _lerp(x: float, x0: float, y0: float, x1: float, y1: float) -> float:
    if x1 == x0:
        return y0
    t = (x - x0) / (x1 - x0)
    return y0 + t * (y1 - y0)


def _clamp(val: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, val))


def _score_metric(metric: str, val: float) -> tuple[float, str]:
    """Return normalized impact in [-1, +1] and a plain-English reason."""
    if metric == "india_vix":
        if val <= 12.0:
            s, note = 1.0, f"Very calm volatility (VIX {val:.2f} ≤ 12) supports risk appetite."
        elif val <= 16.0:
            s = _lerp(val, 12.0, 1.0, 16.0, 0.0)
            note = f"Calm-to-normal volatility (VIX {val:.2f}) leaves room for steady trends."
        elif val <= 20.0:
            s = _lerp(val, 16.0, 0.0, 20.0, -0.35)
            note = f"Elevated caution (VIX {val:.2f}) signals wider daily price swings."
        elif val <= 25.0:
            s = _lerp(val, 20.0, -0.35, 25.0, -0.75)
            note = f"High market fear (VIX {val:.2f}) weighs on valuations and leveraged trades."
        elif val <= 30.0:
            s = _lerp(val, 25.0, -0.75, 30.0, -1.0)
            note = f"Severe fear (VIX {val:.2f}) indicates defensive positioning and gap risk."
        else:
            s, note = -1.0, f"Panic-level volatility (VIX {val:.2f} > 30) signals acute stress."
        return _clamp(s), note

    if metric == "nifty_chg_20d_pct":
        s = _clamp(val / 8.0 if val >= 0 else val / 10.0)
        if val >= 3.0:
            note = f"Strong upward momentum (+{val:.2f}% in ~20 sessions)."
        elif val <= -3.0:
            note = f"Broad market pullback ({val:.2f}% in ~20 sessions)."
        else:
            note = f"Flat-to-mixed index move ({val:+.2f}% in ~20 sessions)."
        return s, note

    if metric == "fii_net_20d_cr":
        s = _clamp(val / 30_000.0)
        if val >= 5_000:
            note = f"Overseas funds bought net ₹{val:,.0f} Cr, supporting large-cap liquidity."
        elif val <= -5_000:
            note = f"Overseas funds sold net ₹{abs(val):,.0f} Cr, pressuring index heavyweights."
        else:
            note = f"Muted foreign flow (₹{val:+,.0f} Cr net over ~20 sessions)."
        return s, note

    if metric == "usd_inr_chg_20d_pct":
        # Positive USD/INR means weaker INR -> macro headwind for India overall.
        s = _clamp(-val / 3.0 if val >= 0 else -val / 2.5)
        if val >= 1.0:
            note = f"Rupee weakened ({val:+.2f}% USD/INR), adding import-cost and foreign-flow pressure."
        elif val <= -0.8:
            note = f"Rupee strengthened ({val:+.2f}% USD/INR), easing imported inflation."
        else:
            note = f"Rupee traded broadly steady ({val:+.2f}% USD/INR)."
        return s, note

    if metric == "brent_chg_20d_pct":
        # Rising oil is a headwind for India's import bill and margin-sensitive sectors.
        s = _clamp(-val / 15.0)
        if val >= 5.0:
            note = f"Crude oil jumped {val:+.2f}%, pressuring inflation and energy-heavy costs."
        elif val <= -5.0:
            note = f"Crude oil eased {val:+.2f}%, supporting domestic margins and inflation outlook."
        else:
            note = f"Crude oil remained contained ({val:+.2f}% over ~20 sessions)."
        return s, note

    if metric == "gsec_10y_bp_chg_20d":
        s = _clamp(-val / 30.0)
        if val >= 10.0:
            note = f"10Y bond yield climbed {val:+.0f} bps, raising borrowing costs and capping P/E multiples."
        elif val <= -10.0:
            note = f"10Y bond yield fell {val:+.0f} bps, aiding valuations and bank bond books."
        else:
            note = f"10Y bond yield stayed near flat ({val:+.0f} bps)."
        return s, note

    if metric == "dii_net_20d_cr":
        s = _clamp(val / 25_000.0 if val >= 0 else val / 15_000.0)
        if val >= 5_000:
            note = f"Domestic funds absorbed ₹{val:,.0f} Cr, helping cushion market dips."
        elif val <= -5_000:
            note = f"Domestic funds turned net sellers (₹{abs(val):,.0f} Cr), removing key support."
        else:
            note = f"Balanced domestic fund flow (₹{val:+,.0f} Cr net)."
        return s, note

    raise ValueError(f"Unknown macro metric: {metric}")


def _direction_label(norm_signal: float) -> str:
    if norm_signal >= 0.25:
        return "supportive"
    if norm_signal <= -0.60:
        return "severe_headwind"
    if norm_signal <= -0.20:
        return "headwind"
    return "neutral"


def _build_sector_impacts(
    values: dict[str, float],
    regime: str,
) -> dict[str, dict[str, Any]]:
    usd_inr = values.get("usd_inr_chg_20d_pct")
    brent = values.get("brent_chg_20d_pct")
    gsec = values.get("gsec_10y_bp_chg_20d")
    fii = values.get("fii_net_20d_cr")
    vix = values.get("india_vix")
    dii = values.get("dii_net_20d_cr")

    def _entry(
        plain_label: str,
        tooltip: str,
        stance_score: float,
        guidance: str,
        drivers: list[str],
    ) -> dict[str, Any]:
        if not drivers:
            stance = "neutral"
        elif stance_score >= 0.5:
            stance = "tailwind"
        elif stance_score <= -0.5:
            stance = "headwind"
        elif abs(stance_score) < 0.25:
            stance = "mixed"
        else:
            stance = "neutral"
        return {
            "plain_label": plain_label,
            "stance": stance,
            "tooltip": tooltip,
            "guidance": guidance,
            "drivers": drivers,
        }

    # 1. Pharma/API
    pharma_pts, pharma_drv = 0.0, []
    if usd_inr is not None:
        if usd_inr >= 0.8:
            pharma_pts += 0.8
            pharma_drv.append(f"Weaker rupee ({usd_inr:+.2f}%) boosts export realizations.")
        elif usd_inr <= -0.8:
            pharma_pts -= 0.5
            pharma_drv.append(f"Stronger rupee ({usd_inr:+.2f}%) trims export rupee revenue.")
    if brent is not None and brent >= 6.0:
        pharma_pts -= 0.4
        pharma_drv.append(f"Higher oil ({brent:+.2f}%) can lift solvent/logistics costs for APIs.")
    if regime in ("risk_off", "stress"):
        pharma_pts += 0.3
        pharma_drv.append("Defensive healthcare demand often cushions broader equity drawdowns.")
    pharma_guidance = (
        "Exporters gain if the rupee stays soft, though check API solvent costs and USFDA/pricing risks."
        if pharma_pts >= 0.4
        else "Mixed macro backdrop for Pharma/API; focus on company-specific margins, cash conversion, and compliance."
        if pharma_pts > -0.5
        else "Currency or crude cost moves act as a mild margin drag; verify raw-material pass-through."
    )

    # 2. Banks/NBFC
    bank_pts, bank_drv = 0.0, []
    if gsec is not None:
        if gsec <= -8.0:
            bank_pts += 0.9
            bank_drv.append(f"Falling 10Y yield ({gsec:+.0f} bps) supports bond books and NBFC funding costs.")
        elif gsec >= 10.0:
            bank_pts -= 0.9
            bank_drv.append(f"Rising 10Y yield ({gsec:+.0f} bps) raises funding pressure and bond mark-to-market drag.")
    if fii is not None:
        if fii <= -10_000:
            bank_pts -= 0.7
            bank_drv.append(f"Heavy foreign selling (₹{abs(fii):,.0f} Cr) often hits large bank stocks first.")
        elif fii >= 10_000:
            bank_pts += 0.6
            bank_drv.append(f"Foreign inflows (₹{fii:,.0f} Cr) lift liquidity in large-cap lenders.")
    if dii is not None and dii >= 10_000 and (fii is not None and fii < 0):
        bank_pts += 0.2
        bank_drv.append(f"Domestic inflows (₹{dii:,.0f} Cr) partly absorb foreign selling.")
    if vix is not None and vix >= 22.0:
        bank_pts -= 0.4
        bank_drv.append(f"High fear (VIX {vix:.2f}) compresses financial multiples and credit risk appetite.")
    bank_guidance = (
        "Lower yields and/or inflows favor lenders; still verify asset quality (NPAs), NIM, and capital buffers."
        if bank_pts >= 0.5
        else "Funding-cost or foreign-flow pressure weighs on Banks/NBFCs; favor strong deposit franchises."
        if bank_pts <= -0.5
        else "Balanced signals for lenders; key missing rate/flow inputs should be checked before sizing."
    )

    # 3. IT
    it_pts, it_drv = 0.0, []
    if usd_inr is not None:
        if usd_inr >= 0.8:
            it_pts += 0.8
            it_drv.append(f"Weaker rupee ({usd_inr:+.2f}%) adds USD-to-INR revenue translation gain.")
        elif usd_inr <= -0.8:
            it_pts -= 0.7
            it_drv.append(f"Stronger rupee ({usd_inr:+.2f}%) trims translated export margins.")
    if gsec is not None and gsec >= 10.0:
        it_pts -= 0.4
        it_drv.append(f"Rising yields ({gsec:+.0f} bps) pressure high-P/E tech valuations.")
    if regime in ("risk_off", "stress"):
        it_pts -= 0.4
        it_drv.append("Global risk-off moods often coincide with softer client tech spending.")
    it_guidance = (
        "FX translation helps IT margins, though client deal-pipeline trends still drive earnings."
        if it_pts >= 0.5
        else "Global demand caution or valuation pressure offsets FX moves; watch deal TCV and margins."
        if it_pts <= -0.5
        else "Opposing FX and valuation forces keep IT mixed; prioritize steady cash flow and client mix."
    )

    # 4. Auto/Paint/Aviation
    apa_pts, apa_drv = 0.0, []
    if brent is not None:
        if brent >= 6.0:
            apa_pts -= 1.0
            apa_drv.append(f"Crude spike ({brent:+.2f}%) directly raises jet fuel, paint resin, and input costs.")
        elif brent <= -6.0:
            apa_pts += 1.0
            apa_drv.append(f"Falling crude ({brent:+.2f}%) relieves fuel and crude-derivative margin pressure.")
        else:
            apa_drv.append(f"Stable crude ({brent:+.2f}%) limits input-cost surprise.")
    if gsec is not None:
        if gsec >= 10.0:
            apa_pts -= 0.4
            apa_drv.append(f"Higher yields ({gsec:+.0f} bps) can soften auto-loan demand.")
        elif gsec <= -10.0:
            apa_pts += 0.3
            apa_drv.append(f"Lower yields ({gsec:+.0f} bps) ease vehicle financing costs.")
    if usd_inr is not None and usd_inr >= 1.2:
        apa_pts -= 0.3
        apa_drv.append(f"Weaker rupee ({usd_inr:+.2f}%) raises imported chemical, fuel, and lease costs.")
    apa_guidance = (
        "Softer oil and calm rates support margins across Auto, Paints, and Aviation."
        if apa_pts >= 0.5
        else "Higher oil/FX/rates squeeze margins in Auto, Paints, and Aviation unless passed on to buyers."
        if apa_pts <= -0.5
        else "Contained input-cost signals; watch Brent crude closely for sudden margin swings."
    )

    # 5. Shipping
    ship_pts, ship_drv = 0.0, []
    if brent is not None:
        if brent >= 6.0:
            ship_pts -= 0.5
            ship_drv.append(f"Higher crude ({brent:+.2f}%) lifts bunker fuel cost unless freight rates reprice higher.")
        elif brent <= -6.0:
            ship_pts += 0.4
            ship_drv.append(f"Lower crude ({brent:+.2f}%) trims bunker fuel expense.")
    if usd_inr is not None:
        if usd_inr >= 0.8:
            ship_pts += 0.6
            ship_drv.append(f"Weaker rupee ({usd_inr:+.2f}%) lifts USD-linked charter and freight earnings in INR.")
        elif usd_inr <= -0.8:
            ship_pts -= 0.4
            ship_drv.append(f"Stronger rupee ({usd_inr:+.2f}%) lowers INR-translated charter revenue.")
    if regime == "stress":
        ship_pts -= 0.6
        ship_drv.append("Global stress can disrupt trade volumes and raise charter rate volatility.")
    ship_guidance = (
        "Currency or fuel dynamics offer a net cushion, though shipping remains strongly tied to global freight indices."
        if ship_pts >= 0.5
        else "Fuel cost or trade-stress pressure warrants checking spot tanker/dry-bulk rates before relying on macro cues."
        if ship_pts <= -0.5
        else "Mixed bunker-fuel vs FX impact; track global freight rates (BDTI/BCTI/BDI) alongside INR."
    )

    return {
        "Pharma/API": _entry(
            "Pharma & Active Ingredients (Defensive / Export)",
            "Export-led drug and API makers benefit from a weaker rupee but import some solvents and raw materials.",
            pharma_pts,
            pharma_guidance,
            pharma_drv,
        ),
        "Banks/NBFC": _entry(
            "Banks & Lenders (Rate & Flow Sensitive)",
            "Lenders react sharply to government bond yields (borrowing/treasury impact) and foreign fund flows.",
            bank_pts,
            bank_guidance,
            bank_drv,
        ),
        "IT": _entry(
            "IT Services (Export / Rate Sensitive)",
            "Indian IT earns largely in USD/EUR; a weaker rupee boosts revenue, while high yields and global slowdowns weigh on valuations.",
            it_pts,
            it_guidance,
            it_drv,
        ),
        "Auto/Paint/Aviation": _entry(
            "Auto, Paints & Aviation (Oil & Rate Sensitive)",
            "Fuel, resins, and solvents move closely with Brent crude; auto sales also respond to borrowing rates.",
            apa_pts,
            apa_guidance,
            apa_drv,
        ),
        "Shipping": _entry(
            "Shipping & Tankers (Freight / Oil / USD)",
            "Charters are often priced in USD while bunker fuel tracks crude oil and volumes follow global trade.",
            ship_pts,
            ship_guidance,
            ship_drv,
        ),
    }


def classify_regime(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Deterministically classify India's macro market regime from optional indicators.

    Inputs (all optional, finite numbers only; missing/non-finite treated as missing):
    - `india_vix` (> 0)
    - `usd_inr_chg_20d_pct`
    - `brent_chg_20d_pct`
    - `gsec_10y_bp_chg_20d`
    - `fii_net_20d_cr`
    - `dii_net_20d_cr`
    - `nifty_chg_20d_pct`
    """
    src = snapshot if isinstance(snapshot, dict) else {}
    total_weight = sum(spec["weight"] for spec in INPUT_SPECS.values())

    values: dict[str, float] = {}
    missing_inputs: list[str] = []
    missing_input_details: list[dict[str, str]] = []
    raw_signals: list[tuple[str, float, float, str]] = []
    avail_weight = 0.0

    for metric, spec in INPUT_SPECS.items():
        val = _finite_number(src.get(metric), positive_only=(metric == "india_vix"))
        if val is None:
            missing_inputs.append(metric)
            missing_input_details.append(
                {
                    "metric": metric,
                    "plain_label": spec["plain_label"],
                    "technical_label": spec["technical_label"],
                    "tooltip": spec["tooltip"],
                }
            )
            continue
        norm_s, reason = _score_metric(metric, val)
        values[metric] = val
        avail_weight += spec["weight"]
        raw_signals.append((metric, val, norm_s, reason))

    signals: list[dict[str, Any]] = []
    score = 0.0
    if avail_weight > 0.0:
        for metric, val, norm_s, reason in raw_signals:
            spec = INPUT_SPECS[metric]
            raw_pts = norm_s * spec["weight"]
            impact = (raw_pts / avail_weight) * 100.0
            score += impact
            signals.append(
                {
                    "metric": metric,
                    "plain_label": spec["plain_label"],
                    "technical_label": spec["technical_label"],
                    "tooltip": spec["tooltip"],
                    "unit": spec["unit"],
                    "value": round(val, 4),
                    "weight": spec["weight"],
                    "raw_points": round(raw_pts, 2),
                    "impact": round(impact, 2),
                    "direction": _direction_label(norm_s),
                    "reason": reason,
                }
            )
        score = max(-100.0, min(100.0, score))

    vix = values.get("india_vix")
    if avail_weight == 0.0:
        regime = "range_bound"
        confidence = 0.0
        confidence_note = "No usable macro inputs supplied; treat regime as unknown until data is loaded."
        plain_override = "Insufficient Data (Mixed Placeholder)"
    else:
        if score < -55.0 or (vix is not None and (vix >= 35.0 or (vix >= 30.0 and score <= -35.0))):
            regime = "stress"
        elif score < -20.0:
            regime = "risk_off"
        elif score >= 30.0:
            regime = "risk_on"
        else:
            regime = "range_bound"
        confidence = round(avail_weight / total_weight, 2)
        if missing_inputs:
            confidence_note = (
                f"Coverage is {len(values)}/{len(INPUT_SPECS)} indicators ({confidence:.0%} weight); "
                f"confidence lowered for missing {', '.join(missing_inputs)}."
            )
        else:
            confidence_note = f"All {len(INPUT_SPECS)}/{len(INPUT_SPECS)} macro indicators supplied (100% weight coverage)."
        plain_override = REGIME_META[regime]["plain_label"]

    return {
        "regime": regime,
        "plain_label": plain_override,
        "tooltip": REGIME_META[regime]["tooltip"],
        "score": round(score, 2),
        "signals": signals,
        "missing_inputs": missing_inputs,
        "missing_input_details": missing_input_details,
        "available_count": len(values),
        "total_inputs": len(INPUT_SPECS),
        "confidence": confidence,
        "confidence_note": confidence_note,
        "sector_impacts": _build_sector_impacts(values, regime),
        "as_of": str(src.get("as_of") or ""),
        "delayed": bool(src.get("delayed", True)),
        "verified": bool(src.get("verified", False)),
    }


def _default_yahoo_fetch(ticker: str, timeout: int) -> dict[str, Any]:
    encoded = urllib.parse.quote(ticker, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=3mo&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_yahoo_series(payload: dict[str, Any], ticker: str, mode: str) -> tuple[float, str]:
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        raise RuntimeError(f"Empty chart result for {ticker}")
    res = result[0]
    meta = res.get("meta") or {}
    timestamps = res.get("timestamp") or []
    quotes = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    raw_closes = quotes.get("close") or []

    pairs: list[tuple[float, int | None]] = []
    for i, c in enumerate(raw_closes):
        val = _finite_number(c, positive_only=True)
        if val is not None:
            ts = timestamps[i] if i < len(timestamps) and isinstance(timestamps[i], (int, float)) else None
            pairs.append((val, int(ts) if ts is not None else None))

    mkt_time = meta.get("regularMarketTime")
    if isinstance(mkt_time, (int, float)) and math.isfinite(mkt_time):
        observed_at = datetime.fromtimestamp(mkt_time, IST).isoformat()
    elif pairs and pairs[-1][1] is not None:
        observed_at = datetime.fromtimestamp(pairs[-1][1], IST).isoformat()
    else:
        observed_at = ""

    if mode == "level":
        spot = _finite_number(meta.get("regularMarketPrice"), positive_only=True)
        if spot is None:
            if not pairs:
                raise RuntimeError(f"No valid close prices for {ticker}")
            spot = pairs[-1][0]
        return round(spot, 4), observed_at

    # 20-trading-bar percentage change requires at least 21 completed bars.
    if len(pairs) < 21:
        raise RuntimeError(f"Need >= 21 valid daily closes for {ticker}, got {len(pairs)}")
    latest_close = pairs[-1][0]
    prior_close = pairs[-21][0]
    pct = ((latest_close / prior_close) - 1.0) * 100.0
    if not math.isfinite(pct):
        raise RuntimeError(f"Non-finite 20d change for {ticker}")
    return round(pct, 4), observed_at


def fetch_india_macro_snapshot(
    *,
    timeout: int = 10,
    fetcher: Callable[[str, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Best-effort public delayed Yahoo Finance fetch for India macro indicators.

    Never sends private portfolio details or credentials. Observation timestamps reflect
    upstream market times (IST), never local download time. Marks `delayed=True` and
    `verified=False` and captures per-symbol failures cleanly in `gaps[]`.
    """
    fetch_fn = fetcher or _default_yahoo_fetch
    fetched_at = datetime.now(timezone.utc).astimezone(IST).isoformat()

    snapshot: dict[str, Any] = {
        "india_vix": None,
        "usd_inr_chg_20d_pct": None,
        "brent_chg_20d_pct": None,
        "nifty_chg_20d_pct": None,
        "gsec_10y_bp_chg_20d": None,
        "fii_net_20d_cr": None,
        "dii_net_20d_cr": None,
    }
    observations: dict[str, dict[str, Any]] = {}
    gaps: list[str] = []
    latest_obs_dt: datetime | None = None

    for metric, cfg in _YAHOO_MACRO_TICKERS.items():
        ticker = cfg["ticker"]
        source_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker, safe='')}?range=3mo&interval=1d"
        try:
            raw = fetch_fn(ticker, timeout)
            value, observed_at = _parse_yahoo_series(raw, ticker, cfg["mode"])
            snapshot[metric] = value
            observations[metric] = {
                "ticker": ticker,
                "plain_label": INPUT_SPECS[metric]["plain_label"],
                "technical_label": INPUT_SPECS[metric]["technical_label"],
                "value": value,
                "observed_at": observed_at,
                "interval": "1d",
                "delayed": True,
                "verified": False,
                "provider": "yahoo_public",
                "source_url": source_url,
            }
            if observed_at:
                dt = datetime.fromisoformat(observed_at)
                if latest_obs_dt is None or dt > latest_obs_dt:
                    latest_obs_dt = dt
        except Exception as exc:
            gaps.append(f"{metric} ({ticker}): {exc}")

    for metric in ("gsec_10y_bp_chg_20d", "fii_net_20d_cr", "dii_net_20d_cr"):
        gaps.append(_NON_YAHOO_GAPS[metric])

    snapshot.update(
        {
            "as_of": latest_obs_dt.isoformat() if latest_obs_dt is not None else "",
            "fetched_at": fetched_at,
            "provider": "yahoo_public",
            "delayed": True,
            "verified": False,
            "observations": observations,
            "gaps": gaps,
            "source_note": "Indicative delayed public Yahoo Finance quotes only; verify against NSE/BSE/RBI before decisions.",
        }
    )
    return snapshot
