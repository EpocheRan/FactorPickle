"""Deterministic rival-plan and regime-split execution for program campaigns."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from factor_lab.alpha.compiler import compile_expression
from factor_lab.alpha.deployability import evaluate_long_only_expression


def _annualize(values: list[float], horizon: int = 20) -> float:
    return float(np.mean(values) * (252.0 / max(1, horizon))) if values else float("nan")


def _spanning(candidate: list[float], rival: list[float], *, horizon: int = 20) -> dict[str, Any]:
    y = np.asarray(candidate, dtype=float)
    x = np.asarray(rival, dtype=float)
    n = min(len(y), len(x))
    y, x = y[:n], x[:n]
    mask = np.isfinite(y) & np.isfinite(x)
    y, x = y[mask], x[mask]
    if len(y) < 4 or np.std(x) <= 0:
        return {"residual_alpha": None, "t": None, "status": "untested", "beta_on_candidate": None}
    design = np.column_stack([np.ones(len(x)), x])
    beta, *_ = np.linalg.lstsq(design, y, rcond=None)
    residual = y - design @ beta
    alpha = float(beta[0] * (252.0 / max(1, horizon)))
    se = float(np.sqrt(np.sum(residual ** 2) / max(1, len(y) - 2) / max(1, np.sum((x - x.mean()) ** 2))))
    t = float(beta[1] / se) if se > 0 else 0.0
    residual_se = float(np.sqrt(np.sum(residual ** 2) / max(1, len(y) - 2) / len(y)))
    alpha_t = float(beta[0] / residual_se) if residual_se > 0 else 0.0
    survives = alpha > 0 and alpha_t >= 1.96
    return {
        "residual_alpha": round(alpha, 8),
        "t": round(alpha_t, 6),
        "beta_on_candidate": round(float(beta[1]), 6),
        "status": "fail" if survives else "pass",
    }


def _tercile_universe(control: pd.DataFrame, tercile: int, low: float = 0.0, high: float = 1.0) -> pd.DataFrame:
    ranks = control.rank(axis=1, pct=True)
    return (ranks > low) & (ranks <= high) & control.notna()


def _double_sort(expression: str, control_expression: str, context: Any, *, start: str | None, end: str | None, horizon: int, enter_fraction: float | None = None, retain_fraction: float | None = None) -> dict[str, Any]:
    control, _ = compile_expression(control_expression, context)
    results = []
    for index, (low, high) in enumerate(((0.0, 1 / 3), (1 / 3, 2 / 3), (2 / 3, 1.0))):
        universe = _tercile_universe(control, index, low, high)
        metrics = evaluate_long_only_expression(
            expression,
            context,
            horizon=horizon,
            start=start,
            end=end,
            universe=universe,
            enter_fraction=enter_fraction,
            retain_fraction=retain_fraction,
        )
        results.append(
            {
                "tercile": index,
                "range": [round(low, 4), round(high, 4)],
                "annualized_net_excess": metrics.get("long_only_net_excess_annualized"),
                "t": metrics.get("long_only_t"),
                "n_dates": metrics.get("n_dates"),
            }
        )
    signs = [row["annualized_net_excess"] for row in results]
    positive = sum(1 for value in signs if value is not None and value > 0)
    return {
        "terciles": results,
        "sign_consistency": positive >= 2,
        "status": "pass" if positive >= 2 else "fail",
    }


def run_rival_plan(
    expression: str,
    context: Any,
    rival_plan: list[dict[str, Any]],
    *,
    start: str | None = None,
    end: str | None = None,
    horizon: int = 20,
    enter_fraction: float | None = None,
    retain_fraction: float | None = None,
) -> list[dict[str, Any]]:
    candidate = evaluate_long_only_expression(expression, context, horizon=horizon, start=start, end=end, return_series=True, enter_fraction=enter_fraction, retain_fraction=retain_fraction)
    candidate_series = candidate.get("net_excess_series") or []
    rows = []
    for spec in rival_plan:
        name = str(spec.get("name") or "")
        method = str(spec.get("method") or "spanning")
        if method == "spanning":
            rival_expression = str(spec.get("expression") or "")
            if not rival_expression:
                raise ValueError(f"spanning rival {name} has no expression")
            rival = evaluate_long_only_expression(rival_expression, context, horizon=horizon, start=start, end=end, return_series=True, enter_fraction=enter_fraction, retain_fraction=retain_fraction)
            row = _spanning(candidate_series, rival.get("net_excess_series") or [], horizon=horizon)
            row.update({"name": name, "method": method})
        elif method == "double_sort":
            control = str(spec.get("control_expression") or spec.get("expression") or "")
            if not control:
                raise ValueError(f"double_sort rival {name} has no control_expression")
            row = _double_sort(expression, control, context, start=start, end=end, horizon=horizon, enter_fraction=enter_fraction, retain_fraction=retain_fraction)
            row.update({"name": name, "method": method})
        else:
            raise ValueError(f"unsupported rival method: {method}")
        rows.append(row)
    return rows


def run_regime_splits(
    expression: str,
    context: Any,
    windows: list[dict[str, Any]],
    *,
    horizon: int = 20,
    enter_fraction: float | None = None,
    retain_fraction: float | None = None,
) -> list[dict[str, Any]]:
    rows = []
    for window in windows:
        name = str(window.get("name") or "")
        metrics = evaluate_long_only_expression(
            expression,
            context,
            horizon=horizon,
            start=str(window.get("start")) if window.get("start") else None,
            end=str(window.get("end")) if window.get("end") else None,
            enter_fraction=enter_fraction,
            retain_fraction=retain_fraction,
        )
        value = metrics.get("long_only_net_excess_annualized")
        rows.append(
            {
                "name": name or "full",
                "start": window.get("start"),
                "end": window.get("end"),
                "annualized_net_excess": value,
                "t": metrics.get("long_only_t"),
                "status": "pass" if value is not None and value > 0 else "warn",
            }
        )
    return rows
