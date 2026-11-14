"""Platform-level data governance primitives.

This module is deliberately separate from ``factor_lab.alpha``: every
consumer (FactorLab, backtest, research, portfolio, trading) uses the same
catalog/contract/snapshot/quality/lineage semantics.

Production deployments back these schemas with the platform catalog tables.
For deterministic tests and contract-as-code review, the same schemas can be
loaded from a governance root containing JSON/YAML artifacts:

    <root>/contracts/<contract_id>.json
    <root>/snapshots/<snapshot_id>.json
    <root>/universes/<universe_policy_id>.json
    <root>/quality/<quality_run_id>.json
    <root>/lineage/<lineage_id>.json

JSON files are *contract evidence*, never a replacement for the runtime
database catalog.  The database remains the control plane.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

CATALOG_SCHEMA = "factor_lab.alpha.data_catalog.v1"
CONTRACT_SCHEMA = "factor_lab.alpha.data_contract.v1"
SNAPSHOT_SCHEMA = "factor_lab.alpha.data_snapshot.v1"
QUALITY_SCHEMA = "factor_lab.alpha.data_quality.v1"
LINEAGE_SCHEMA = "factor_lab.alpha.data_lineage.v1"
ACCESS_SCHEMA = "factor_lab.alpha.data_access.v1"
INCIDENT_SCHEMA = "factor_lab.alpha.data_incident.v1"

DEFAULT_ROOT = Path(os.environ.get("FACTORPICKLE_GOVERNANCE_ROOT", Path.cwd() / "data_governance"))


class GovernanceError(ValueError):
    """Raised when a governance artifact is structurally invalid or missing."""


def _read(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - absent/corrupt governance files are reported as missing
        return None
    return payload if isinstance(payload, dict) else None


def _require(payload: dict[str, Any], keys: tuple[str, ...], *, label: str) -> list[str]:
    return [f"{label}: missing {key}" for key in keys if payload.get(key) in (None, "", [], {})]


def validate_contract(payload: dict[str, Any]) -> list[str]:
    """Validate a field/table contract document."""
    issues = _require(payload, ("schema", "contract_id", "asset_id", "version", "status", "fields"), label="contract")
    if payload.get("schema") != CONTRACT_SCHEMA:
        issues.append("contract: invalid schema")
    fields = payload.get("fields") or {}
    if not isinstance(fields, dict) or not fields:
        issues.append("contract: fields must be a non-empty mapping")
    for name, spec in (fields.items() if isinstance(fields, dict) else []):
        if not isinstance(spec, dict):
            issues.append(f"contract: field {name} must be an object")
            continue
        for key in ("type", "pit", "source"):
            if not spec.get(key):
                issues.append(f"contract: field {name} missing {key}")
    return issues


def validate_snapshot(payload: dict[str, Any]) -> list[str]:
    issues = _require(payload, ("schema", "snapshot_id", "dataset", "hash", "contract_ids", "universe_policy_id", "window"), label="snapshot")
    if payload.get("schema") != SNAPSHOT_SCHEMA:
        issues.append("snapshot: invalid schema")
    if not isinstance(payload.get("contract_ids"), list) or not payload.get("contract_ids"):
        issues.append("snapshot: contract_ids must be a non-empty list")
    return issues


def validate_quality(payload: dict[str, Any]) -> list[str]:
    issues = _require(payload, ("schema", "run_id", "snapshot_id", "status", "metrics"), label="quality")
    if payload.get("schema") != QUALITY_SCHEMA:
        issues.append("quality: invalid schema")
    if str(payload.get("status") or "").lower() not in {"pass", "warn", "fail"}:
        issues.append("quality: status must be pass/warn/fail")
    return issues


def validate_lineage(payload: dict[str, Any]) -> list[str]:
    issues = _require(payload, ("schema", "lineage_id", "edges"), label="lineage")
    if payload.get("schema") != LINEAGE_SCHEMA:
        issues.append("lineage: invalid schema")
    if not isinstance(payload.get("edges"), list) or not payload.get("edges"):
        issues.append("lineage: edges must be a non-empty list")
    return issues


def validate_governance_bundle(bundle: dict[str, Any], *, root: str | Path | None = None) -> dict[str, Any]:
    """Validate the governance references attached to one experiment/campaign.

    ``bundle`` is the small campaign-side artifact:

        {
          "contract_ids": [...],
          "snapshot_id": "...",
          "universe_policy_id": "...",
          "quality_run_id": "...",
          "lineage_id": "..."
        }

    The actual documents live in the platform governance root.  The function
    returns a deterministic pass/fail report; it never generates data.
    """
    root = Path(root) if root is not None else DEFAULT_ROOT
    issues: list[str] = []
    for key in ("contract_ids", "snapshot_id", "universe_policy_id", "quality_run_id", "lineage_id"):
        if not bundle.get(key):
            issues.append(f"bundle: missing {key}")
    contract_ids = bundle.get("contract_ids") or []
    if not isinstance(contract_ids, list) or not contract_ids:
        issues.append("bundle: contract_ids must be a non-empty list")
    for contract_id in contract_ids:
        payload = _read(root / "contracts" / f"{contract_id}.json")
        if payload is None:
            issues.append(f"contract not found: {contract_id}")
        else:
            issues.extend(validate_contract(payload))
    snapshot = _read(root / "snapshots" / f"{bundle.get('snapshot_id')}.json")
    if snapshot is None:
        issues.append(f"snapshot not found: {bundle.get('snapshot_id')}")
    else:
        issues.extend(validate_snapshot(snapshot))
    universe = _read(root / "universes" / f"{bundle.get('universe_policy_id')}.json")
    if universe is None:
        issues.append(f"universe policy not found: {bundle.get('universe_policy_id')}")
    quality = _read(root / "quality" / f"{bundle.get('quality_run_id')}.json")
    if quality is None:
        issues.append(f"quality run not found: {bundle.get('quality_run_id')}")
    else:
        issues.extend(validate_quality(quality))
        if str(quality.get("status") or "").lower() == "fail":
            issues.append("quality status is fail")
    lineage = _read(root / "lineage" / f"{bundle.get('lineage_id')}.json")
    if lineage is None:
        issues.append(f"lineage not found: {bundle.get('lineage_id')}")
    else:
        issues.extend(validate_lineage(lineage))
    return {
        "schema": "factor_lab.alpha.data_governance_report.v1",
        "ok": not issues,
        "issues": issues,
        "root": str(root),
        "bundle": dict(bundle),
        "status": "pass" if not issues else "fail",
    }


def catalog_entry(*, asset_id: str, name: str, category: str, source: str, source_table: str | None = None,
                  source_column: str | None = None, pit: str = "unknown", unit: str | None = None,
                  owner: str | None = None, domain: str | None = None, quality_tier: str | None = None,
                  access_class: str | None = None) -> dict[str, Any]:
    """Build a catalog row matching ``basic_data_catalog`` plus governance metadata."""
    return {
        "schema": CATALOG_SCHEMA,
        "asset_id": asset_id,
        "name": name,
        "category": category,
        "source": source,
        "source_table": source_table,
        "source_column": source_column,
        "pit": pit,
        "unit": unit,
        "owner": owner,
        "domain": domain,
        "quality_tier": quality_tier,
        "access_class": access_class,
        "status": "active",
    }
