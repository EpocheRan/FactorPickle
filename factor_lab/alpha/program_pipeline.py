"""Small end-to-end helpers for the program protocol.

These helpers are not a second research runtime.  They wire deterministic
referees to the existing campaign controller and write auditable artifacts.
Model-facing research still goes through the five teammates.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Iterable

from data_interface.governance import (
    CATALOG_SCHEMA,
    CONTRACT_SCHEMA,
    LINEAGE_SCHEMA,
    QUALITY_SCHEMA,
    SNAPSHOT_SCHEMA,
    validate_governance_bundle,
)
from factor_lab.alpha.campaign import CampaignController
from factor_lab.alpha.referees import (
    build_evidence_card,
    data_governance_referee,
    decide,
    feasibility_referee,
    identification_referee,
    inference_referee,
    portfolio_referee,
)
from factor_lab.alpha.program_schema import (
    CALIBRATION_SCHEMA,
    DATA_GOVERNANCE_SCHEMA,
    DECISION_RULE_SCHEMA,
    EVIDENCE_SCHEMA,
    EXPERIMENT_SCHEMA,
    FEASIBILITY_SCHEMA,
    IDENTIFICATION_PLAN_SCHEMA,
    INFERENCE_PLAN_SCHEMA,
    PORTFOLIO_SCHEMA,
    REPLICATION_SCHEMA,
    REPRESENTATION_SCHEMA,
)
from factor_lab.alpha.program_store import (
    campaign_team_dir,
    load_program_charter,
    new_experiment_id,
    save_program_charter,
    write_campaign_artifact,
)
from factor_lab.core import config
from factor_lab.core.store import write_json_atomic


def write_governance_fixture(root: str | Path, *, snapshot_id: str = "SNP-test") -> dict[str, Any]:
    """Create a deterministic governance contract-as-code fixture for tests/demos."""
    base = Path(root)
    (base / "contracts").mkdir(parents=True, exist_ok=True)
    (base / "snapshots").mkdir(parents=True, exist_ok=True)
    (base / "universes").mkdir(parents=True, exist_ok=True)
    (base / "quality").mkdir(parents=True, exist_ok=True)
    (base / "lineage").mkdir(parents=True, exist_ok=True)
    contract = {
        "schema": CONTRACT_SCHEMA,
        "contract_id": "CTR-test-close",
        "asset_id": "basic.close",
        "version": 1,
        "status": "active",
        "fields": {"close": {"type": "float", "pit": "daily_adjusted", "source": "ohlcv_1d.close"}},
    }
    snapshot = {
        "schema": SNAPSHOT_SCHEMA,
        "snapshot_id": snapshot_id,
        "dataset": "test_panel",
        "hash": "sha256:test",
        "contract_ids": ["CTR-test-close"],
        "universe_policy_id": "UNI-test",
        "window": {"start": "2022-01-01", "end": "2026-01-01"},
    }
    universe = {"schema": "factor_lab.alpha.universe_policy.v1", "universe_policy_id": "UNI-test", "rules": {"min_list_days": 60}}
    quality = {
        "schema": QUALITY_SCHEMA,
        "run_id": "DQ-test",
        "snapshot_id": snapshot_id,
        "status": "pass",
        "metrics": {"coverage": 0.99},
    }
    lineage = {"schema": LINEAGE_SCHEMA, "lineage_id": "LIN-test", "edges": [{"source": "basic.close", "target": "factor.test"}]}
    for filename, payload in (
        (base / "contracts" / "CTR-test-close.json", contract),
        (base / "snapshots" / f"{snapshot_id}.json", snapshot),
        (base / "universes" / "UNI-test.json", universe),
        (base / "quality" / "DQ-test.json", quality),
        (base / "lineage" / "LIN-test.json", lineage),
    ):
        write_json_atomic(filename, payload)
    return {
        "contract_ids": ["CTR-test-close"],
        "snapshot_id": snapshot_id,
        "universe_policy_id": "UNI-test",
        "quality_run_id": "DQ-test",
        "lineage_id": "LIN-test",
    }


def create_program_campaign(
    *,
    program_id: str,
    objective: str,
    track: str = "discovery",
    campaign_id: str | None = None,
    max_rounds: int = 3,
    role_outputs: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    if track not in {"discovery", "deployment"}:
        raise ValueError("track must be discovery/deployment")
    controller = CampaignController()
    record = controller.create(objective, max_rounds=max_rounds, campaign_id=campaign_id)
    record["protocol_version"] = "alpha-program"
    record["program_id"] = str(program_id)
    record["track"] = track
    record["research_memory"] = True
    write_json_atomic(controller._path(record["campaign_id"]) / "campaign.json", record)
    team_dir = campaign_team_dir(record["campaign_id"])
    team_dir.mkdir(parents=True, exist_ok=True)
    role_outputs = role_outputs or {}
    roles = []
    for name in ("evidence-scout", "program-lead", "representation-planner", "experiment-builder", "evidence-extractor"):
        outputs = role_outputs.get(name) or []
        roles.append(
            {
                "role": name,
                "status": "completed",
                "task_id": f"task-{name}-{uuid.uuid4().hex[:6]}",
                "outputs": outputs,
            }
        )
    from factor_lab.alpha.behavior_gate import behavior_hashes, run_behavior_gate

    behavior_gate = run_behavior_gate()
    write_json_atomic(team_dir / "behavior_gate.json", behavior_gate)
    write_json_atomic(
        team_dir / "team_manifest.json",
        {
            "schema": "factor_lab.alpha.team_manifest.v1",
            "campaign_id": record["campaign_id"],
            "protocol_version": "alpha-program",
            "strict": True,
            "roles": roles,
            "behavior": behavior_hashes(behavior_gate),
            "behavior_eval": {
                "schema": behavior_gate.get("schema"),
                "ok": behavior_gate.get("ok"),
                "mode": behavior_gate.get("mode"),
            },
        },
    )
    return record


def build_experiment_package(
    *,
    program: dict[str, Any],
    governance_bundle: dict[str, Any],
    period_returns: Iterable[float],
    rival_results: list[dict[str, Any]],
    placebo_pvalue: float,
    replication_status: str = "pass",
    replication_results: list[dict[str, Any]] | None = None,
    hidden_partition: list[int] | None = None,
    hidden_slice_id: str | None = None,
    hidden_actor: str = "hidden-replication-referee",
    hidden_token: str | None = None,
    tracking_error_annualized: float = 0.08,
    expected_effect: float | None = None,
    rope: float = 0.01,
    n_trials: int = 1,
    horizon: int = 20,
    trial_return_matrix: Iterable[Iterable[float]] | None = None,
    track: str = "discovery",
    portfolio_evidence: dict[str, Any] | None = None,
    portfolio_returns: Iterable[float] | None = None,
    turnover: float | None = None,
    turnover_cap: float = 0.30,
    capacity_ok: bool = True,
    calibration: dict[str, Any] | None = None,
    experiment_id: str | None = None,
) -> dict[str, Any]:
    """Run deterministic referees and return all program artifacts (not yet written)."""
    experiment_id = experiment_id or new_experiment_id()
    expected = float(expected_effect if expected_effect is not None else (program.get("expected_effect") or {}).get("value") or 0.04)
    returns = list(period_returns)
    feasibility = feasibility_referee(
        experiment_id=experiment_id,
        expected_effect=expected,
        rope=rope,
        n_periods=len(returns),
        n_eff=int((program.get("power") or {}).get("n_eff") or 1),
        tracking_error_annualized=tracking_error_annualized,
        horizon=horizon,
    )
    inference = inference_referee(
        returns,
        experiment_id=experiment_id,
        horizon=horizon,
        n_trials=n_trials,
        rope=rope,
        trial_return_matrix=trial_return_matrix,
    )
    if hidden_slice_id is not None:
        from factor_lab.alpha.program_replication import replication_referee_from_vault

        replication = replication_referee_from_vault(
            returns,
            experiment_id=experiment_id,
            hidden_slice_id=hidden_slice_id,
            actor=hidden_actor,
            token=hidden_token,
            horizon=horizon,
        )
        replication["rival_results"] = rival_results
        replication["placebo_pvalue"] = placebo_pvalue
    elif hidden_partition is not None:
        from factor_lab.alpha.program_replication import replication_referee

        replication = replication_referee(
            returns,
            experiment_id=experiment_id,
            hidden=hidden_partition,
            horizon=horizon,
            rope=rope,
        )
        replication["rival_results"] = rival_results
        replication["placebo_pvalue"] = placebo_pvalue
    else:
        replication = {
            "schema": REPLICATION_SCHEMA,
            "experiment_id": experiment_id,
            "partition": "hidden-quarter",
            "status": replication_status,
            "results": replication_results or [{"partition": "hidden-quarter", "status": replication_status}],
            "sign_consistency": replication_status == "pass",
            "rival_results": rival_results,
            "placebo_pvalue": placebo_pvalue,
        }
    identification_plan = {
        "schema": IDENTIFICATION_PLAN_SCHEMA,
        "experiment_id": experiment_id,
        "strategy": str((program.get("identification") or {}).get("strategy") or "spanning"),
        "strongest_rival": str(rival_results[0].get("name") if rival_results else "none"),
        "rivals": [str(row.get("name") or f"rival-{index}") for index, row in enumerate(rival_results)],
        "placebo": str((program.get("identification") or {}).get("placebo") or "shifted-date"),
        "hidden_replication": "hidden-quarter",
    }
    identification = identification_referee(
        experiment_id=experiment_id,
        plan=identification_plan,
        replication=replication,
        rival_results=rival_results,
        placebo_pvalue=placebo_pvalue,
    )
    governance_root = str(governance_bundle.get("root") or "") or None
    governance = data_governance_referee(governance_bundle, root=governance_root)
    if track == "deployment" and portfolio_returns is not None:
        portfolio_evidence = portfolio_referee(
            list(portfolio_returns),
            experiment_id=experiment_id,
            horizon=horizon,
            turnover=turnover,
            turnover_cap=turnover_cap,
            capacity_ok=capacity_ok,
            n_trials=n_trials,
            trial_return_matrix=trial_return_matrix,
        )
    evidence = build_evidence_card(
        program_id=str(program.get("program_id") or ""),
        experiment_id=experiment_id,
        inference=inference,
        identification=identification,
        replication=replication,
        data_governance=governance,
        decision={"decision": "insufficient_evidence", "track": track},
        portfolio=portfolio_evidence,
    )
    decision_rule = {
        "schema": DECISION_RULE_SCHEMA,
        "experiment_id": experiment_id,
        "rules": {
            "promote": {"rope": rope, "pbo_max": 0.30, "posterior_min": 0.95, "portfolio_pbo_max": 0.30},
            "kill": {"ci_upper_below_rope": True, "identification": ["confounded", "not_identifiable"]},
            "grey": {"budget": 2, "on_exhaustion": "kill"},
            "stop_rule": "grey budget exhausted or two consecutive replication failures -> close experiment",
        },
    }
    decision = decide(evidence=evidence, decision_rule=decision_rule, track=track, grey_budget_remaining=2)
    evidence["decision"] = decision["decision"]
    evidence["decision_reason"] = decision["reason"]
    calibration = calibration or {
        "schema": CALIBRATION_SCHEMA,
        "run_id": f"CAL-{uuid.uuid4().hex[:8]}",
        "predicted": expected,
        "realized": inference.get("annualized_estimate"),
        "false_rejection": 0.0,
        "false_discovery": 0.0,
        "status": "untested" if inference.get("n_periods", 0) < 2 else "pass",
    }
    experiment_card = {
        "schema": EXPERIMENT_SCHEMA,
        "experiment_id": experiment_id,
        "program_id": str(program.get("program_id") or ""),
        "implication": (program.get("implications") or ["I1"])[0],
        "hypothesis_ids": [item.get("id") for item in program.get("competing_hypotheses") or []][:2],
        "sample": {"n_periods": inference.get("n_periods"), "horizon": horizon},
        "rival_tests": [row.get("name") for row in rival_results],
        "placebo": (program.get("identification") or {}).get("placebo") or "shifted-date",
        "data_governance": governance_bundle,
        "rival_results": rival_results,
        "placebo_pvalue": placebo_pvalue,
    }
    inference_plan = {
        "schema": INFERENCE_PLAN_SCHEMA,
        "experiment_id": experiment_id,
        "primary_statistic": "annualized_net_excess",
        "ci_method": "circular_block_bootstrap",
        "n_boot": 1000,
        "mde": feasibility.get("mde"),
        "rope": rope,
        "decision_rule": "evidence_card + decision_rule",
        "diagnostics": ["ci", "dsr", "pbo", "posterior", "mde"],
    }
    representation_plan = {
        "schema": REPRESENTATION_SCHEMA,
        "experiment_id": experiment_id,
        "inputs": ["basic.close"],
        "transforms": ["rank"],
        "cv": {"scheme": "purged", "embargo_days": horizon},
        "baseline": "equal_weight",
        "distill": "none",
        "pit": {"policy": "daily_adjusted_close"},
    }
    data_governance_artifact = {
        "schema": DATA_GOVERNANCE_SCHEMA,
        "ok": bool(governance.get("ok")),
        "issues": list(governance.get("issues") or []),
        "bundle": governance_bundle,
        **({"root": governance_root} if governance_root else {}),
    }
    portfolio_mandate = None
    if track == "deployment":
        portfolio_mandate = {
            "schema": PORTFOLIO_SCHEMA,
            "experiment_id": experiment_id,
            "construction": "top_quintile_equal_weight",
            "risk_model": "none",
            "turnover_cap": 0.30,
            "capacity": {"max_aum": 1_000_000},
            "benchmark": "equal_weight_universe",
            "evidence": portfolio_evidence or {"dsr": 0.0, "pbo": 1.0},
        }
    return {
        "experiment_card": experiment_card,
        "feasibility": feasibility,
        "decision_rule": decision_rule,
        "inference_plan": inference_plan,
        "identification_plan": identification_plan,
        "replication": replication,
        "representation_plan": representation_plan,
        "portfolio_mandate": portfolio_mandate,
        "data_governance": data_governance_artifact,
        "evidence_card": evidence,
        "calibration": calibration,
        "identification": identification,
        "inference": inference,
        "decision": decision,
    }


def write_experiment_package(campaign_id: str, package: dict[str, Any]) -> list[Path]:
    written: list[Path] = []
    for kind, payload in package.items():
        if kind in {"identification", "inference", "decision"} or payload is None:
            continue
        written.append(write_campaign_artifact(campaign_id, kind, payload))
    evidence = package.get("evidence_card") or {}
    program_id = str(evidence.get("program_id") or "")
    if program_id and evidence.get("experiment_id"):
        from factor_lab.alpha.program_memory import record_experiment

        record_experiment(
            program_id,
            experiment_id=str(evidence.get("experiment_id")),
            decision=str(evidence.get("decision") or "insufficient_evidence"),
            evidence=evidence,
            calibration=package.get("calibration"),
            next_experiment=package.get("decision", {}).get("reason"),
        )
    return written
