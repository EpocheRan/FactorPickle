"""Schemas for the program-level research protocol (alpha-program).

The program protocol separates five decisions:

- feasibility: can this experiment answer the question?
- identification: is the effect distinguishable from competing stories?
- inference: what does the evidence support after selection?
- representation: does the measurement actually test the mechanism?
- portfolio: is the result deployable at portfolio level?

This module is deliberately dependency-free so the same validators can be
used by campaign audit, preflight, CLI, and tests.
"""

from __future__ import annotations

from typing import Any

PROGRAM_SCHEMA = "factor_lab.alpha.program.v1"
EXPERIMENT_SCHEMA = "factor_lab.alpha.experiment.v1"
FEASIBILITY_SCHEMA = "factor_lab.alpha.feasibility.v1"
DECISION_RULE_SCHEMA = "factor_lab.alpha.decision_rule.v1"
INFERENCE_PLAN_SCHEMA = "factor_lab.alpha.inference_plan.v1"
IDENTIFICATION_PLAN_SCHEMA = "factor_lab.alpha.identification_plan.v1"
REPLICATION_SCHEMA = "factor_lab.alpha.replication.v1"
REPRESENTATION_SCHEMA = "factor_lab.alpha.representation_plan.v1"
PORTFOLIO_SCHEMA = "factor_lab.alpha.portfolio_mandate.v1"
EVIDENCE_SCHEMA = "factor_lab.alpha.evidence_card.v1"
CALIBRATION_SCHEMA = "factor_lab.alpha.calibration.v1"
DATA_GOVERNANCE_SCHEMA = "factor_lab.alpha.data_governance_report.v1"
PORTFOLIO_RULE_SCHEMA = "factor_lab.alpha.portfolio_rule.v1"
EXECUTION_MANIFEST_SCHEMA = "factor_lab.alpha.execution_manifest.v1"

VALID_DECISIONS = {"promote", "kill", "grey", "insufficient_evidence", "infeasible"}
VALID_IDENTIFICATION = {"clean", "confounded", "untested", "not_identifiable"}
VALID_TRACKS = {"discovery", "deployment"}

REQUIRED_ARTIFACTS = {
    "discovery": (
        "experiment_card.json",
        "feasibility.json",
        "decision_rule.json",
        "inference_plan.json",
        "identification_plan.json",
        "replication.json",
        "representation_plan.json",
        "portfolio_rule.json",
        "execution_manifest.json",
        "data_governance.json",
        "evidence_card.json",
        "calibration.json",
    ),
    "deployment": (
        "experiment_card.json",
        "feasibility.json",
        "decision_rule.json",
        "inference_plan.json",
        "identification_plan.json",
        "replication.json",
        "representation_plan.json",
        "portfolio_mandate.json",
        "portfolio_rule.json",
        "execution_manifest.json",
        "data_governance.json",
        "evidence_card.json",
        "calibration.json",
    ),
}


def _missing(payload: dict[str, Any], keys: tuple[str, ...]) -> list[str]:
    return [f"missing {key}" for key in keys if payload.get(key) in (None, "", [], {})]


def _require_schema(payload: dict[str, Any], schema: str) -> list[str]:
    if payload.get("schema") != schema:
        return [f"schema must be {schema}"]
    return []


def _require_hypotheses(payload: dict[str, Any], minimum: int = 2) -> list[str]:
    hypotheses = payload.get("competing_hypotheses")
    if not isinstance(hypotheses, list) or len(hypotheses) < minimum:
        return [f"competing_hypotheses must contain at least {minimum} hypotheses"]
    issues: list[str] = []
    seen: set[str] = set()
    for index, hypothesis in enumerate(hypotheses):
        if not isinstance(hypothesis, dict):
            issues.append(f"competing_hypotheses[{index}] must be an object")
            continue
        for key in ("id", "claim", "prediction", "test"):
            if not hypothesis.get(key):
                issues.append(f"competing_hypotheses[{index}] missing {key}")
        identifier = str(hypothesis.get("id") or "")
        if identifier:
            if identifier in seen:
                issues.append(f"duplicate hypothesis id: {identifier}")
            seen.add(identifier)
    if len(seen) < minimum:
        issues.append("competing hypotheses must have distinct ids")
    return issues


def validate_program_charter(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, PROGRAM_SCHEMA)
    issues += _missing(payload, ("program_id", "question", "mechanism", "identification", "expected_effect", "power", "portfolio_rule", "stop_rule"))
    issues += _require_hypotheses(payload)
    implications = payload.get("implications")
    if not isinstance(implications, list) or len(implications) < 3:
        issues.append("implications must contain at least 3 testable implications")
    identification = payload.get("identification")
    if not isinstance(identification, dict) or not identification.get("strategy"):
        issues.append("identification.strategy is required")
    if isinstance(identification, dict) and not (identification.get("placebo") or identification.get("placebos")):
        issues.append("identification must define at least one placebo")
    power = payload.get("power")
    if isinstance(power, dict):
        for key in ("n_periods", "n_eff", "mde"):
            if power.get(key) is None:
                issues.append(f"power.{key} is required")
    expected = payload.get("expected_effect")
    if isinstance(expected, dict):
        if not expected.get("metric"):
            issues.append("expected_effect.metric is required")
        if expected.get("value") is None:
            issues.append("expected_effect.value is required")
    return issues


def validate_experiment_card(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, EXPERIMENT_SCHEMA)
    issues += _missing(payload, ("experiment_id", "program_id", "implication", "hypothesis_ids", "sample", "rival_tests", "placebo", "data_governance"))
    if not isinstance(payload.get("hypothesis_ids"), list) or len(payload.get("hypothesis_ids") or []) < 2:
        issues.append("hypothesis_ids must reference at least two competing hypotheses")
    rivals = payload.get("rival_tests")
    if not isinstance(rivals, list) or not rivals:
        issues.append("rival_tests must be a non-empty pre-registered list")
    placebo = payload.get("placebo")
    if not placebo:
        issues.append("placebo is required")
    governance = payload.get("data_governance")
    if not isinstance(governance, dict):
        issues.append("data_governance bundle is required")
    else:
        for key in ("contract_ids", "snapshot_id", "universe_policy_id", "quality_run_id", "lineage_id"):
            if not governance.get(key):
                issues.append(f"data_governance.{key} is required")
    return issues


def validate_feasibility(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, FEASIBILITY_SCHEMA)
    issues += _missing(payload, ("experiment_id", "mde", "rope", "n_periods", "n_eff", "status", "decision"))
    status = str(payload.get("status") or "").lower()
    if status not in {"pass", "grey", "fail"}:
        issues.append("feasibility.status must be pass/grey/fail")
    if payload.get("mde") is not None and payload.get("rope") is not None:
        if float(payload["mde"]) > float(payload["rope"]) and status != "fail":
            issues.append("feasibility: MDE > ROPE must be fail")
    return issues


def validate_decision_rule(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, DECISION_RULE_SCHEMA)
    rules = payload.get("rules")
    if not isinstance(rules, dict):
        return issues + ["rules must be an object"]
    for decision in ("promote", "kill", "grey"):
        if not isinstance(rules.get(decision), dict):
            issues.append(f"rules.{decision} must be an object")
    if not rules.get("grey", {}).get("budget"):
        issues.append("rules.grey.budget is required")
    if not rules.get("stop_rule") and not payload.get("stop_rule"):
        issues.append("stop_rule is required")
    return issues


def validate_inference_plan(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, INFERENCE_PLAN_SCHEMA)
    issues += _missing(payload, ("experiment_id", "primary_statistic", "ci_method", "n_boot", "mde", "rope", "decision_rule"))
    if not isinstance(payload.get("diagnostics"), list) or not payload.get("diagnostics"):
        issues.append("diagnostics must include DSR/PBO/posterior/MDE entries")
    return issues


def validate_identification_plan(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, IDENTIFICATION_PLAN_SCHEMA)
    issues += _missing(payload, ("experiment_id", "strategy", "strongest_rival", "placebo", "hidden_replication"))
    if not isinstance(payload.get("rivals"), list) or not payload.get("rivals"):
        issues.append("rivals must be a non-empty pre-registered list")
    if payload.get("strategy") == "none" and not payload.get("not_identifiable_reason"):
        issues.append("strategy=none requires not_identifiable_reason")
    return issues


def validate_replication(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, REPLICATION_SCHEMA)
    issues += _missing(payload, ("experiment_id", "partition", "status", "results", "sign_consistency"))
    if str(payload.get("status") or "").lower() not in {"pass", "warn", "fail", "untested"}:
        issues.append("replication.status must be pass/warn/fail/untested")
    if not isinstance(payload.get("results"), list) or not payload.get("results"):
        issues.append("replication.results must be non-empty")
    return issues


def validate_representation_plan(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, REPRESENTATION_SCHEMA)
    issues += _missing(payload, ("experiment_id", "inputs", "transforms", "cv", "baseline", "distill", "pit"))
    if not isinstance(payload.get("pit"), dict):
        issues.append("pit must be an object")
    elif not payload["pit"].get("policy") and not payload["pit"].get("semantics"):
        issues.append("pit.policy or pit.semantics is required")
    return issues


def validate_portfolio_mandate(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, PORTFOLIO_SCHEMA)
    issues += _missing(payload, ("experiment_id", "construction", "risk_model", "turnover_cap", "capacity", "benchmark", "evidence"))
    if isinstance(payload.get("evidence"), dict):
        if payload["evidence"].get("dsr") is None:
            issues.append("portfolio evidence.dsr is required")
        if payload["evidence"].get("pbo") is None:
            issues.append("portfolio evidence.pbo is required")
    return issues


def validate_evidence_card(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, EVIDENCE_SCHEMA)
    issues += _missing(payload, ("program_id", "experiment_id", "metrics", "interval", "dsr", "pbo", "posterior", "identification", "data_governance", "decision"))
    decision = str(payload.get("decision") or "")
    if decision not in VALID_DECISIONS:
        issues.append(f"decision must be one of {sorted(VALID_DECISIONS)}")
    identification = payload.get("identification")
    if isinstance(identification, dict) and str(identification.get("status")) not in VALID_IDENTIFICATION:
        issues.append(f"identification.status must be one of {sorted(VALID_IDENTIFICATION)}")
    if isinstance(payload.get("interval"), dict):
        interval = payload["interval"]
        if interval.get("lower") is None or interval.get("upper") is None:
            issues.append("interval.lower/upper are required")
    return issues


def validate_calibration(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, CALIBRATION_SCHEMA)
    issues += _missing(payload, ("run_id", "predicted", "realized", "false_rejection", "false_discovery", "status"))
    if str(payload.get("status") or "").lower() not in {"pass", "warn", "fail", "untested"}:
        issues.append("calibration.status must be pass/warn/fail/untested")
    return issues


def validate_data_governance(payload: dict[str, Any]) -> list[str]:
    if payload.get("schema") != DATA_GOVERNANCE_SCHEMA and payload.get("schema") != "factor_lab.alpha.data_governance_report.v1":
        return ["invalid data governance schema"]
    issues = []
    if not payload.get("ok"):
        issues.append("data governance report is not ok")
    if not payload.get("bundle"):
        issues.append("data governance bundle is required")
    return issues


VALIDATORS = {
    "program_charter": validate_program_charter,
    "experiment_card": validate_experiment_card,
    "feasibility": validate_feasibility,
    "decision_rule": validate_decision_rule,
    "inference_plan": validate_inference_plan,
    "identification_plan": validate_identification_plan,
    "replication": validate_replication,
    "representation_plan": validate_representation_plan,
    "portfolio_mandate": validate_portfolio_mandate,
    "evidence_card": validate_evidence_card,
    "calibration": validate_calibration,
    "data_governance": validate_data_governance,
}


def validate_artifact(kind: str, payload: dict[str, Any]) -> list[str]:
    if kind not in VALIDATORS:
        return [f"unknown program artifact: {kind}"]
    if not isinstance(payload, dict):
        return ["artifact must be an object"]
    return VALIDATORS[kind](payload)


def validate_portfolio_rule(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, PORTFOLIO_RULE_SCHEMA)
    issues += _missing(payload, ("experiment_id", "construction", "turnover_cap", "benchmark"))
    buffer = payload.get("buffer")
    if not isinstance(buffer, dict):
        issues.append("buffer is required")
    else:
        for key in ("enter_top_pct", "retain_top_pct"):
            if buffer.get(key) is None:
                issues.append(f"buffer.{key} is required")
        if buffer.get("retain_top_pct") is not None and buffer.get("enter_top_pct") is not None:
            if float(buffer["retain_top_pct"]) < float(buffer["enter_top_pct"]):
                issues.append("buffer.retain_top_pct must be >= enter_top_pct")
    if payload.get("turnover_cap") is None or float(payload.get("turnover_cap") or 0) <= 0:
        issues.append("turnover_cap must be positive")
    return issues


def validate_execution_manifest(payload: dict[str, Any]) -> list[str]:
    issues = _require_schema(payload, EXECUTION_MANIFEST_SCHEMA)
    issues += _missing(payload, ("campaign_id", "experiment_id", "pre_registration_hash", "turnover", "turnover_cap", "rival_results", "regime_splits", "neutralization", "behavior"))
    if payload.get("turnover") is not None and payload.get("turnover_cap") is not None:
        if float(payload["turnover"]) > float(payload["turnover_cap"]) + 1e-12:
            issues.append("realized turnover exceeds turnover_cap")
    if not isinstance(payload.get("rival_results"), list) or not payload.get("rival_results"):
        issues.append("rival_results must be non-empty")
    if not isinstance(payload.get("regime_splits"), list) or not payload.get("regime_splits"):
        issues.append("regime_splits must be non-empty")
    return issues


VALIDATORS["portfolio_rule"] = validate_portfolio_rule
VALIDATORS["execution_manifest"] = validate_execution_manifest
