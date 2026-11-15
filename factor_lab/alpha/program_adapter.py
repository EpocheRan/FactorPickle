"""Adapter from the calibrated long-only evaluator to program period evidence."""

from __future__ import annotations

from typing import Any

from factor_lab.alpha.compiler import AlphaContext
from factor_lab.alpha.deployability import evaluate_long_only_expression


def period_returns_from_expression(
    expression: str,
    context: AlphaContext,
    *,
    horizon: int = 20,
    cost_bps: float = 20.0,
    start: str | None = None,
    end: str | None = None,
    top_fraction: float = 0.20,
    universe: Any = None,
    enter_fraction: float | None = None,
    retain_fraction: float | None = None,
) -> dict[str, Any]:
    """Return the exact net-excess period series from the calibrated lens.

    This is an adapter, not a new performance formula.  It exists so the program
    inference referee can bootstrap the same returns that produced the
    long-only summary metrics.
    """
    result = evaluate_long_only_expression(
        expression,
        context,
        horizon=horizon,
        cost_bps=cost_bps,
        start=start,
        end=end,
        top_fraction=top_fraction,
        universe=universe,
        return_series=True,
        enter_fraction=enter_fraction,
        retain_fraction=retain_fraction,
    )
    series = result.get("net_excess_series")
    if not isinstance(series, list) or not series:
        raise ValueError("calibrated long-only evaluator returned no period series")
    return {
        "schema": "factor_lab.alpha.period_evidence.v1",
        "expression": str(expression),
        "horizon": int(horizon),
        "period_returns": [float(value) for value in series],
        "gross_excess_series": result.get("gross_excess_series") or [],
        "turnover_series": result.get("turnover_series") or [],
        "metrics": {
            key: result.get(key)
            for key in (
                "n_dates",
                "long_only_net_excess_annualized",
                "long_only_te_annualized",
                "long_only_t",
                "turnover",
                "entry_rule",
                "cost_bps",
                "enter_fraction",
                "retain_fraction",
            )
        },
        "evaluation": result,
    }
