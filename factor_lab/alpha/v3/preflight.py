"""Deterministic preflight checks for alpha-campaign-v3."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.campaign import CampaignController
from factor_lab.alpha.v3.audit import audit_campaign_v3
from factor_lab.alpha.v3.store import load_program_charter
from factor_lab.core import config


def preflight_v3(campaign_id: str) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}
    campaign = CampaignController().load(campaign_id)
    checks["campaign_v3"] = str(campaign.get("protocol_version") or "") == "alpha-campaign-v3"
    if not checks["campaign_v3"]:
        issues.append("campaign is not alpha-campaign-v3")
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
    audit = audit_campaign_v3(campaign_id)
    checks["protocol_audit_v3_ok"] = bool(audit.get("ok"))
    if not checks["protocol_audit_v3_ok"]:
        issues.extend(audit.get("issues") or ["protocol audit v3 failed"])
    track = str(campaign.get("track") or "discovery")
    checks["track"] = track in {"discovery", "deployment"}
    if not checks["track"]:
        issues.append(f"invalid track: {track}")
    return {
        "schema": "factor_lab.alpha.campaign_preflight.v3",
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
