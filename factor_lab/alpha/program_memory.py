"""Program state memory for the program protocol.

The unit of memory is the program, not the campaign.  State is compact,
structured and append-oriented: hypotheses, experiment decisions, posterior,
calibration and the next experiment.  Campaign dumps remain evidence, not
program memory.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from factor_lab.alpha.program_store import load_program_charter, load_program_state, save_program_state
from factor_lab.core import config


def record_experiment(
    program_id: str,
    *,
    experiment_id: str,
    decision: str,
    evidence: dict[str, Any] | None = None,
    calibration: dict[str, Any] | None = None,
    next_experiment: str | None = None,
) -> dict[str, Any]:
    state = load_program_state(program_id)
    experiments = list(state.get("experiments") or [])
    summary = {
        "experiment_id": str(experiment_id),
        "decision": str(decision),
        "annualized_net_excess": ((evidence or {}).get("metrics") or {}).get("annualized_net_excess"),
        "posterior": (evidence or {}).get("posterior"),
        "pbo": (evidence or {}).get("pbo"),
        "identification": ((evidence or {}).get("identification") or {}).get("status"),
        "replication": ((evidence or {}).get("replication") or {}).get("status"),
        "calibration": (calibration or {}).get("status"),
    }
    experiments = [row for row in experiments if row.get("experiment_id") != str(experiment_id)] + [summary]
    state["experiments"] = experiments
    state["last_experiment_id"] = str(experiment_id)
    state["posterior"] = (evidence or {}).get("posterior")
    state["calibration"] = (calibration or {}).get("status")
    state["next_experiment"] = next_experiment
    state["updated_at"] = config.now_iso()
    save_program_state(program_id, state)
    return state


def build_program_context(program_id: str, *, max_chars: int = 12_000) -> dict[str, Any]:
    """Build a compact program context for agent prompts."""
    charter = load_program_charter(program_id)
    state = load_program_state(program_id)
    context = {
        "schema": "factor_lab.alpha.program_context.v1",
        "program_id": program_id,
        "question": charter.get("question"),
        "mechanism": charter.get("mechanism"),
        "competing_hypotheses": charter.get("competing_hypotheses"),
        "implications": charter.get("implications"),
        "stop_rule": charter.get("stop_rule"),
        "experiments": list(state.get("experiments") or []),
        "posterior": state.get("posterior"),
        "calibration": state.get("calibration"),
        "next_experiment": state.get("next_experiment"),
    }
    raw = json.dumps(context, ensure_ascii=False, sort_keys=True)
    if len(raw) > int(max_chars):
        # Preserve the charter and the most recent experiments; never dump raw campaigns.
        experiments = context["experiments"][-5:]
        context["experiments"] = experiments
        context["truncated"] = True
    return context
