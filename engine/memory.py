"""Persistent decision diary, calibration scoring (Brier), and lesson recall.

Inspired by TradingAgents' reflection loop without silently retuning any model weights.
"""

from __future__ import annotations

from datetime import date
import json
from math import isfinite
from typing import Any

from .data_provider import ROOT
from .storage import checked, private_dir, write_private

BULLISH_ACTIONS = frozenset({"BUY", "ACCUMULATE"})
BEARISH_ACTIONS = frozenset({"SELL", "REDUCE", "AVOID"})


def _read_jsonl(path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def evaluate_matured_calls(
    records: list[dict[str, Any]],
    closes: dict[str, float],
    benchmark_return: float | None = None,
    *,
    as_of: str | date | None = None,
) -> dict[str, Any]:
    """Grade matured decisions only (`review_date <= as_of`) against verified closes."""
    today = date.fromisoformat(str(as_of)[:10]) if as_of else date.today()
    graded = []
    brier_terms = []
    hits = 0
    excess_list = []

    for rec in records:
        r_date_raw = rec.get("review_date")
        if not r_date_raw:
            continue
        try:
            r_date = date.fromisoformat(str(r_date_raw)[:10])
        except ValueError:
            continue
        if r_date > today:
            continue
        sym = str(rec.get("symbol", ""))
        action = str(rec.get("action", "")).upper()
        ref = rec.get("reference_price")
        cur = closes.get(sym)
        if action not in (BULLISH_ACTIONS | BEARISH_ACTIONS):
            continue
        if ref is None or cur is None or not (isfinite(ref) and isfinite(cur) and ref > 0 and cur > 0):
            continue
        ret = (float(cur) / float(ref)) - 1.0
        excess = ret - float(benchmark_return) if benchmark_return is not None else ret
        correct = (ret > 0.0) if action in BULLISH_ACTIONS else (ret < 0.0)
        hits += int(correct)
        excess_list.append(excess)

        conf = rec.get("confidence")
        if isinstance(conf, (int, float)) and isfinite(conf) and 0.0 <= conf <= 1.0:
            outcome = 1.0 if correct else 0.0
            brier_terms.append((float(conf) - outcome) ** 2)

        graded.append(
            {
                "symbol": sym,
                "action": action,
                "review_date": r_date.isoformat(),
                "return": round(ret, 4),
                "excess_return": round(excess, 4),
                "hit": correct,
                "confidence": conf,
            }
        )

    count = len(graded)
    return {
        "matured_count": count,
        "hits": hits,
        "hit_rate": round(hits / count, 4) if count else None,
        "avg_excess_return": round(sum(excess_list) / count, 4) if count else None,
        "brier_score": round(sum(brier_terms) / len(brier_terms), 4) if brier_terms else None,
        "calls": graded,
    }


def record_lesson(
    symbol: str,
    note: str,
    *,
    sector: str = "",
    tags: list[str] | None = None,
    root=ROOT,
) -> dict[str, Any]:
    """Append a compact dated lesson to `memory/lessons.jsonl` inside the private workspace."""
    path = checked(root / "memory" / "lessons.jsonl", root)
    private_dir(path.parent)
    entry = {
        "date": date.today().isoformat(),
        "symbol": str(symbol).upper(),
        "sector": str(sector).lower(),
        "tags": [str(t).lower() for t in (tags or [])],
        "note": str(note).strip(),
    }
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    write_private(path, existing + json.dumps(entry) + "\n")
    return entry


def recall_lessons(
    symbol: str,
    *,
    sector: str = "",
    tags: list[str] | None = None,
    limit: int = 3,
    root=ROOT,
) -> list[dict[str, Any]]:
    """Return top relevant past lessons matching symbol, sector, or risk tags."""
    path = root / "memory" / "lessons.jsonl"
    rows = _read_jsonl(path)
    if not rows:
        return []
    sym_u = str(symbol).upper()
    sec_l = str(sector).lower()
    tag_set = {str(t).lower() for t in (tags or [])}

    scored = []
    for idx, row in enumerate(rows):
        score = 0
        if str(row.get("symbol", "")).upper() == sym_u:
            score += 5
        if sec_l and str(row.get("sector", "")).lower() == sec_l:
            score += 3
        row_tags = {str(t).lower() for t in (row.get("tags") or [])}
        score += len(tag_set & row_tags) * 2
        if score > 0:
            scored.append((score, idx, row))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [row for _, _, row in scored[:limit]]
