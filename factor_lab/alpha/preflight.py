"""Deterministic preflight checks for alpha-program."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.campaign import CampaignController
from factor_lab.alpha.protocol_audit import audit_campaign
from factor_lab.alpha.program_store import load_program_charter
from factor_lab.core import config


def preflight(campaign_id: str) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}
    campaign = CampaignController().load(campaign_id)
    checks["campaign_program"] = str(campaign.get("protocol_version") or "") == "alpha-program"
    if not checks["campaign_program"]:
        issues.append("campaign is not alpha-program")
    program_id = str(campaign.get("program_id") or "")
    checks["program_id"] = bool(program_id)
    program_ok = False
    if program_id:
        try:
            program = load_program_charter(program_id)
            program_ok = bool(program.get("competing_hypotheses"))
        except Exception as exc:  # noqa: BLE001
            issues.append(f"program charter: {exc}")
    checks["program_charter"] = program_ok
    team = config.LAB_ROOT / "alpha" / "campaigns" / str(campaign_id) / "team"
    checks["team_manifest"] = (team / "team_manifest.json").exists()
    if not checks["team_manifest"]:
        issues.append("missing team/team_manifest.json")
    try:
        import json

        manifest = json.loads((team / "team_manifest.json").read_text(encoding="utf-8"))
        from factor_lab.alpha.behavior_gate import behavior_hashes, run_behavior_gate

        current_gate = run_behavior_gate()
        recorded = manifest.get("behavior") or {}
        checks["behavior_eval"] = bool(current_gate.get("ok")) and bool(recorded) and recorded == behavior_hashes(current_gate)
        if not checks["behavior_eval"]:
            issues.append("team manifest behavior hash/eval gate is missing or stale")
    except Exception as exc:  # noqa: BLE001
        checks["behavior_eval"] = False
        issues.append(f"behavior gate: {exc}")
    audit = audit_campaign(campaign_id)
    checks["protocol_audit_ok"] = bool(audit.get("ok"))
    if not checks["protocol_audit_ok"]:
        issues.extend(audit.get("issues") or ["program protocol audit failed"])
    track = str(campaign.get("track") or "discovery")
    checks["track"] = track in {"discovery", "deployment"}
    if not checks["track"]:
        issues.append(f"invalid track: {track}")
    return {
        "schema": "factor_lab.alpha.preflight.v1",
        "campaign_id": campaign_id,
        "ok": all(checks.values()),
        "checks": checks,
        "issues": issues,
        "warnings": warnings,
        "program_id": program_id,
        "track": track,
        "audit": {
            "schema": audit.get("schema"),
            "ok": audit.get("ok"),
            "issues": audit.get("issues") or [],
        },
    }
