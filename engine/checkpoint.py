"""Resumable JSON step checkpoints for multi-agent ATLAS runs.

Saves compact intermediate outputs (snapshot metadata, ORACLE review, SENTINEL
review, debate synthesis, decision) under a local gitignored directory (`data/checkpoints/`
by default) so interrupted runs can resume without repeating completed work.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_CHECKPOINT_DIR = Path("data/checkpoints")
_SAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")


def _sanitize(run_id: str) -> str:
    cleaned = _SAFE_ID.sub("_", run_id.strip()).strip("._")
    if not cleaned:
        raise ValueError("run_id must contain alphanumeric characters")
    return cleaned[:96]


class RunCheckpoint:
    """Atomic JSON checkpoint store for a single ATLAS analysis run."""

    def __init__(self, run_id: str, base_dir: str | Path = DEFAULT_CHECKPOINT_DIR) -> None:
        self.run_id = _sanitize(run_id)
        self.base_dir = Path(base_dir)
        self.path = self.base_dir / f"{self.run_id}.json"
        self.state: dict[str, Any] = {
            "run_id": self.run_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "steps": {},
        }
        if self.path.exists():
            self.load()

    def load(self) -> dict[str, Any]:
        self.state = json.loads(self.path.read_text(encoding="utf-8"))
        return self.state

    def save_step(self, step_name: str, payload: dict[str, Any]) -> Path:
        if not step_name or not isinstance(step_name, str):
            raise ValueError("step_name must be a non-empty string")
        now = datetime.now(timezone.utc).isoformat()
        self.state["updated_at"] = now
        self.state.setdefault("steps", {})[step_name] = {
            "completed_at": now,
            "data": payload,
        }
        self.base_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, default=str), encoding="utf-8")
        tmp.replace(self.path)
        return self.path

    def has_step(self, step_name: str) -> bool:
        return step_name in self.state.get("steps", {})

    def get_step(self, step_name: str, default: Any = None) -> Any:
        entry = self.state.get("steps", {}).get(step_name)
        return entry["data"] if isinstance(entry, dict) and "data" in entry else default

    def completed_steps(self) -> list[str]:
        return list(self.state.get("steps", {}).keys())

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()
        self.state["steps"] = {}
        self.state["updated_at"] = datetime.now(timezone.utc).isoformat()
