"""Persistence helpers for the program/experiment protocol."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from factor_lab.alpha.campaign import default_campaign_root
from factor_lab.alpha.program_schema import validate_artifact
from factor_lab.core import config
from factor_lab.core.store import write_json_atomic


class ProgramStoreError(ValueError):
    """Raised for malformed or missing program artifacts."""


def program_root() -> Path:
    path = config.LAB_ROOT / "alpha" / "programs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def program_dir(program_id: str) -> Path:
    safe = str(program_id or "").strip()
    if not safe or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in safe):
        raise ProgramStoreError(f"invalid program_id: {program_id!r}")
    return program_root() / safe


def campaign_team_dir(campaign_id: str) -> Path:
    path = default_campaign_root() / str(campaign_id).strip() / "team"
    return path


def new_program_id(prefix: str = "PROG") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def new_experiment_id(prefix: str = "EXP") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def _read(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return payload if isinstance(payload, dict) else None


def save_program_charter(payload: dict[str, Any], *, root: str | Path | None = None) -> Path:
    program_id = str(payload.get("program_id") or "").strip()
    if not program_id:
        raise ProgramStoreError("program_id is required")
    issues = validate_artifact("program_charter", payload)
    if issues:
        raise ProgramStoreError("invalid program_charter: " + "; ".join(issues))
    base = Path(root) if root is not None else program_root()
    directory = base / program_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "program_charter.json"
    write_json_atomic(path, payload)
    return path


def load_program_charter(program_id: str, *, root: str | Path | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else program_root()
    path = base / str(program_id) / "program_charter.json"
    payload = _read(path)
    if payload is None:
        raise ProgramStoreError(f"program charter not found: {path}")
    issues = validate_artifact("program_charter", payload)
    if issues:
        raise ProgramStoreError("invalid program_charter: " + "; ".join(issues))
    return payload


def save_program_state(program_id: str, payload: dict[str, Any], *, root: str | Path | None = None) -> Path:
    base = Path(root) if root is not None else program_root()
    directory = base / str(program_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "state.json"
    write_json_atomic(path, {"schema": "factor_lab.alpha.program_state.v1", "program_id": program_id, **payload})
    return path


def load_program_state(program_id: str, *, root: str | Path | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else program_root()
    path = base / str(program_id) / "state.json"
    payload = _read(path)
    return payload or {
        "schema": "factor_lab.alpha.program_state.v1",
        "program_id": program_id,
        "experiments": [],
        "posterior": None,
        "calibration": None,
    }


def write_campaign_artifact(campaign_id: str, kind: str, payload: dict[str, Any]) -> Path:
    issues = validate_artifact(kind, payload)
    if issues:
        raise ProgramStoreError(f"invalid {kind}: " + "; ".join(issues))
    directory = campaign_team_dir(campaign_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{kind}.json"
    write_json_atomic(path, payload)
    return path


def read_campaign_artifact(campaign_id: str, kind: str) -> dict[str, Any] | None:
    return _read(campaign_team_dir(campaign_id) / f"{kind}.json")


def require_campaign_artifact(campaign_id: str, kind: str) -> dict[str, Any]:
    payload = read_campaign_artifact(campaign_id, kind)
    if payload is None:
        raise ProgramStoreError(f"missing {kind}: {campaign_team_dir(campaign_id) / f'{kind}.json'}")
    return payload


def list_program_experiments(program_id: str, *, root: str | Path | None = None) -> list[dict[str, Any]]:
    base = Path(root) if root is not None else program_root()
    directory = base / str(program_id) / "experiments"
    if not directory.exists():
        return []
    rows = []
    for path in sorted(directory.glob("*.json")):
        payload = _read(path)
        if isinstance(payload, dict):
            rows.append(payload)
    return rows


def list_programs(*, root: str | Path | None = None) -> list[dict[str, Any]]:
    base = Path(root) if root is not None else program_root()
    rows = []
    for path in sorted(base.glob("*/program_charter.json")):
        payload = _read(path)
        if isinstance(payload, dict):
            rows.append(payload)
    return rows
