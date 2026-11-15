"""Program scorecard for program incentives and acceptance."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.program_memory import build_program_context
from factor_lab.alpha.program_store import load_program_charter, load_program_state


def program_scorecard(program_id: str) -> dict[str, Any]:
    charter = load_program_charter(program_id)
    state = load_program_state(program_id)
    experiments = [row for row in (state.get("experiments") or []) if isinstance(row, dict)]
    decisions = {key: 0 for key in ("promote", "kill", "grey", "insufficient_evidence", "infeasible")}
    for row in experiments:
        decision = str(row.get("decision") or "insufficient_evidence")
        decisions[decision] = decisions.get(decision, 0) + 1
    n = len(experiments)
    clean = sum(1 for row in experiments if row.get("identification") == "clean")
    replicated = sum(1 for row in experiments if row.get("replication") == "pass")
    calibrated = state.get("calibration")
    grey_share = round(decisions.get("grey", 0) / n, 6) if n else 0.0
    expected_effect = (charter.get("expected_effect") or {}).get("value")
    realized = None
    for row in reversed(experiments):
        if row.get("annualized_net_excess") is not None:
            realized = float(row["annualized_net_excess"])
            break
    calibration_error = None
    if expected_effect is not None and realized not in (None, 0):
        calibration_error = round(abs(float(expected_effect) - realized) / abs(realized), 6)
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
        "grey_share": grey_share,
        "infeasible_count": decisions.get("infeasible", 0),
        "expected_effect": expected_effect,
        "realized_effect": realized,
        "effect_calibration_error": calibration_error,
        "next_action": state.get("next_action"),
        "next_action_reason": state.get("next_action_reason"),
        "calibration": calibrated,
        "posterior": state.get("posterior"),
        "stop_rule": charter.get("stop_rule"),
        "next_experiment": state.get("next_experiment"),
        "context": build_program_context(program_id),
    }
