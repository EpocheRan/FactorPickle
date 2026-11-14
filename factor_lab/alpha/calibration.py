"""Synthetic-world calibration for program referees.

Known-alpha worlds measure false rejection (ending B).  Null worlds measure
false discovery (ending C).  The worlds are deterministic and hidden from the
research agents; production runs rotate a private world set quarterly.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

import numpy as np

from factor_lab.alpha.referees import inference_referee, periods_per_year
from factor_lab.alpha.program_schema import CALIBRATION_SCHEMA


def synthetic_period_returns(
    *,
    annualized_effect: float,
    n_periods: int = 120,
    horizon: int = 20,
    volatility_annualized: float = 0.16,
    seed: int = 1,
) -> list[float]:
    rng = np.random.default_rng(int(seed))
    ppy = periods_per_year(horizon)
    mu = float(annualized_effect) / ppy
    sigma = float(volatility_annualized) / math.sqrt(ppy)
    return [float(value) for value in rng.normal(mu, sigma, int(n_periods))]


def run_calibration(
    *,
    n_known: int = 20,
    n_null: int = 20,
    n_periods: int = 120,
    horizon: int = 20,
    rope: float = 0.01,
    known_effect: float = 0.04,
    n_trials: int = 20,
    seed: int = 20261114,
    recovery_target: float = 0.70,
    false_discovery_target: float = 0.05,
) -> dict[str, Any]:
    """Estimate recovery and false-discovery on known-alpha/null worlds."""
    known_hits = 0
    null_hits = 0
    for index in range(int(n_known)):
        returns = synthetic_period_returns(
            annualized_effect=known_effect,
            n_periods=n_periods,
            horizon=horizon,
            seed=seed + index,
        )
        result = inference_referee(
            returns,
            experiment_id=f"CAL-known-{index}",
            horizon=horizon,
            n_trials=n_trials,
            block_bootstrap_n=300,
            seed=seed + index,
            rope=rope,
        )
        if (result.get("ci95") or {}).get("lower") is not None and float(result["ci95"]["lower"]) > rope:
            known_hits += 1
    for index in range(int(n_null)):
        returns = synthetic_period_returns(
            annualized_effect=0.0,
            n_periods=n_periods,
            horizon=horizon,
            seed=seed + 10_000 + index,
        )
        result = inference_referee(
            returns,
            experiment_id=f"CAL-null-{index}",
            horizon=horizon,
            n_trials=n_trials,
            block_bootstrap_n=300,
            seed=seed + 10_000 + index,
            rope=rope,
        )
        if (result.get("ci95") or {}).get("lower") is not None and float(result["ci95"]["lower"]) > rope:
            null_hits += 1
    recovery = known_hits / max(1, n_known)
    false_discovery = null_hits / max(1, n_null)
    status = "pass" if recovery >= float(recovery_target) and false_discovery <= float(false_discovery_target) else "warn"
    return {
        "schema": CALIBRATION_SCHEMA,
        "run_id": f"CAL-{uuid.uuid4().hex[:8]}",
        "predicted": float(known_effect),
        "realized": round(float(known_effect) * recovery, 8),
        "recovery": round(recovery, 6),
        "false_rejection": round(1.0 - recovery, 6),
        "false_discovery": round(false_discovery, 6),
        "n_known": int(n_known),
        "n_null": int(n_null),
        "n_periods": int(n_periods),
        "horizon": int(horizon),
        "rope": float(rope),
        "targets": {"recovery": float(recovery_target), "false_discovery": float(false_discovery_target)},
        "status": status,
        "method": "deterministic_synthetic_known_alpha_null_worlds",
    }
