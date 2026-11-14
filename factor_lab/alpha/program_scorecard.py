"""Program scorecard for program incentives and acceptance."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.program_memory import build_program_context
from factor_lab.alpha.program_store import load_program_charter, load_program_state


def program_scorecard(program_id: str) -> dict[str, Any]:
    charter = load_program_charter(program_id)
    state = load_program_state(program_id)
    experiments = [row for row in (state.get("experiments") or []) if isinstance(row, dict)]
    decisions = {key: 0 for key in ("promote", "kill", "grey", "insufficient_evidence")}
    for row in experiments:
        decision = str(row.get("decision") or "insufficient_evidence")
        decisions[decision] = decisions.get(decision, 0) + 1
    n = len(experiments)
    clean = sum(1 for row in experiments if row.get("identification") == "clean")
    replicated = sum(1 for row in experiments if row.get("replication") == "pass")
    calibrated = state.get("calibration")
    return {
        "schema": "factor_lab.alpha.program_scorecard.v1",
        "program_id": program_id,
        "question": charter.get("question"),
        "n_experiments": n,
        "decisions": decisions,
        "identification_clean_rate": round(clean / n, 6) if n else 0.0,
        "replication_pass_rate": round(replicated / n, 6) if n else 0.0,
        "promotion_count": decisions.get("promote", 0),
        "grey_count": decisions.get("grey", 0),
        "calibration": calibrated,
        "posterior": state.get("posterior"),
        "stop_rule": charter.get("stop_rule"),
        "next_experiment": state.get("next_experiment"),
        "context": build_program_context(program_id),
    }
