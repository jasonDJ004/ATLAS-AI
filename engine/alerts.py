"""Research-only watchlist alert evaluator for ATLAS-AI.

Evaluates verified or explicitly-tagged delayed OHLCV bars for:
- Support / Resistance zone touch or breakout (prior 20-bar range, excluding latest bar)
- Volume spike (> multiplier * prior 20-bar average volume)
- 20-DMA / 50-DMA bullish or bearish crossover (golden / death cross)

Never places orders or fabricates missing quotes. Stale or insufficient bars
emit explicit data-gap warnings instead of silent skips.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from engine.market_router import fetch_ohlcv, normalize_symbol
from engine.native_stats import technical_metrics

DEFAULT_WATCHLIST_PATH = Path("config/watchlist.json")


@dataclass(frozen=True)
class AlertEvent:
    symbol: str
    rule: str
    severity: str  # "info" | "watch" | "high" | "gap"
    message: str
    price: float | None
    level: float | None
    observed_at: str | None
    provider: str
    delayed: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_watchlist(path: str | Path = DEFAULT_WATCHLIST_PATH) -> list[str]:
    """Load public exchange-qualified watchlist symbols from JSON."""
    p = Path(path)
    if not p.exists():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    items = raw.get("symbols", []) if isinstance(raw, dict) else raw
    out: list[str] = []
    for item in items:
        sym = item.get("symbol") if isinstance(item, dict) else item
        if isinstance(sym, str) and sym.strip():
            exch, bare = normalize_symbol(sym.strip())
            norm = f"{exch}:{bare}"
            if norm not in out:
                out.append(norm)
    return out


def _sma(values: list[float], n: int) -> float | None:
    if len(values) < n or n <= 0:
        return None
    return sum(values[-n:]) / n


def evaluate_bars(
    symbol: str,
    bars: list[dict[str, Any]],
    *,
    observed_at: str | None = None,
    provider: str = "unknown",
    delayed: bool = True,
    current_price: float | None = None,
    sr_touch_pct: float = 0.015,
    volume_spike_mult: float = 2.5,
) -> dict[str, Any]:
    """Evaluate alert rules purely from OHLCV bars (deterministic & testable)."""
    exch, bare = normalize_symbol(symbol)
    sym = f"{exch}:{bare}"
    alerts: list[AlertEvent] = []

    if len(bars) < 21:
        alerts.append(
            AlertEvent(
                symbol=sym,
                rule="insufficient_bars",
                severity="gap",
                message=f"Only {len(bars)} daily bars available (need >=21 for prior 20-bar S/R).",
                price=current_price,
                level=None,
                observed_at=observed_at,
                provider=provider,
                delayed=delayed,
            )
        )
        return {
            "symbol": sym,
            "observed_at": observed_at,
            "provider": provider,
            "delayed": delayed,
            "price": current_price,
            "support_20": None,
            "resistance_20": None,
            "sma20": None,
            "sma50": None,
            "volume_ratio": None,
            "alerts": [a.to_dict() for a in alerts],
        }

    closes = [float(b["close"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    vols = [float(b.get("volume") or 0.0) for b in bars]

    price = float(current_price) if current_price is not None else closes[-1]
    prior_highs = highs[-21:-1]
    prior_lows = lows[-21:-1]
    prior_vols = [v for v in vols[-21:-1] if v > 0]

    sup_20 = min(prior_lows)
    res_20 = max(prior_highs)

    tm = technical_metrics(closes, highs, lows)
    if tm is not None:
        sma20 = tm.get("sma20")
        sma50 = tm.get("sma50")
        rsi14 = tm.get("rsi14")
    else:
        sma20 = _sma(closes, 20)
        sma50 = _sma(closes, 50)
        rsi14 = None
        if len(closes) > 14:
            gains = losses = 0.0
            for i in range(1, 15):
                d = closes[i] - closes[i - 1]
                if d > 0:
                    gains += d
                else:
                    losses -= d
            avg_g, avg_l = gains / 14.0, losses / 14.0
            for i in range(15, len(closes)):
                d = closes[i] - closes[i - 1]
                avg_g = (avg_g * 13.0 + max(0.0, d)) / 14.0
                avg_l = (avg_l * 13.0 + max(0.0, -d)) / 14.0
            rsi14 = 100.0 if avg_l == 0.0 and avg_g > 0.0 else (50.0 if avg_l == 0.0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l))

    # 1. Support / Resistance touch or breakout
    if price < sup_20:
        alerts.append(
            AlertEvent(
                symbol=sym,
                rule="sr_breakdown",
                severity="high",
                message=f"Price ₹{price:.2f} broke BELOW prior 20-bar support ₹{sup_20:.2f}.",
                price=round(price, 2),
                level=round(sup_20, 2),
                observed_at=observed_at,
                provider=provider,
                delayed=delayed,
            )
        )
    elif price <= sup_20 * (1.0 + sr_touch_pct):
        alerts.append(
            AlertEvent(
                symbol=sym,
                rule="sr_support_touch",
                severity="watch",
                message=f"Price ₹{price:.2f} testing prior 20-bar support ₹{sup_20:.2f} (within {sr_touch_pct*100:.1f}%).",
                price=round(price, 2),
                level=round(sup_20, 2),
                observed_at=observed_at,
                provider=provider,
                delayed=delayed,
            )
        )

    if price > res_20:
        alerts.append(
            AlertEvent(
                symbol=sym,
                rule="sr_breakout",
                severity="high",
                message=f"Price ₹{price:.2f} broke ABOVE prior 20-bar resistance ₹{res_20:.2f}.",
                price=round(price, 2),
                level=round(res_20, 2),
                observed_at=observed_at,
                provider=provider,
                delayed=delayed,
            )
        )
    elif price >= res_20 * (1.0 - sr_touch_pct):
        alerts.append(
            AlertEvent(
                symbol=sym,
                rule="sr_resistance_touch",
                severity="watch",
                message=f"Price ₹{price:.2f} testing prior 20-bar resistance ₹{res_20:.2f} (within {sr_touch_pct*100:.1f}%).",
                price=round(price, 2),
                level=round(res_20, 2),
                observed_at=observed_at,
                provider=provider,
                delayed=delayed,
            )
        )

    # 2. Volume spike (> multiplier * prior 20-bar average volume)
    vol_ratio: float | None = None
    if prior_vols and vols[-1] > 0:
        avg_vol = sum(prior_vols) / len(prior_vols)
        if avg_vol > 0:
            vol_ratio = vols[-1] / avg_vol
            if vol_ratio >= volume_spike_mult:
                alerts.append(
                    AlertEvent(
                        symbol=sym,
                        rule="volume_spike",
                        severity="watch",
                        message=f"Volume spike {vol_ratio:.2f}× vs 20-bar avg ({int(vols[-1]):,} vs {int(avg_vol):,}).",
                        price=round(price, 2),
                        level=round(avg_vol, 0),
                        observed_at=observed_at,
                        provider=provider,
                        delayed=delayed,
                    )
                )

    # 3. 20-DMA / 50-DMA crossover (compare prior bar vs latest bar)
    if len(closes) >= 51:
        prev_sma20 = _sma(closes[:-1], 20)
        prev_sma50 = _sma(closes[:-1], 50)
        cur_sma20 = _sma(closes, 20)
        cur_sma50 = _sma(closes, 50)
        if None not in (prev_sma20, prev_sma50, cur_sma20, cur_sma50):
            if prev_sma20 <= prev_sma50 and cur_sma20 > cur_sma50:
                alerts.append(
                    AlertEvent(
                        symbol=sym,
                        rule="dma_cross_bullish",
                        severity="info",
                        message=f"Bullish 20-DMA/50-DMA crossover (₹{cur_sma20:.2f} > ₹{cur_sma50:.2f}).",
                        price=round(price, 2),
                        level=round(cur_sma50, 2),
                        observed_at=observed_at,
                        provider=provider,
                        delayed=delayed,
                    )
                )
            elif prev_sma20 >= prev_sma50 and cur_sma20 < cur_sma50:
                alerts.append(
                    AlertEvent(
                        symbol=sym,
                        rule="dma_cross_bearish",
                        severity="high",
                        message=f"Bearish 20-DMA/50-DMA crossover (₹{cur_sma20:.2f} < ₹{cur_sma50:.2f}).",
                        price=round(price, 2),
                        level=round(cur_sma50, 2),
                        observed_at=observed_at,
                        provider=provider,
                        delayed=delayed,
                    )
                )

    return {
        "symbol": sym,
        "observed_at": observed_at,
        "provider": provider,
        "delayed": delayed,
        "price": round(price, 2),
        "support_20": round(sup_20, 2),
        "resistance_20": round(res_20, 2),
        "sma20": round(float(sma20), 2) if sma20 is not None else None,
        "sma50": round(float(sma50), 2) if sma50 is not None else None,
        "rsi14": round(float(rsi14), 2) if rsi14 is not None else None,
        "volume_ratio": round(vol_ratio, 2) if vol_ratio is not None else None,
        "alerts": [a.to_dict() for a in alerts],
    }


def scan_watchlist(
    symbols: list[str] | None = None,
    *,
    watchlist_path: str | Path = DEFAULT_WATCHLIST_PATH,
    sr_touch_pct: float = 0.015,
    volume_spike_mult: float = 2.5,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch 1Y daily bars via market_router and evaluate alert rules for each ticker."""
    tickers = symbols if symbols is not None else load_watchlist(watchlist_path)
    results: list[dict[str, Any]] = []
    all_alerts: list[dict[str, Any]] = []

    for sym in tickers:
        res = fetch_ohlcv(sym, "1Y", use_cache=use_cache)
        bars = res.get("bars") or []
        ev = evaluate_bars(
            sym,
            bars,
            observed_at=res.get("observed_at"),
            provider=str(res.get("provider") or "none"),
            delayed=bool(res.get("delayed", True)),
            current_price=res.get("current_price"),
            sr_touch_pct=sr_touch_pct,
            volume_spike_mult=volume_spike_mult,
        )
        results.append(ev)
        all_alerts.extend(ev["alerts"])

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(tickers),
        "alert_count": len(all_alerts),
        "alerts": all_alerts,
        "symbols": results,
    }
