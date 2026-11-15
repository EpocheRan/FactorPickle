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
    n_known: int = 40,
    n_null: int = 40,
    n_periods: int = 106,
    horizon: int = 20,
    rope: float = 0.01,
    known_effect: float = 0.08,
    known_volatility: float = 0.08,
    n_trials: int = 20,
    seed: int = 20261114,
    recovery_target: float = 0.70,
    false_discovery_target: float = 0.05,
    power_effects: tuple[float, ...] = (0.02, 0.04, 0.06, 0.08, 0.10),
    n_power_worlds: int = 20,
) -> dict[str, Any]:
    """Calibrate the inference referee on known-alpha and null worlds.

    The design world mirrors the deployment-relevant regime: 106 non-overlapping
    20d periods, 8% annualized effect and 8% annualized tracking error (IR ~ 1).
    A 4% effect is reported in the power curve but is not the design target:
    at 8% TE and 106 periods it is statistically underpowered.
    """
    def _hit(annualized_effect: float, world_seed: int) -> bool:
        returns = synthetic_period_returns(
            annualized_effect=annualized_effect,
            n_periods=n_periods,
            horizon=horizon,
            volatility_annualized=known_volatility,
            seed=world_seed,
        )
        result = inference_referee(
            returns,
            experiment_id=f"CAL-{world_seed}",
            horizon=horizon,
            n_trials=n_trials,
            block_bootstrap_n=300,
            seed=world_seed,
            rope=rope,
        )
        lower = (result.get("ci95") or {}).get("lower")
        return lower is not None and float(lower) > rope

    known_hits = sum(1 for index in range(int(n_known)) if _hit(known_effect, seed + index))
    null_hits = sum(1 for index in range(int(n_null)) if _hit(0.0, seed + 10_000 + index))
    recovery = known_hits / max(1, n_known)
    false_discovery = null_hits / max(1, n_null)
    power_curve = []
    for effect in power_effects:
        hits = sum(1 for index in range(int(n_power_worlds)) if _hit(float(effect), seed + 20_000 + index))
        power_curve.append(
            {
                "annualized_effect": float(effect),
                "tracking_error_annualized": float(known_volatility),
                "recovery": round(hits / max(1, n_power_worlds), 6),
                "false_rejection": round(1.0 - hits / max(1, n_power_worlds), 6),
            }
        )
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
        "known_volatility": float(known_volatility),
        "design": {
            "annualized_effect": float(known_effect),
            "tracking_error_annualized": float(known_volatility),
            "implied_information_ratio": round(float(known_effect) / max(1e-12, float(known_volatility)), 6),
            "n_periods": int(n_periods),
            "horizon": int(horizon),
        },
        "power_curve": power_curve,
        "targets": {"recovery": float(recovery_target), "false_discovery": float(false_discovery_target)},
        "status": status,
        "method": "deterministic_synthetic_known_alpha_null_worlds",
    }
