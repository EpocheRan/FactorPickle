"""Protocol audit: scientific completeness, not just provenance."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.campaign import CampaignController
from factor_lab.alpha.referees import data_governance_referee, identification_referee
from factor_lab.alpha.program_schema import REQUIRED_ARTIFACTS, validate_artifact
from factor_lab.alpha.program_store import (
    ProgramStoreError,
    campaign_team_dir,
    load_program_charter,
    load_program_state,
    read_campaign_artifact,
)
from factor_lab.core import config
from factor_lab.core.store import write_json_atomic

PROGRAM_AUDIT_SCHEMA = "factor_lab.alpha.protocol_audit.v1"
ARTIFACT_KINDS = {
    "experiment_card.json": "experiment_card",
    "feasibility.json": "feasibility",
    "decision_rule.json": "decision_rule",
    "inference_plan.json": "inference_plan",
    "identification_plan.json": "identification_plan",
    "replication.json": "replication",
    "representation_plan.json": "representation_plan",
    "portfolio_mandate.json": "portfolio_mandate",
    "data_governance.json": "data_governance",
    "evidence_card.json": "evidence_card",
    "calibration.json": "calibration",
}


def _artifact_issues(team_dir: Any, filenames: tuple[str, ...], *, required: bool = True) -> tuple[list[str], dict[str, dict[str, Any]]]:
    issues: list[str] = []
    payloads: dict[str, dict[str, Any]] = {}
    for filename in filenames:
        path = team_dir / filename
        if not path.exists():
            if required:
                issues.append(f"missing program artifact: {filename}")
            continue
        import json

        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            issues.append(f"invalid JSON in {filename}: {exc}")
            continue
        if not isinstance(payload, dict):
            issues.append(f"{filename}: artifact must be an object")
            continue
        kind = ARTIFACT_KINDS[filename]
        validation = validate_artifact(kind, payload)
        issues.extend(f"{filename}: {item}" for item in validation)
        payloads[kind] = payload
    return issues, payloads


def _check_consistency(
    *,
    campaign: dict[str, Any],
    program: dict[str, Any],
    payloads: dict[str, dict[str, Any]],
    issues: list[str],
) -> None:
    experiment = payloads.get("experiment_card") or {}
    feasibility = payloads.get("feasibility") or {}
    evidence = payloads.get("evidence_card") or {}
    identification_plan = payloads.get("identification_plan") or {}
    replication = payloads.get("replication") or {}
    governance = payloads.get("data_governance") or {}
    calibration = payloads.get("calibration") or {}
    decision_rule = payloads.get("decision_rule") or {}
    program_id = str(campaign.get("program_id") or "")
    if program_id and program.get("program_id") != program_id:
        issues.append("campaign.program_id does not match program_charter")
    for kind in ("experiment_card", "feasibility", "evidence_card", "replication", "inference_plan", "identification_plan"):
        payload = payloads.get(kind) or {}
        if payload.get("experiment_id") != experiment.get("experiment_id"):
            issues.append(f"{kind}: experiment_id mismatch")
    if evidence.get("program_id") != program.get("program_id"):
        issues.append("evidence_card.program_id mismatch")
    # Data governance must be a real pass, not a hand-written boolean.
    bundle = governance.get("bundle") if isinstance(governance, dict) else None
    if isinstance(bundle, dict):
        governance_root = str(governance.get("root") or "") or None
        check = data_governance_referee(bundle, root=governance_root)
        if not check.get("ok"):
            issues.extend(f"data governance: {item}" for item in check.get("issues") or ["failed"])
        elif governance.get("ok") is False:
            issues.append("data governance artifact says fail but bundle passes")
    # Identification referee must agree with evidence and replication.
    rival_results = replication.get("rival_results") or []
    placebo_p = replication.get("placebo_pvalue")
    if not rival_results and isinstance(identification_plan.get("rivals"), list):
        rival_results = [{"name": item, "status": "untested"} for item in identification_plan.get("rivals") or []]
    ident = identification_referee(
        experiment_id=str(experiment.get("experiment_id") or ""),
        plan=identification_plan,
        replication=replication,
        rival_results=rival_results,
        placebo_pvalue=placebo_p,
    )
    declared = (evidence.get("identification") or {}).get("status")
    if declared and declared != ident.get("status"):
        issues.append(f"evidence identification status={declared} but referee says {ident.get('status')}")
    if evidence.get("decision") == "promote" and ident.get("status") != "clean":
        issues.append("promotion with non-clean identification")
    if evidence.get("decision") == "promote" and str(replication.get("status") or "") != "pass":
        issues.append("promotion without hidden replication pass")
    if evidence.get("decision") == "promote" and str(calibration.get("status") or "") != "pass":
        issues.append("promotion requires calibrated evidence (calibration status=pass)")
    # Decision rule must at least be coherent with feasibility.
    if feasibility.get("status") == "fail" and evidence.get("decision") == "promote":
        issues.append("promotion despite infeasible MDE > ROPE")
    # Deployment track requires portfolio evidence.
    if evidence.get("track") == "deployment" and not payloads.get("portfolio_mandate"):
        issues.append("deployment evidence requires portfolio_mandate.json")


def audit_campaign(campaign_id: str, *, write: bool = False) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []
    evidence: dict[str, Any] = {"campaign_id": campaign_id}
    try:
        campaign = CampaignController().load(campaign_id)
    except Exception as exc:  # noqa: BLE001
        return {
            "schema": PROGRAM_AUDIT_SCHEMA,
            "campaign_id": campaign_id,
            "ok": False,
            "issues": [f"campaign not found: {exc}"],
            "warnings": [],
            "evidence": evidence,
        }
    team_dir = campaign_team_dir(campaign_id)
    evidence["protocol_version"] = campaign.get("protocol_version")
    evidence["program_id"] = campaign.get("program_id")
    if str(campaign.get("protocol_version") or "") != "alpha-program":
        issues.append("campaign is not alpha-program")
    program_id = str(campaign.get("program_id") or "")
    if not program_id:
        issues.append("campaign has no program_id")
        program = {}
    else:
        try:
            program = load_program_charter(program_id)
        except ProgramStoreError as exc:
            program = {}
            issues.append(str(exc))
    if program:
        evidence["program"] = {
            "program_id": program.get("program_id"),
            "question": program.get("question"),
            "n_hypotheses": len(program.get("competing_hypotheses") or []),
        }
    track = str(campaign.get("track") or "discovery")
    if track not in {"discovery", "deployment"}:
        issues.append(f"invalid track: {track}")
        track = "discovery"
    required = REQUIRED_ARTIFACTS[track]
    artifact_issues, payloads = _artifact_issues(team_dir, required)
    issues.extend(artifact_issues)
    _check_consistency(campaign=campaign, program=program, payloads=payloads, issues=issues)
    # Evidence/calibration explicit checks.
    evidence_card = payloads.get("evidence_card") or {}
    replication_payload = payloads.get("replication") or {}
    hidden_slice_id = str(replication_payload.get("hidden_slice_id") or "")
    if hidden_slice_id:
        access_id = str(replication_payload.get("access_id") or "")
        if not access_id:
            issues.append("hidden replication has no access_id")
        try:
            from data_interface.hidden_replication import HiddenReplicationVault

            access = HiddenReplicationVault().verify_access(
                hidden_slice_id,
                experiment_id=str((payloads.get("experiment_card") or {}).get("experiment_id") or ""),
                actor=str(replication_payload.get("actor") or "hidden-replication-referee"),
            )
            if not access.get("ok"):
                issues.extend(f"hidden replication access: {item}" for item in access.get("issues") or ["not authorized"])
        except Exception as exc:  # noqa: BLE001
            issues.append(f"hidden replication access verification failed: {exc}")
    if evidence_card.get("decision") == "promote" and not hidden_slice_id:
        issues.append("promotion requires an authorized hidden replication slice")
    if evidence_card.get("decision") not in {"promote", "kill", "grey", "insufficient_evidence"}:
        issues.append("evidence_card has invalid decision")
    calibration = payloads.get("calibration") or {}
    if calibration.get("status") == "fail":
        issues.append("calibration status is fail")
    if not (team_dir / "team_manifest.json").exists():
        warnings.append("program campaign has no team_manifest.json; model-facing provenance is not auditable")
    experiment_id = str((payloads.get("experiment_card") or {}).get("experiment_id") or "")
    state = load_program_state(program_id) if program_id else {}
    state_experiments = {str(row.get("experiment_id")) for row in (state.get("experiments") or []) if isinstance(row, dict)}
    if program_id and experiment_id and experiment_id not in state_experiments:
        message = "program_state has not recorded this experiment"
        if evidence_card.get("decision") == "promote":
            issues.append(message)
        else:
            warnings.append(message)
    result = {
        "schema": PROGRAM_AUDIT_SCHEMA,
        "campaign_id": campaign_id,
        "ok": not issues,
        "issues": issues,
        "warnings": warnings,
        "evidence": evidence,
        "track": track,
        "artifacts": {kind: payload.get("schema") for kind, payload in payloads.items()},
        "created_at": config.now_iso(),
    }
    if write:
        target = team_dir / "PROTOCOL_AUDIT.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        result["path"] = str(target)
        write_json_atomic(target, result)
    return result
