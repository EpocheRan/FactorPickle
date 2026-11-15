"""Execute a frozen alpha-program plan without rewriting its pre-registration."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.program_prereg import compare_executed_artifact, load_program_preregistration, verify_program_preregistration
from factor_lab.alpha.program_schema import (
    CALIBRATION_SCHEMA,
    EXECUTION_MANIFEST_SCHEMA,
    validate_artifact,
)
from factor_lab.alpha.program_store import campaign_team_dir, write_campaign_artifact
from factor_lab.alpha.referees import (
    build_evidence_card,
    data_governance_referee,
    decide,
    feasibility_referee,
    identification_referee,
    inference_referee,
)
from factor_lab.alpha.program_replication import replication_referee_from_vault
from factor_lab.core.store import write_json_atomic


PLAN_FILES = {
    "experiment_card": "experiment_card.json",
    "identification_plan": "identification_plan.json",
    "inference_plan": "inference_plan.json",
    "decision_rule": "decision_rule.json",
    "representation_plan": "representation_plan.json",
    "portfolio_rule": "portfolio_rule.json",
}


def _write_plan(campaign_id: str, frozen: dict[str, Any]) -> None:
    for kind, filename in PLAN_FILES.items():
        payload = (frozen.get("artifacts") or {}).get(kind)
        if payload is None:
            raise ValueError(f"frozen pre-registration missing {kind}")
        write_campaign_artifact(campaign_id, kind, payload)


def _normalize_rivals(rival_plan: list[dict[str, Any]], rival_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_name = {str(row.get("name")): dict(row) for row in rival_results}
    normalized = []
    for spec in rival_plan:
        name = str(spec.get("name") or "")
        if not name:
            raise ValueError("rival spec missing name")
        row = by_name.get(name)
        if row is None:
            raise ValueError(f"pre-registered rival not executed: {name}")
        method = str(spec.get("method") or "spanning")
        if method not in {"spanning", "double_sort"}:
            raise ValueError(f"unsupported rival method: {method}")
        if method == "double_sort" and not isinstance(row.get("terciles"), (list, dict)):
            raise ValueError(f"double-sort rival has no tercile results: {name}")
        t = row.get("t")
        residual = row.get("residual_alpha")
        if row.get("status") not in {"pass", "fail", "untested"}:
            if method == "double_sort":
                row["status"] = "pass" if row.get("sign_consistency") else "fail"
            elif t is not None:
                row["status"] = "fail" if abs(float(t)) >= 1.96 and (residual or 0) > 0 else "pass"
            else:
                row["status"] = "untested"
        row["method"] = method
        normalized.append(row)
    return normalized


def execute_frozen_experiment(
    campaign_id: str,
    *,
    period_returns: list[float],
    turnover: float,
    rival_plan: list[dict[str, Any]],
    rival_results: list[dict[str, Any]],
    regime_splits: list[dict[str, Any]],
    neutralization: dict[str, Any],
    behavior_hashes: dict[str, str],
    placebo_pvalue: float | None = None,
    hidden_slice_id: str | None = None,
    hidden_actor: str = "hidden-replication-referee",
    hidden_token: str | None = None,
    tracking_error_annualized: float = 0.10,
    expected_effect: float | None = None,
    n_trials: int = 1,
    horizon: int = 20,
    calibration: dict[str, Any] | None = None,
    track: str = "discovery",
    governance_bundle: dict[str, Any] | None = None,
    portfolio_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    frozen = load_program_preregistration(campaign_id)
    if frozen is None:
        raise ValueError(f"campaign has no frozen pre-registration: {campaign_id}")
    binding = verify_program_preregistration(campaign_id, frozen)
    if not binding.get("ok"):
        raise ValueError("frozen pre-registration invalid: " + "; ".join(binding.get("issues") or []))
    artifacts = frozen.get("artifacts") or {}
    experiment = artifacts["experiment_card"]
    identification_plan = artifacts["identification_plan"]
    inference_plan = artifacts["inference_plan"]
    decision_rule = artifacts["decision_rule"]
    representation_plan = artifacts["representation_plan"]
    portfolio_rule = artifacts["portfolio_rule"]
    experiment_id = str(experiment.get("experiment_id") or "")
    _write_plan(campaign_id, frozen)
    export_effect = float(expected_effect if expected_effect is not None else (frozen.get("prereg_payload") or {}).get("portfolio_rule", {}).get("expected_effect", 0.03))
    rope = float((decision_rule.get("rules") or {}).get("promote", {}).get("rope", inference_plan.get("rope", 0.02)))
    n_periods = len(period_returns)
    n_eff = int((experiment.get("sample") or {}).get("n_eff") or n_periods)
    feasibility = feasibility_referee(
        experiment_id=experiment_id,
        expected_effect=export_effect,
        rope=rope,
        n_periods=n_periods,
        n_eff=n_eff,
        tracking_error_annualized=tracking_error_annualized,
        horizon=horizon,
    )
    inference = inference_referee(period_returns, experiment_id=experiment_id, horizon=horizon, n_trials=n_trials, rope=rope)
    if hidden_slice_id:
        replication = replication_referee_from_vault(period_returns, experiment_id=experiment_id, hidden_slice_id=hidden_slice_id, actor=hidden_actor, token=hidden_token, horizon=horizon)
    else:
        replication = {"schema": "factor_lab.alpha.replication.v1", "experiment_id": experiment_id, "partition": "hidden", "status": "untested", "results": [{"partition": "hidden", "status": "untested"}], "sign_consistency": False}
    rivals = _normalize_rivals(rival_plan, rival_results)
    identification = identification_referee(experiment_id=experiment_id, plan=identification_plan, replication=replication, rival_results=rivals, placebo_pvalue=placebo_pvalue)
    gov_input = governance_bundle or experiment.get("data_governance") or {}
    governance = data_governance_referee(gov_input, root=str(gov_input.get("root") or "") or None)
    evidence = build_evidence_card(program_id=str(experiment.get("program_id") or ""), experiment_id=experiment_id, inference=inference, identification=identification, replication=replication, data_governance=governance, decision={"decision": "insufficient_evidence", "track": track}, portfolio=portfolio_evidence)
    decision = decide(evidence=evidence, decision_rule=decision_rule, track=track, grey_budget_remaining=2, feasibility=feasibility)
    if decision.get("decision") == "grey" and feasibility.get("status") == "fail":
        decision = {"decision": "infeasible", "reason": "MDE > ROPE; no promotion and no grey budget", "track": track}
    evidence["decision"] = decision["decision"]
    evidence["decision_reason"] = decision["reason"]
    calibration = calibration or {
        "schema": CALIBRATION_SCHEMA,
        "run_id": "CAL-unset",
        "predicted": export_effect,
        "realized": inference.get("annualized_estimate"),
        "false_rejection": 0.0,
        "false_discovery": 0.0,
        "status": "untested",
    }
    execution_manifest = {
        "schema": EXECUTION_MANIFEST_SCHEMA,
        "campaign_id": campaign_id,
        "experiment_id": experiment_id,
        "pre_registration_hash": frozen.get("combined_hash"),
        "turnover": float(turnover),
        "turnover_cap": float(portfolio_rule.get("turnover_cap")),
        "buffer": dict(portfolio_rule.get("buffer") or {}),
        "rival_plan": list(rival_plan),
        "rival_results": rivals,
        "regime_splits": list(regime_splits),
        "neutralization": dict(neutralization),
        "behavior": dict(behavior_hashes),
        "portfolio_rule": portfolio_rule,
    }
    manifest_issues = validate_artifact("execution_manifest", execution_manifest)
    if manifest_issues:
        raise ValueError("invalid execution manifest: " + "; ".join(manifest_issues))
    for kind, actual in (("experiment_card", experiment), ("identification_plan", identification_plan), ("inference_plan", inference_plan), ("decision_rule", decision_rule), ("representation_plan", representation_plan)):
        mismatches = compare_executed_artifact(frozen, kind, actual)
        if mismatches:
            raise ValueError("; ".join(mismatches))
    package = {
        "feasibility": feasibility,
        "replication": replication,
        "data_governance": {
            "schema": "factor_lab.alpha.data_governance_report.v1",
            "ok": bool(governance.get("ok")),
            "issues": list(governance.get("issues") or []),
            "bundle": gov_input,
            **({"root": str(gov_input.get("root"))} if gov_input.get("root") else {}),
        },
        "evidence_card": evidence,
        "calibration": calibration,
        "execution_manifest": execution_manifest,
    }
    write_campaign_artifact(campaign_id, "execution_manifest", execution_manifest)
    for kind in ("feasibility", "replication", "data_governance", "evidence_card", "calibration"):
        write_campaign_artifact(campaign_id, kind, package[kind])
    from factor_lab.alpha.program_memory import record_experiment

    record_experiment(
        str(experiment.get("program_id") or ""),
        experiment_id=experiment_id,
        decision=str(decision["decision"]),
        evidence=evidence,
        calibration=calibration,
        next_experiment=decision.get("reason"),
    )
    return {**package, "decision": decision, "identification": identification, "inference": inference, "frozen": frozen, "path": str(campaign_team_dir(campaign_id) / "execution_manifest.json")}


def execute_frozen_plan_with_context(
    campaign_id: str,
    context: Any,
    *,
    windows: list[dict[str, Any]],
    neutralization: dict[str, Any],
    behavior_hashes: dict[str, str],
    hidden_slice_id: str | None = None,
    hidden_actor: str = "hidden-replication-referee",
    hidden_token: str | None = None,
    horizon: int = 20,
    placebo_pvalue: float | None = None,
    calibration: dict[str, Any] | None = None,
    track: str = "discovery",
    portfolio_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the frozen plan on a real context using the calibrated adapter."""
    from factor_lab.alpha.program_adapter import period_returns_from_expression
    from factor_lab.alpha.program_rivals import run_regime_splits, run_rival_plan

    frozen = load_program_preregistration(campaign_id)
    if frozen is None:
        raise ValueError(f"campaign has no frozen pre-registration: {campaign_id}")
    artifacts = frozen.get("artifacts") or {}
    experiment = artifacts["experiment_card"]
    portfolio_rule = artifacts["portfolio_rule"]
    factor_package = artifacts["factor_package"]
    expression = str(factor_package.get("expression") or "")
    if not expression:
        raise ValueError("frozen factor_package has no expression")
    buffer = portfolio_rule.get("buffer") or {}
    evidence = period_returns_from_expression(
        expression,
        context,
        horizon=horizon,
        start=(experiment.get("sample") or {}).get("window_start"),
        end=(experiment.get("sample") or {}).get("window_end"),
        enter_fraction=buffer.get("enter_top_pct"),
        retain_fraction=buffer.get("retain_top_pct"),
    )
    rival_plan = frozen.get("rival_plan") or []
    rival_results = run_rival_plan(
        expression,
        context,
        rival_plan,
        start=(experiment.get("sample") or {}).get("window_start"),
        end=(experiment.get("sample") or {}).get("window_end"),
        horizon=horizon,
        enter_fraction=buffer.get("enter_top_pct"),
        retain_fraction=buffer.get("retain_top_pct"),
    )
    regime_splits = run_regime_splits(
        expression,
        context,
        windows,
        horizon=horizon,
        enter_fraction=buffer.get("enter_top_pct"),
        retain_fraction=buffer.get("retain_top_pct"),
    )
    governance_bundle = experiment.get("data_governance") or {}
    return execute_frozen_experiment(
        campaign_id,
        period_returns=evidence["period_returns"],
        turnover=float(evidence["metrics"].get("turnover") or 0.0),
        rival_plan=rival_plan,
        rival_results=rival_results,
        regime_splits=regime_splits,
        neutralization=neutralization,
        behavior_hashes=behavior_hashes,
        placebo_pvalue=placebo_pvalue,
        hidden_slice_id=hidden_slice_id,
        hidden_actor=hidden_actor,
        hidden_token=hidden_token,
        tracking_error_annualized=float(evidence["metrics"].get("long_only_te_annualized") or 0.10),
        horizon=horizon,
        calibration=calibration,
        track=track,
        governance_bundle=governance_bundle,
        portfolio_evidence=portfolio_evidence,
    )
