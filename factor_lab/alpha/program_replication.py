"""Hidden-partition replication for the program protocol.

The research agents may see the discovery/dev evidence.  This module evaluates
a frozen candidate on a held-out partition and returns a structured replication
artifact.  The partition index is deterministic; production callers keep the
actual slice outside the agent workspace.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from factor_lab.alpha.referees import block_bootstrap_ci
from factor_lab.alpha.program_schema import REPLICATION_SCHEMA


def hidden_indices(n_periods: int, *, fraction: float = 0.25, seed: int = 20261114) -> list[int]:
    if n_periods <= 1:
        return []
    count = max(1, int(round(int(n_periods) * float(fraction))))
    rng = np.random.default_rng(int(seed))
    return sorted(int(value) for value in rng.choice(int(n_periods), size=count, replace=False))


def replication_referee(
    period_returns: Any,
    *,
    experiment_id: str,
    hidden: list[int] | None = None,
    horizon: int = 20,
    min_sign_consistency: float = 0.60,
    rope: float = 0.0,
) -> dict[str, Any]:
    array = np.asarray(list(period_returns), dtype=float)
    if array.size < 2:
        return {
            "schema": REPLICATION_SCHEMA,
            "experiment_id": experiment_id,
            "partition": "hidden",
            "status": "untested",
            "results": [],
            "sign_consistency": 0.0,
            "issues": ["insufficient periods"],
        }
    hidden = hidden if hidden is not None else hidden_indices(array.size)
    mask = np.zeros(array.size, dtype=bool)
    mask[hidden] = True
    hidden_values = array[mask]
    visible_values = array[~mask]
    ci = block_bootstrap_ci(hidden_values, horizon=horizon, n_boot=500, seed=31)
    visible_mean = float(visible_values.mean()) if visible_values.size else 0.0
    hidden_mean = float(hidden_values.mean()) if hidden_values.size else 0.0
    sign_consistent = (visible_mean >= 0 and hidden_mean >= 0) or (visible_mean <= 0 and hidden_mean <= 0)
    issues = []
    if ci.get("lower") is None or float(ci["lower"]) <= float(rope):
        issues.append("hidden CI lower <= ROPE")
    if not sign_consistent:
        issues.append("hidden sign inconsistent with visible")
    status = "pass" if not issues and sign_consistent else "fail"
    return {
        "schema": REPLICATION_SCHEMA,
        "experiment_id": str(experiment_id),
        "partition": "hidden",
        "status": status,
        "results": [
            {
                "partition": "hidden",
                "n_periods": int(hidden_values.size),
                "annualized_mean": round(hidden_mean * (252.0 / max(1, horizon)), 8),
                "ci95": ci,
                "sign_consistent": bool(sign_consistent),
            },
            {
                "partition": "visible",
                "n_periods": int(visible_values.size),
                "annualized_mean": round(visible_mean * (252.0 / max(1, horizon)), 8),
            },
        ],
        "sign_consistency": bool(sign_consistent),
        "issues": issues,
    }


def replication_referee_from_vault(
    period_returns: Any,
    *,
    experiment_id: str,
    hidden_slice_id: str,
    actor: str = "hidden-replication-referee",
    token: str | None = None,
    horizon: int = 20,
) -> dict[str, Any]:
    """Evaluate a hidden slice through the access-controlled vault.

    The caller receives aggregate hidden/visible metrics only.  The hidden
    indices and hidden raw series are never returned; the vault writes an
    access-log row that program audit verifies.
    """
    from data_interface.hidden_replication import HiddenReplicationVault

    payload = HiddenReplicationVault().evaluate(
        period_returns,
        slice_id=hidden_slice_id,
        actor=actor,
        token=token,
        experiment_id=experiment_id,
        horizon=horizon,
    )
    return {
        "schema": REPLICATION_SCHEMA,
        "experiment_id": str(experiment_id),
        "partition": "hidden",
        "status": payload.get("status", "untested"),
        "results": list(payload.get("results") or []),
        "sign_consistency": bool(payload.get("sign_consistency")),
        "hidden_slice_id": str(hidden_slice_id),
        "access_id": payload.get("access_id"),
        "actor": payload.get("actor", actor),
        "source": "hidden-replication-vault",
    }
