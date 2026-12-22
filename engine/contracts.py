"""Typed inter-agent contracts, provenance tags, and hard guardrail enforcement.

Pure standard library (zero external dependencies). Enforces ATLAS-AI decision invariants
in code instead of relying on prompts alone.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from math import isfinite
from typing import Any

ACTIONS = frozenset(
    {"BUY", "ACCUMULATE", "HOLD", "REDUCE", "SELL", "AVOID", "WATCHLIST", "WAIT FOR DATA"}
)
PROVENANCE_TAGS = frozenset(
    {"code_computed", "filing_verified", "public_delayed", "broker_verified", "llm_synthesized"}
)


def _check_confidence(val: Any) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not isfinite(val):
        raise ValueError("confidence must be a finite number in [0, 1]")
    if not 0.0 <= float(val) <= 1.0:
        raise ValueError("confidence must be between 0.0 and 1.0")
    return float(val)


@dataclass(frozen=True)
class SentinelReport:
    """Structured output contract for SENTINEL independent risk analyst."""

    as_of: str
    threats: list[dict[str, Any]]
    exposure: dict[str, Any]
    vetoes: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    confidence: float = 0.0
    mitigations: list[str] = field(default_factory=list)
    forensic_flags: list[str] = field(default_factory=list)
    provenance: str = "code_computed"

    def validate(self) -> SentinelReport:
        if not self.as_of or not isinstance(self.as_of, str):
            raise ValueError("SentinelReport.as_of required")
        if len(self.threats) > 5:
            raise ValueError("SentinelReport.threats must contain at most 5 ranked items")
        _check_confidence(self.confidence)
        if self.provenance not in PROVENANCE_TAGS:
            raise ValueError(f"Unknown provenance tag: {self.provenance}")
        return self

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


@dataclass(frozen=True)
class OracleReport:
    """Structured output contract for ORACLE market intelligence analyst."""

    as_of: str
    events: list[dict[str, Any]] = field(default_factory=list)
    peer_stats: dict[str, Any] | None = None
    levels_20: dict[str, Any] | None = None
    stale_flags: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    confidence: float = 0.0
    valuation_models: dict[str, Any] | None = None
    provenance: str = "public_delayed"

    def validate(self) -> OracleReport:
        if not self.as_of or not isinstance(self.as_of, str):
            raise ValueError("OracleReport.as_of required")
        _check_confidence(self.confidence)
        if self.provenance not in PROVENANCE_TAGS:
            raise ValueError(f"Unknown provenance tag: {self.provenance}")
        return self

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


@dataclass(frozen=True)
class AtlasDecision:
    """Final synthesized decision contract signed by ATLAS."""

    symbol: str
    action: str
    confidence: float
    rationale: str
    bull_case: str = ""
    bear_case: str = ""
    disagreements: list[dict[str, Any]] = field(default_factory=list)
    invalidation: str = ""
    review_date: str = ""
    gate_overrides: list[str] = field(default_factory=list)
    provenance_summary: dict[str, str] = field(default_factory=dict)

    def validate(self) -> AtlasDecision:
        if not self.symbol or not isinstance(self.symbol, str):
            raise ValueError("AtlasDecision.symbol required")
        if self.action not in ACTIONS:
            raise ValueError(f"Invalid action: {self.action}")
        _check_confidence(self.confidence)
        return self

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


def enforce_gates(
    decision: AtlasDecision,
    sentinel: SentinelReport,
    oracle: OracleReport,
    *,
    protected_symbols: set[str] | frozenset[str] = frozenset(),
) -> AtlasDecision:
    """Enforce non-negotiable ATLAS-AI safety gates in deterministic code.

    1. Stale critical data -> downgrade to 'WAIT FOR DATA'.
    2. Critical veto -> block 'BUY' and 'ACCUMULATE' (downgrade to 'AVOID' or 'WATCHLIST').
    3. Protected holding -> block 'SELL' and 'REDUCE' (override to 'HOLD').
    """
    sentinel.validate()
    oracle.validate()
    decision.validate()

    action = decision.action
    overrides = list(decision.gate_overrides)
    bare_sym = decision.symbol.split(":")[-1].upper()
    protected_norm = {s.split(":")[-1].upper() for s in protected_symbols}

    if oracle.stale_flags and action != "WAIT FOR DATA":
        overrides.append(f"stale_data:{','.join(oracle.stale_flags)} -> WAIT FOR DATA")
        action = "WAIT FOR DATA"
    if sentinel.vetoes and action in {"BUY", "ACCUMULATE"}:
        overrides.append(f"critical_veto:{','.join(sentinel.vetoes)} -> AVOID")
        action = "AVOID"
    if bare_sym in protected_norm and action in {"SELL", "REDUCE"}:
        overrides.append(f"protected_holding:{decision.symbol} -> HOLD")
        action = "HOLD"

    return AtlasDecision(
        symbol=decision.symbol,
        action=action,
        confidence=decision.confidence,
        rationale=decision.rationale,
        bull_case=decision.bull_case,
        bear_case=decision.bear_case,
        disagreements=list(decision.disagreements),
        invalidation=decision.invalidation,
        review_date=decision.review_date,
        gate_overrides=overrides,
        provenance_summary=dict(decision.provenance_summary),
    )
