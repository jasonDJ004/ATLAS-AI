"""Corporate action ledger & split/bonus price/EPS normalization (pure stdlib).

Prevents unadjusted corporate-action cliffs (e.g., 1:1 bonus + 1:5 split = 10x)
from corrupting OHLCV bars, volume continuity, historical EPS comparisons, or
cross-vendor profit-per-share checks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import math
from typing import Any, Sequence

from .data_provider import IST

VALID_KINDS = frozenset({"split", "bonus", "dividend", "rights"})

ACTION_PLAIN_META: dict[str, dict[str, str]] = {
    "split": {
        "plain_label": "Share Split",
        "tooltip": "Each existing share is divided into smaller pieces; price adjusts down and share count rises in proportion.",
    },
    "bonus": {
        "plain_label": "Free Bonus Shares",
        "tooltip": "Extra shares issued free to existing shareholders; total investment value stays the same.",
    },
    "dividend": {
        "plain_label": "Cash Dividend",
        "tooltip": "Cash profit paid per share; does not change share count.",
    },
    "rights": {
        "plain_label": "Rights Issue",
        "tooltip": "Option for existing holders to buy new shares; exact ex-rights price factor requires cum-rights and issue price.",
    },
}


def _parse_iso_date(val: str | date) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    text = str(val).strip()
    if len(text) < 10:
        raise ValueError(f"Invalid ISO date: {val!r}")
    return date.fromisoformat(text[:10])


def _bar_date(bar_time: Any) -> date:
    if isinstance(bar_time, datetime):
        return bar_time.astimezone(IST).date() if bar_time.tzinfo else bar_time.date()
    if isinstance(bar_time, date):
        return bar_time
    if isinstance(bar_time, (int, float)) and not isinstance(bar_time, bool) and math.isfinite(bar_time):
        return datetime.fromtimestamp(float(bar_time), timezone.utc).astimezone(IST).date()
    return _parse_iso_date(str(bar_time))


def _norm_symbol(sym: str) -> str:
    return str(sym).strip().upper().split(":")[-1]


@dataclass(frozen=True)
class CorporateAction:
    """Single corporate action record.

    Ratio convention:
    - `kind="split"`: `ratio_num` new shares for every `ratio_den` old shares
      (e.g., 1-into-5 split / FV ₹10 -> ₹2 is `ratio_num=5, ratio_den=1` => `5.0x`;
      use `CorporateAction.split_by_face_value(..., old_fv=10, new_fv=2)` if preferred).
    - `kind="bonus"`: `ratio_num` bonus shares issued for every `ratio_den` existing shares
      (e.g., 1:1 bonus is `ratio_num=1, ratio_den=1` => `(1 + 1) / 1 = 2.0x`).
    - `kind="dividend"` / `"rights"`: share-count factor is `1.0` (cash payout / unpriced rights).
    """

    symbol: str
    ex_date: str
    kind: str
    ratio_num: float
    ratio_den: float
    note: str = ""
    source: str = ""

    def __post_init__(self) -> None:
        sym = str(self.symbol).strip().upper()
        if not sym:
            raise ValueError("CorporateAction.symbol must be non-empty")
        parsed_date = _parse_iso_date(self.ex_date).isoformat()
        kind = str(self.kind).strip().lower()
        if kind not in VALID_KINDS:
            raise ValueError(f"Unsupported corporate action kind: {self.kind!r}; expected one of {sorted(VALID_KINDS)}")
        if isinstance(self.ratio_num, bool) or isinstance(self.ratio_den, bool):
            raise ValueError("ratio_num and ratio_den must be numeric, not bool")
        num = float(self.ratio_num)
        den = float(self.ratio_den)
        if not (math.isfinite(num) and math.isfinite(den)):
            raise ValueError("ratio_num and ratio_den must be finite numbers")
        if den <= 0.0:
            raise ValueError("ratio_den must be strictly positive")
        if kind in {"split", "bonus"} and num <= 0.0:
            raise ValueError(f"ratio_num must be strictly positive for {kind}")
        if kind in {"dividend", "rights"} and num < 0.0:
            raise ValueError(f"ratio_num cannot be negative for {kind}")

        object.__setattr__(self, "symbol", sym)
        object.__setattr__(self, "ex_date", parsed_date)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "ratio_num", num)
        object.__setattr__(self, "ratio_den", den)

    @classmethod
    def split_by_face_value(
        cls,
        symbol: str,
        ex_date: str,
        old_face_value: float,
        new_face_value: float,
        *,
        note: str = "",
        source: str = "",
    ) -> CorporateAction:
        """Create a split action from face-value reduction (e.g., ₹10 -> ₹2 => 5.0x)."""
        return cls(
            symbol=symbol,
            ex_date=ex_date,
            kind="split",
            ratio_num=float(old_face_value),
            ratio_den=float(new_face_value),
            note=note or f"Face value split {old_face_value:g} -> {new_face_value:g}",
            source=source,
        )

    def single_factor(self) -> float:
        """Share-count multiplier for this single action."""
        if self.kind == "split":
            return self.ratio_num / self.ratio_den
        if self.kind == "bonus":
            return (self.ratio_num + self.ratio_den) / self.ratio_den
        return 1.0

    def to_dict(self) -> dict[str, Any]:
        meta = ACTION_PLAIN_META[self.kind]
        return {
            "symbol": self.symbol,
            "ex_date": self.ex_date,
            "kind": self.kind,
            "plain_label": meta["plain_label"],
            "tooltip": meta["tooltip"],
            "ratio_num": self.ratio_num,
            "ratio_den": self.ratio_den,
            "factor": self.single_factor(),
            "note": self.note,
            "source": self.source,
        }


def _matching_actions(
    actions: Sequence[CorporateAction],
    *,
    symbol: str | None = None,
    after_date: date | None = None,
) -> list[CorporateAction]:
    sym_norm = _norm_symbol(symbol) if symbol is not None else None
    out: list[CorporateAction] = []
    for act in actions:
        if sym_norm is not None and _norm_symbol(act.symbol) != sym_norm:
            continue
        if after_date is not None and not (after_date < _parse_iso_date(act.ex_date)):
            continue
        out.append(act)
    return out


def action_factor(
    actions: Sequence[CorporateAction],
    *,
    symbol: str | None = None,
    after_date: str | date | None = None,
) -> float:
    """Return cumulative share-count multiplier across matching split/bonus actions.

    Examples:
    - 1:1 bonus (`ratio_num=1, ratio_den=1`) -> `2.0`
    - 1-into-5 split (`ratio_num=5, ratio_den=1`) -> `5.0`
    - Combined AHCL 1:1 bonus + 1:5 split on `2026-04-24` -> `10.0`
    - Dividends and unpriced rights return `1.0`.
    """
    cutoff = _parse_iso_date(after_date) if after_date is not None else None
    factor = 1.0
    for act in _matching_actions(actions, symbol=symbol, after_date=cutoff):
        f = act.single_factor()
        if not math.isfinite(f) or f <= 0.0:
            raise ValueError(f"Invalid action factor computed for {act}")
        factor *= f
    if not math.isfinite(factor) or factor <= 0.0:
        raise ValueError("Cumulative action factor overflowed or became non-positive")
    return factor


def adjust_ohlcv_bars(
    bars: Sequence[dict[str, Any]],
    actions: Sequence[CorporateAction],
    *,
    symbol: str | None = None,
) -> list[dict[str, Any]]:
    """Adjust OHLCV bars backward across splits/bonuses without mutating inputs.

    Strictly adjusts only bars with `bar_date < action.ex_date`:
    - `open`, `high`, `low`, `close` divided by cumulative factor
    - `volume` multiplied by cumulative factor (preserving traded INR turnover!)
    """
    applicable = [act for act in _matching_actions(actions, symbol=symbol) if act.single_factor() != 1.0]
    adjusted: list[dict[str, Any]] = []

    for bar in bars:
        row = dict(bar)
        b_day = _bar_date(row["time"])
        factor = 1.0
        for act in applicable:
            if b_day < _parse_iso_date(act.ex_date):
                factor *= act.single_factor()

        if factor != 1.0:
            for field in ("open", "high", "low", "close"):
                if field in row and row[field] is not None:
                    val = float(row[field])
                    if not math.isfinite(val):
                        raise ValueError(f"Non-finite {field} in bar at {row['time']!r}")
                    row[field] = val / factor
            if "volume" in row and row["volume"] is not None:
                vol = float(row["volume"])
                if not math.isfinite(vol):
                    raise ValueError(f"Non-finite volume in bar at {row['time']!r}")
                row["volume"] = vol * factor
        adjusted.append(row)

    return adjusted


def adjust_per_share_metric(
    value: float,
    actions: Sequence[CorporateAction],
    metric_as_of: str | date,
    *,
    symbol: str | None = None,
) -> float:
    """Adjust historical EPS / BVPS / dividend-per-share for later splits and bonuses.

    Strictly applies actions whose `ex_date` is after `metric_as_of` (`metric_as_of < ex_date`).
    """
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("value must be a finite number")
    factor = action_factor(actions, symbol=symbol, after_date=metric_as_of)
    return float(value) / factor


def _subset_factors(actions: Sequence[CorporateAction]) -> list[tuple[float, str]]:
    """Individual action factors (non-1.0) for diagnosing partial vendor adjustments."""
    items: list[tuple[float, str]] = []
    for act in actions:
        f = act.single_factor()
        if abs(f - 1.0) > 1e-9:
            items.append((f, f"{act.kind} {act.ex_date} ({f:g}x)"))
    return items


def reconcile_vendor_eps(
    reported_eps_a: float | None,
    reported_eps_b: float | None,
    actions: Sequence[CorporateAction],
    *,
    label_a: str = "Vendor A",
    label_b: str = "Vendor B",
    rel_tol: float = 0.02,
    symbol: str | None = None,
) -> dict[str, Any]:
    """Compare two vendors' reported EPS values and detect split/bonus mismatches.

    Identifies:
    - `none`: both EPS values agree within `rel_tol`
    - `split_bonus_unadjusted`: ratio matches cumulative `action_factor(actions)` (one vendor is unadjusted)
    - `partial_corporate_action`: ratio matches one action in `actions` (vendor missed one of multiple actions)
    - `sign_mismatch`: opposite signs (profit vs loss)
    - `other_discrepancy`: unexplained gap unrelated to recorded split/bonus actions
    - `missing_input`: one or both inputs missing
    """
    if not (0.0 <= rel_tol < 1.0) or not math.isfinite(rel_tol):
        raise ValueError("rel_tol must be finite and in [0, 1)")

    matched_actions = _matching_actions(actions, symbol=symbol)
    cum_factor = action_factor(matched_actions)

    if reported_eps_a is None or reported_eps_b is None:
        return {
            "matched": False,
            "mismatch_kind": "missing_input",
            "plain_label": "Missing Profit-Per-Share Data",
            "tooltip": "Both vendor EPS numbers are needed to check for split or bonus mismatches.",
            "reported_eps_a": reported_eps_a,
            "reported_eps_b": reported_eps_b,
            "expected_factor": round(cum_factor, 6),
            "observed_ratio": None,
            "suspected_unadjusted": None,
            "explanation": f"Cannot compare {label_a} and {label_b} because at least one EPS figure is missing.",
        }

    if isinstance(reported_eps_a, bool) or isinstance(reported_eps_b, bool):
        raise ValueError("EPS values must be numeric, not bool")
    eps_a = float(reported_eps_a)
    eps_b = float(reported_eps_b)
    if not (math.isfinite(eps_a) and math.isfinite(eps_b)):
        raise ValueError("EPS values must be finite numbers")

    if eps_a == 0.0 and eps_b == 0.0:
        return {
            "matched": True,
            "mismatch_kind": "none",
            "plain_label": "Profit-Per-Share Figures Match",
            "tooltip": "Both vendors report ₹0.00 EPS within tolerance.",
            "reported_eps_a": eps_a,
            "reported_eps_b": eps_b,
            "expected_factor": round(cum_factor, 6),
            "observed_ratio": None,
            "suspected_unadjusted": None,
            "explanation": f"{label_a} and {label_b} both report ₹0.00 EPS.",
        }

    if math.isclose(eps_a, eps_b, rel_tol=rel_tol, abs_tol=1e-6):
        return {
            "matched": True,
            "mismatch_kind": "none",
            "plain_label": "Profit-Per-Share Figures Match",
            "tooltip": "Both data sources report consistent earnings per share after rounding.",
            "reported_eps_a": eps_a,
            "reported_eps_b": eps_b,
            "expected_factor": round(cum_factor, 6),
            "observed_ratio": round(eps_a / eps_b, 6) if eps_b != 0.0 else None,
            "suspected_unadjusted": None,
            "explanation": f"{label_a} (₹{eps_a:.2f}) and {label_b} (₹{eps_b:.2f}) agree within {rel_tol:.1%}.",
        }

    if eps_a == 0.0 or eps_b == 0.0:
        return {
            "matched": False,
            "mismatch_kind": "other_discrepancy",
            "plain_label": "Unexplained Profit-Per-Share Gap",
            "tooltip": "One source reports zero EPS while the other reports non-zero; verify in exchange filings.",
            "reported_eps_a": eps_a,
            "reported_eps_b": eps_b,
            "expected_factor": round(cum_factor, 6),
            "observed_ratio": None,
            "suspected_unadjusted": None,
            "explanation": f"{label_a} reports ₹{eps_a:.2f} while {label_b} reports ₹{eps_b:.2f}.",
        }

    if (eps_a > 0.0) != (eps_b > 0.0):
        return {
            "matched": False,
            "mismatch_kind": "sign_mismatch",
            "plain_label": "Profit vs Loss Sign Conflict",
            "tooltip": "One source shows a profit and the other shows a loss; check standalone vs consolidated filings.",
            "reported_eps_a": eps_a,
            "reported_eps_b": eps_b,
            "expected_factor": round(cum_factor, 6),
            "observed_ratio": round(eps_a / eps_b, 6),
            "suspected_unadjusted": None,
            "explanation": f"{label_a} (₹{eps_a:.2f}) and {label_b} (₹{eps_b:.2f}) have opposite signs.",
        }

    ratio_ab = eps_a / eps_b  # > 0 since signs match
    if abs(cum_factor - 1.0) > 1e-9:
        if math.isclose(ratio_ab, cum_factor, rel_tol=max(rel_tol, 0.03)):
            return {
                "matched": False,
                "mismatch_kind": "split_bonus_unadjusted",
                "plain_label": f"Split / Bonus Not Applied by {label_a}",
                "tooltip": "One vendor still shows pre-split/pre-bonus EPS, making the stock look artificially cheaper or dearer.",
                "reported_eps_a": eps_a,
                "reported_eps_b": eps_b,
                "expected_factor": round(cum_factor, 6),
                "observed_ratio": round(ratio_ab, 6),
                "suspected_unadjusted": label_a,
                "adjusted_eps_a": round(eps_a / cum_factor, 4),
                "adjusted_eps_b": round(eps_b, 4),
                "explanation": (
                    f"{label_a} (₹{eps_a:.2f}) is {ratio_ab:.2f}x {label_b} (₹{eps_b:.2f}), matching the "
                    f"{cum_factor:g}x corporate action factor. Adjusting {label_a} yields ₹{eps_a / cum_factor:.2f}."
                ),
            }
        inv_ratio = eps_b / eps_a
        if math.isclose(inv_ratio, cum_factor, rel_tol=max(rel_tol, 0.03)):
            return {
                "matched": False,
                "mismatch_kind": "split_bonus_unadjusted",
                "plain_label": f"Split / Bonus Not Applied by {label_b}",
                "tooltip": "One vendor still shows pre-split/pre-bonus EPS, making the stock look artificially cheaper or dearer.",
                "reported_eps_a": eps_a,
                "reported_eps_b": eps_b,
                "expected_factor": round(cum_factor, 6),
                "observed_ratio": round(inv_ratio, 6),
                "suspected_unadjusted": label_b,
                "adjusted_eps_a": round(eps_a, 4),
                "adjusted_eps_b": round(eps_b / cum_factor, 4),
                "explanation": (
                    f"{label_b} (₹{eps_b:.2f}) is {inv_ratio:.2f}x {label_a} (₹{eps_a:.2f}), matching the "
                    f"{cum_factor:g}x corporate action factor. Adjusting {label_b} yields ₹{eps_b / cum_factor:.2f}."
                ),
            }

        # Check whether ratio matches a single action out of multiple (e.g., split applied but bonus missed).
        for single_f, desc in _subset_factors(matched_actions):
            if math.isclose(ratio_ab, single_f, rel_tol=max(rel_tol, 0.03)):
                return {
                    "matched": False,
                    "mismatch_kind": "partial_corporate_action",
                    "plain_label": f"Partial Split / Bonus Adjustment in {label_a}",
                    "tooltip": "One source appears to have applied only part of the recorded split/bonus history.",
                    "reported_eps_a": eps_a,
                    "reported_eps_b": eps_b,
                    "expected_factor": round(cum_factor, 6),
                    "observed_ratio": round(ratio_ab, 6),
                    "suspected_unadjusted": label_a,
                    "matched_partial_action": desc,
                    "explanation": (
                        f"{label_a} (₹{eps_a:.2f}) vs {label_b} (₹{eps_b:.2f}) shows ratio {ratio_ab:.2f}x, "
                        f"matching single action {desc} instead of cumulative {cum_factor:g}x."
                    ),
                }
            if math.isclose(inv_ratio, single_f, rel_tol=max(rel_tol, 0.03)):
                return {
                    "matched": False,
                    "mismatch_kind": "partial_corporate_action",
                    "plain_label": f"Partial Split / Bonus Adjustment in {label_b}",
                    "tooltip": "One source appears to have applied only part of the recorded split/bonus history.",
                    "reported_eps_a": eps_a,
                    "reported_eps_b": eps_b,
                    "expected_factor": round(cum_factor, 6),
                    "observed_ratio": round(inv_ratio, 6),
                    "suspected_unadjusted": label_b,
                    "matched_partial_action": desc,
                    "explanation": (
                        f"{label_b} (₹{eps_b:.2f}) vs {label_a} (₹{eps_a:.2f}) shows ratio {inv_ratio:.2f}x, "
                        f"matching single action {desc} instead of cumulative {cum_factor:g}x."
                    ),
                }

    return {
        "matched": False,
        "mismatch_kind": "other_discrepancy",
        "plain_label": "Unexplained Profit-Per-Share Gap",
        "tooltip": "EPS gap does not match any recorded split/bonus factor; check TTM period, standalone vs consolidated, or exceptional items.",
        "reported_eps_a": eps_a,
        "reported_eps_b": eps_b,
        "expected_factor": round(cum_factor, 6),
        "observed_ratio": round(max(ratio_ab, 1.0 / ratio_ab), 6),
        "suspected_unadjusted": None,
        "explanation": (
            f"{label_a} (₹{eps_a:.2f}) and {label_b} (₹{eps_b:.2f}) differ by "
            f"{max(ratio_ab, 1.0 / ratio_ab):.2f}x, which does not match expected action factor {cum_factor:g}x."
        ),
    }
