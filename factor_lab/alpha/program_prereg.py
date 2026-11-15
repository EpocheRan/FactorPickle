"""Immutable pre-registration binding for alpha-program campaigns."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from factor_lab.alpha.prereg import validate_pre_registration
from factor_lab.alpha.program_schema import (
    DECISION_RULE_SCHEMA,
    EXPERIMENT_SCHEMA,
    IDENTIFICATION_PLAN_SCHEMA,
    INFERENCE_PLAN_SCHEMA,
    PROGRAM_SCHEMA,
    REPRESENTATION_SCHEMA,
    validate_artifact,
)
from factor_lab.alpha.program_store import campaign_team_dir, write_campaign_artifact
from factor_lab.core import config

FROZEN_SCHEMA = "factor_lab.alpha.program_preregistration.v1"
FROZEN_NAME = "pre_registration.frozen.json"


def _sha(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _artifact_hash(payload: dict[str, Any]) -> str:
    return _sha(payload)


def _prereg_payload(campaign_id: str, experiment: dict[str, Any], factor_package: dict[str, Any], portfolio_rule: dict[str, Any]) -> dict[str, Any]:
    expression = str(factor_package.get("expression") or "")
    family_id = str(factor_package.get("family") or "program-family")
    sample = experiment.get("sample") or {}
    kill = [
        "net-excess CI upper bound below ROPE",
        "identification confounded or not identifiable",
        "two consecutive hidden-partition replication failures",
    ]
    return {
        "schema": "factor_lab.alpha.pre_registration.v1",
        "campaign_id": campaign_id,
        "families": [
            {
                "family_id": family_id,
                "pre_registered": True,
                "candidates": [
                    {
                        "candidate_id": str(experiment.get("experiment_id") or "candidate"),
                        "expression": expression,
                        "expected_sign": "positive",
                        "kill_criteria": kill,
                    }
                ],
            }
        ],
        "evaluation": {
            "start": sample.get("window_start") or "2017-01-03",
            "end": sample.get("window_end") or "2025-10-31",
            "universe": sample.get("universe") or "pit_liquidity_1000",
            "horizon": sample.get("horizon") or 20,
            "cost": sample.get("fees") or "actual_a_share_fees",
        },
        "portfolio_rule": portfolio_rule,
    }


def freeze_program_preregistration(
    campaign_id: str,
    *,
    experiment_card: dict[str, Any],
    identification_plan: dict[str, Any],
    inference_plan: dict[str, Any],
    decision_rule: dict[str, Any],
    representation_plan: dict[str, Any],
    portfolio_rule: dict[str, Any],
    factor_package: dict[str, Any],
    program_charter: dict[str, Any] | None = None,
    rival_plan: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    artifacts = {
        "experiment_card": experiment_card,
        "identification_plan": identification_plan,
        "inference_plan": inference_plan,
        "decision_rule": decision_rule,
        "representation_plan": representation_plan,
        "portfolio_rule": portfolio_rule,
        "factor_package": factor_package,
    }
    if program_charter is not None:
        artifacts["program_charter"] = program_charter
    issues: list[str] = []
    for kind, payload in artifacts.items():
        if kind in {"factor_package", "program_charter"}:
            continue
        issues.extend(f"{kind}: {item}" for item in validate_artifact(kind, payload))
    experiment_id = str(experiment_card.get("experiment_id") or "")
    if not experiment_id:
        issues.append("experiment_id is required")
    if str(identification_plan.get("experiment_id") or "") != experiment_id:
        issues.append("identification_plan experiment_id mismatch")
    if str(inference_plan.get("experiment_id") or "") != experiment_id:
        issues.append("inference_plan experiment_id mismatch")
    if str(decision_rule.get("experiment_id") or "") != experiment_id:
        issues.append("decision_rule experiment_id mismatch")
    if str(representation_plan.get("experiment_id") or "") != experiment_id:
        issues.append("representation_plan experiment_id mismatch")
    if not rival_plan:
        issues.append("rival_plan is required")
    else:
        rival_names = {str(item.get("name") or "") for item in rival_plan}
        plan_names = {str(item) for item in identification_plan.get("rivals") or []}
        missing = sorted(plan_names - rival_names)
        if missing:
            issues.append(f"rival_plan missing pre-registered rivals: {missing}")
        for item in rival_plan:
            if not item.get("method"):
                issues.append(f"rival {item.get('name')} has no execution method")
    prereg_payload = _prereg_payload(campaign_id, experiment_card, factor_package, portfolio_rule)
    prereg_report = validate_pre_registration(prereg_payload, campaign_id=campaign_id, enforce_policy=False)
    if not prereg_report.get("ok"):
        issues.extend(f"prereg: {item}" for item in prereg_report.get("issues") or [])
    if issues:
        raise ValueError("invalid program pre-registration: " + "; ".join(issues))
    frozen = {
        "schema": FROZEN_SCHEMA,
        "campaign_id": campaign_id,
        "program_id": str(experiment_card.get("program_id") or ""),
        "experiment_id": experiment_id,
        "frozen_at": config.now_iso(),
        "artifacts": artifacts,
        "artifact_hashes": {name: _artifact_hash(payload) for name, payload in artifacts.items()},
        "rival_plan": list(rival_plan or []),
        "prereg_payload": prereg_payload,
        "prereg_report": prereg_report,
        "combined_hash": _artifact_hash(artifacts),
    }
    path = campaign_team_dir(campaign_id) / FROZEN_NAME
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing.get("combined_hash") != frozen["combined_hash"]:
            raise ValueError("pre-registration is already frozen with a different hash")
        return existing
    path.parent.mkdir(parents=True, exist_ok=True)
    from factor_lab.core.store import write_json_atomic

    write_json_atomic(path, frozen)
    return frozen


def load_program_preregistration(campaign_id: str) -> dict[str, Any] | None:
    path = campaign_team_dir(campaign_id) / FROZEN_NAME
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else None


def verify_program_preregistration(campaign_id: str, frozen: dict[str, Any]) -> dict[str, Any]:
    issues: list[str] = []
    if frozen.get("schema") != FROZEN_SCHEMA:
        issues.append("invalid frozen pre-registration schema")
    for name, expected in (frozen.get("artifact_hashes") or {}).items():
        payload = (frozen.get("artifacts") or {}).get(name)
        if payload is None:
            issues.append(f"missing frozen artifact: {name}")
            continue
        actual = _artifact_hash(payload)
        if actual != expected:
            issues.append(f"frozen artifact hash mismatch: {name}")
    path = campaign_team_dir(campaign_id) / FROZEN_NAME
    if not path.exists():
        issues.append("pre_registration.frozen.json is missing")
    return {"ok": not issues, "issues": issues, "combined_hash": frozen.get("combined_hash")}


def compare_executed_artifact(frozen: dict[str, Any], kind: str, actual: dict[str, Any]) -> list[str]:
    expected = (frozen.get("artifacts") or {}).get(kind)
    if expected is None:
        return [f"no frozen artifact for {kind}"]
    if _artifact_hash(expected) != _artifact_hash(actual):
        return [f"executed {kind} differs from frozen pre-registration"]
    return []
