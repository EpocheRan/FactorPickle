"""Deterministic behavior-suite gate for campaign manifests."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.team.behavior import list_behaviors, load_behavior

BEHAVIOR_GATE_SCHEMA = "factor_lab.alpha.behavior_gate.v1"


def run_behavior_gate(agents: list[str] | None = None) -> dict[str, Any]:
    """Validate the current behavior suite and record hashes for a campaign.

    This is a deterministic structural eval: it loads every current behavior,
    validates eval-case shape, and binds the behavior hash.  It does not claim
    to execute a model response; the runtime agent evals remain a separate
    model-in-the-loop gate.
    """
    wanted = agents or [row["agent"] for row in list_behaviors()]
    issues: list[str] = []
    behaviors: dict[str, dict[str, Any]] = {}
    for agent in sorted({str(item) for item in wanted}):
        try:
            row = load_behavior(agent)
        except Exception as exc:  # noqa: BLE001
            issues.append(f"{agent}: {exc}")
            continue
        evals = row.get("evals") or []
        for case in evals:
            if not isinstance(case, dict):
                issues.append(f"{agent}: eval case is not an object")
                continue
            for key in ("id", "input", "must", "forbid"):
                if not case.get(key):
                    issues.append(f"{agent}/{case.get('id')}: eval case missing {key}")
        behaviors[agent] = {
            "behavior_hash": row.get("behavior_hash"),
            "n_evals": len(evals),
            "eval_status": "structural_pass" if not issues else "fail",
        }
    return {
        "schema": BEHAVIOR_GATE_SCHEMA,
        "ok": not issues,
        "issues": issues,
        "behaviors": behaviors,
        "mode": "deterministic_structural",
    }


def behavior_hashes(report: dict[str, Any]) -> dict[str, str]:
    return {
        str(agent): str(row.get("behavior_hash"))
        for agent, row in (report.get("behaviors") or {}).items()
        if isinstance(row, dict) and row.get("behavior_hash")
    }
