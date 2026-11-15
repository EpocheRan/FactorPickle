"""Deterministic referees for the program research protocol."""

from __future__ import annotations

import math
from typing import Any, Iterable

import numpy as np
from statistics import NormalDist

from data_interface.governance import validate_governance_bundle
from factor_lab.alpha.program_schema import EVIDENCE_SCHEMA, FEASIBILITY_SCHEMA, REPLICATION_SCHEMA

ND = NormalDist()


def periods_per_year(horizon: int = 20) -> float:
    return 252.0 / max(1, int(horizon))


def _as_array(values: Iterable[float] | np.ndarray) -> np.ndarray:
    array = np.asarray(list(values) if not isinstance(values, np.ndarray) else values, dtype=float)
    return array[np.isfinite(array)]


def _t_stat(values: np.ndarray) -> float:
    if values.size < 2:
        return 0.0
    std = float(values.std(ddof=1))
    if std <= 0:
        return 0.0
    return float(values.mean() / (std / math.sqrt(values.size)))


def _sharpe(values: np.ndarray, horizon: int = 20) -> float:
    if values.size < 2:
        return 0.0
    std = float(values.std(ddof=1))
    if std <= 0:
        return 0.0
    return float(values.mean() / std * math.sqrt(periods_per_year(horizon)))


def feasibility_referee(
    *,
    experiment_id: str,
    expected_effect: float,
    rope: float,
    n_periods: int,
    n_eff: int,
    tracking_error_annualized: float,
    horizon: int = 20,
    alpha: float = 0.05,
    power: float = 0.80,
) -> dict[str, Any]:
    """MDE vs ROPE gate.

    MDE is expressed in annualized net-excess units using the normal
    approximation ``(z_alpha/2 + z_power) * TE / sqrt(years)``.  A factor that
    cannot detect an economically meaningful effect is not promoted.
    """
    n_periods = int(n_periods)
    years = max(1e-9, n_periods * int(horizon) / 252.0)
    z = ND.inv_cdf(1.0 - float(alpha) / 2.0) + ND.inv_cdf(float(power))
    mde = float(z) * float(tracking_error_annualized) / math.sqrt(years)
    if mde > float(rope):
        status = "fail"
        decision = "do_not_run_promotion"
    elif mde > float(rope) * 0.8:
        status = "grey"
        decision = "grey"
    else:
        status = "pass"
        decision = "run"
    return {
        "schema": FEASIBILITY_SCHEMA,
        "experiment_id": str(experiment_id),
        "expected_effect": float(expected_effect),
        "rope": float(rope),
        "mde": round(mde, 8),
        "n_periods": n_periods,
        "n_eff": int(n_eff),
        "tracking_error_annualized": float(tracking_error_annualized),
        "alpha": float(alpha),
        "power": float(power),
        "status": status,
        "decision": decision,
        "notes": "MDE > ROPE cannot enter the promotion track; use exploration or expand the sample.",
    }


def block_bootstrap_ci(
    values: Iterable[float],
    *,
    horizon: int = 20,
    n_boot: int = 1000,
    seed: int = 7,
    confidence: float = 0.95,
) -> dict[str, Any]:
    """Circular block-bootstrap CI for the annualized mean period return."""
    array = _as_array(values)
    ppy = periods_per_year(horizon)
    if array.size < 2:
        return {"estimate": None, "lower": None, "upper": None, "n": int(array.size), "method": "insufficient_sample"}
    block = max(1, min(int(horizon), array.size))
    blocks = int(math.ceil(array.size / block))
    rng = np.random.default_rng(int(seed))
    means = np.empty(int(n_boot), dtype=float)
    padded = np.concatenate([array, array[:block]])
    for i in range(int(n_boot)):
        starts = rng.integers(0, array.size, size=blocks)
        sample = np.concatenate([padded[start:start + block] for start in starts])[: array.size]
        means[i] = float(sample.mean()) * ppy
    lo = (1.0 - float(confidence)) / 2.0
    return {
        "estimate": round(float(array.mean()) * ppy, 8),
        "lower": round(float(np.quantile(means, lo)), 8),
        "upper": round(float(np.quantile(means, 1.0 - lo)), 8),
        "n": int(array.size),
        "n_boot": int(n_boot),
        "block": block,
        "method": "circular_block_bootstrap",
    }


def deflated_sharpe(
    values: Iterable[float],
    *,
    horizon: int = 20,
    n_trials: int = 1,
) -> float:
    """Approximate Deflated Sharpe Ratio (Bailey/Lopez de Prado form)."""
    array = _as_array(values)
    if array.size < 4:
        return 0.0
    std = float(array.std(ddof=1))
    if std <= 0:
        return 0.0
    sr = _sharpe(array, horizon)
    centered = array - array.mean()
    skew = float((centered ** 3).mean() / (std ** 3))
    kurt = float((centered ** 4).mean() / (std ** 4))
    trials = max(1, int(n_trials))
    if trials > 1:
        gamma = 0.5772156649
        expected_max = (1.0 - gamma) * ND.inv_cdf(1.0 - 1.0 / trials) + gamma * ND.inv_cdf(1.0 - 1.0 / (trials * math.e))
    else:
        expected_max = 0.0
    variance = max(1e-12, 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * sr * sr)
    z = (sr - expected_max) / math.sqrt(variance) * math.sqrt(max(1, array.size - 1))
    return round(float(ND.cdf(z)), 6)


def pbo_cscv(return_matrix: Iterable[Iterable[float]] | np.ndarray, *, n_blocks: int = 8) -> dict[str, Any]:
    """Probability of Backtest Overfitting via CSCV.

    ``return_matrix`` is periods x candidates.  With fewer than two candidates
    there is no selection problem to estimate; return a conservative 1.0 so a
    single/cherry-picked series cannot pass a PBO gate.
    """
    matrix = np.asarray(return_matrix, dtype=float)
    if matrix.ndim == 1:
        matrix = matrix.reshape(-1, 1)
    matrix = matrix[np.isfinite(matrix).all(axis=1)]
    n, k = matrix.shape
    if n < 8 or k < 2:
        return {"pbo": 1.0, "n_splits": 0, "n_candidates": int(k), "method": "insufficient_candidates"}
    s = max(2, min(int(n_blocks), n // 2))
    if s % 2:
        s = max(2, s - 1)
    blocks = np.array_split(np.arange(n), s)
    half = s // 2
    from itertools import combinations

    combos = list(combinations(range(s), half))
    overfit = 0
    for combo in combos:
        is_idx = np.concatenate([blocks[i] for i in combo])
        oos_idx = np.concatenate([blocks[i] for i in range(s) if i not in combo])
        is_sr = np.array([_sharpe(matrix[is_idx, j]) for j in range(k)])
        oos_sr = np.array([_sharpe(matrix[oos_idx, j]) for j in range(k)])
        best = int(np.argmax(is_sr))
        if oos_sr[best] < float(np.median(oos_sr)):
            overfit += 1
    pbo = round(float(overfit / len(combos)), 6) if combos else 1.0
    return {"pbo": pbo, "n_splits": len(combos), "n_candidates": int(k), "method": "cscv"}


def posterior_probability(values: Iterable[float], *, rope: float = 0.0, horizon: int = 20) -> dict[str, Any]:
    """Approximate one-sided posterior probability that the annualized mean > ROPE."""
    array = _as_array(values)
    if array.size < 2:
        return {"probability": 0.0, "t": 0.0, "method": "insufficient_sample"}
    ppy = periods_per_year(horizon)
    mean = float(array.mean()) * ppy
    std = float(array.std(ddof=1)) * ppy
    se = std / math.sqrt(array.size)
    if se <= 0:
        return {"probability": 0.0, "t": 0.0, "method": "zero_variance"}
    t = (mean - float(rope)) / se
    return {"probability": round(float(ND.cdf(t)), 6), "t": round(float(t), 6), "method": "normal_approximation"}


def inference_referee(
    period_returns: Iterable[float],
    *,
    experiment_id: str,
    horizon: int = 20,
    n_trials: int = 1,
    block_bootstrap_n: int = 1000,
    seed: int = 7,
    pbo_max: float = 0.30,
    posterior_min: float = 0.95,
    rope: float = 0.0,
    trial_return_matrix: Iterable[Iterable[float]] | np.ndarray | None = None,
) -> dict[str, Any]:
    array = _as_array(period_returns)
    ci = block_bootstrap_ci(array, horizon=horizon, n_boot=block_bootstrap_n, seed=seed)
    dsr = deflated_sharpe(array, horizon=horizon, n_trials=n_trials)
    if trial_return_matrix is None:
        pbo = {"pbo": 1.0, "n_splits": 0, "n_candidates": 1, "method": "no_trial_matrix"}
    else:
        pbo = pbo_cscv(trial_return_matrix)
    posterior = posterior_probability(array, rope=rope, horizon=horizon)
    t_stat = _t_stat(array)
    status = "pass"
    if ci["lower"] is None or float(ci["lower"]) <= float(rope):
        status = "fail"
    if float(pbo["pbo"]) > float(pbo_max):
        status = "fail"
    if float(posterior["probability"]) < float(posterior_min):
        status = "grey" if status == "pass" else status
    return {
        "experiment_id": str(experiment_id),
        "n_periods": int(array.size),
        "annualized_estimate": ci.get("estimate"),
        "t_stat": round(float(t_stat), 6),
        "ci95": ci,
        "dsr": dsr,
        "pbo": pbo,
        "posterior": posterior,
        "rope": float(rope),
        "status": status,
        "method": "deterministic_circular_block_bootstrap_cscv_normal_posterior",
    }


def _result_status(row: dict[str, Any]) -> str:
    status = str(row.get("status") or "").lower()
    if status:
        return status
    residual = row.get("residual_alpha")
    t_value = row.get("t")
    if residual is None:
        return "untested"
    if t_value is not None and abs(float(t_value)) >= 1.96:
        return "fail"
    return "pass"


def identification_referee(
    *,
    experiment_id: str,
    plan: dict[str, Any],
    replication: dict[str, Any] | None,
    rival_results: Iterable[dict[str, Any]] | None,
    placebo_pvalue: float | None = None,
) -> dict[str, Any]:
    issues: list[str] = []
    strategy = str(plan.get("strategy") or "none")
    if strategy == "none":
        return {
            "experiment_id": str(experiment_id),
            "status": "not_identifiable",
            "issues": ["identification strategy is none"],
            "rival_results": list(rival_results or []),
            "replication": replication,
            "placebo_pvalue": placebo_pvalue,
        }
    rivals = list(rival_results or [])
    if not rivals:
        issues.append("no rival results")
    statuses = [_result_status(row) for row in rivals]
    if any(status == "fail" for status in statuses):
        issues.append("at least one strongest rival survives")
    if replication is None:
        issues.append("hidden replication missing")
        rep_status = "untested"
    else:
        rep_status = str(replication.get("status") or "untested").lower()
        if rep_status != "pass":
            issues.append(f"hidden replication status={rep_status}")
    if placebo_pvalue is None:
        issues.append("placebo p-value missing")
    elif float(placebo_pvalue) < 0.10:
        issues.append("placebo is significant")
        issues.append("candidate may be a broad/lucky effect")
    if any(status == "fail" for status in statuses) or (placebo_pvalue is not None and float(placebo_pvalue) < 0.10):
        status = "confounded"
    elif not rivals or replication is None or placebo_pvalue is None:
        status = "untested"
    elif rep_status == "pass":
        status = "clean"
    else:
        status = "confounded"
    return {
        "experiment_id": str(experiment_id),
        "status": status,
        "issues": issues,
        "rival_results": rivals,
        "replication": replication,
        "placebo_pvalue": placebo_pvalue,
    }


def data_governance_referee(bundle: dict[str, Any], *, root: str | None = None) -> dict[str, Any]:
    if root:
        return validate_governance_bundle(bundle, root=root)
    try:
        from data_interface.governance_db import GovernanceRepository

        return GovernanceRepository().validate_bundle(bundle)
    except Exception as exc:  # noqa: BLE001 - DB unavailable is a governance failure
        return {
            "schema": "factor_lab.alpha.data_governance_report.v1",
            "ok": False,
            "issues": [f"DB governance repository unavailable: {exc}"],
            "root": "db:questdb",
            "bundle": dict(bundle),
            "status": "fail",
        }



def portfolio_referee(
    period_returns: Iterable[float],
    *,
    experiment_id: str,
    horizon: int = 20,
    turnover: float | None = None,
    turnover_cap: float = 0.30,
    capacity_ok: bool = True,
    n_trials: int = 1,
    trial_return_matrix: Iterable[Iterable[float]] | np.ndarray | None = None,
) -> dict[str, Any]:
    """Portfolio-level deterministic evidence for the deployment track."""
    array = _as_array(period_returns)
    dsr = deflated_sharpe(array, horizon=horizon, n_trials=n_trials)
    pbo = pbo_cscv(trial_return_matrix) if trial_return_matrix is not None else {"pbo": 1.0, "n_splits": 0, "n_candidates": 1, "method": "no_trial_matrix"}
    ci = block_bootstrap_ci(array, horizon=horizon, n_boot=500, seed=17)
    issues = []
    if dsr <= 0:
        issues.append("portfolio DSR <= 0")
    if float(pbo.get("pbo", 1.0)) > 0.30:
        issues.append("portfolio PBO > 0.30")
    if turnover is not None and float(turnover) > float(turnover_cap):
        issues.append("turnover above mandate")
    if not capacity_ok:
        issues.append("capacity evidence failed")
    if ci.get("lower") is None or float(ci["lower"]) <= 0:
        issues.append("portfolio CI lower <= 0")
    return {
        "experiment_id": str(experiment_id),
        "status": "pass" if not issues else "fail",
        "dsr": dsr,
        "pbo": float(pbo.get("pbo", 1.0)),
        "ci95": ci,
        "turnover": turnover,
        "turnover_cap": float(turnover_cap),
        "capacity_ok": bool(capacity_ok),
        "issues": issues,
    }

def decide(
    *,
    evidence: dict[str, Any],
    decision_rule: dict[str, Any],
    track: str = "discovery",
    grey_budget_remaining: int = 2,
    feasibility: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if feasibility is not None and str(feasibility.get("status") or "") == "fail":
        return {"decision": "infeasible", "reason": "MDE > ROPE; no promotion and no grey budget", "track": track}
    rules = decision_rule.get("rules") or {}
    promote = rules.get("promote") or {}
    kill = rules.get("kill") or {}
    interval = evidence.get("interval") or {}
    lower = interval.get("lower")
    upper = interval.get("upper")
    pbo = float(evidence.get("pbo") or 1.0)
    posterior = float(evidence.get("posterior") or 0.0)
    identification = (evidence.get("identification") or {}).get("status")
    governance = evidence.get("data_governance") or {}
    replication = (evidence.get("replication") or {}).get("status")
    rope = float(promote.get("rope", evidence.get("rope", 0.0)))
    if identification == "not_identifiable" or identification == "confounded":
        return {"decision": "kill", "reason": f"identification={identification}", "track": track}
    if identification == "untested":
        return {"decision": "grey" if grey_budget_remaining > 0 else "insufficient_evidence", "reason": "identification is untested", "track": track}
    if replication == "fail":
        return {"decision": "kill", "reason": "replication failed", "track": track}
    if replication == "untested":
        return {"decision": "grey" if grey_budget_remaining > 0 else "insufficient_evidence", "reason": "replication is untested", "track": track}
    if replication not in (None, "pass"):
        return {"decision": "kill", "reason": f"replication={replication}", "track": track}
    if governance.get("ok") is False:
        return {"decision": "kill", "reason": "data governance failed", "track": track}
    if lower is not None and float(lower) <= rope:
        if upper is not None and float(upper) < rope:
            return {"decision": "kill", "reason": "CI entirely below ROPE", "track": track}
        return {"decision": "grey" if grey_budget_remaining > 0 else "kill", "reason": "CI spans ROPE", "track": track}
    if pbo > float(promote.get("pbo_max", 0.30)):
        return {"decision": "grey" if grey_budget_remaining > 0 else "kill", "reason": f"pbo={pbo}", "track": track}
    if posterior < float(promote.get("posterior_min", 0.95)):
        return {"decision": "grey" if grey_budget_remaining > 0 else "kill", "reason": f"posterior={posterior}", "track": track}
    if track == "deployment":
        portfolio = evidence.get("portfolio") or {}
        if portfolio.get("dsr") is None or portfolio.get("pbo") is None:
            return {"decision": "kill", "reason": "deployment track requires portfolio DSR/PBO", "track": track}
        if float(portfolio["dsr"]) <= 0 or float(portfolio["pbo"]) > float(promote.get("portfolio_pbo_max", 0.30)):
            return {"decision": "kill", "reason": "portfolio evidence failed", "track": track}
    return {"decision": "promote", "reason": "all discovery/deployment gates passed", "track": track}


def build_evidence_card(
    *,
    program_id: str,
    experiment_id: str,
    inference: dict[str, Any],
    identification: dict[str, Any],
    replication: dict[str, Any] | None,
    data_governance: dict[str, Any],
    decision: dict[str, Any],
    portfolio: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema": EVIDENCE_SCHEMA,
        "program_id": program_id,
        "experiment_id": experiment_id,
        "metrics": {
            "annualized_net_excess": inference.get("annualized_estimate"),
            "t_stat": inference.get("t_stat"),
            "n_periods": inference.get("n_periods"),
        },
        "interval": inference.get("ci95") or {},
        "dsr": inference.get("dsr"),
        "pbo": (inference.get("pbo") or {}).get("pbo"),
        "posterior": (inference.get("posterior") or {}).get("probability"),
        "identification": identification,
        "replication": replication,
        "data_governance": data_governance,
        "portfolio": portfolio,
        "decision": decision.get("decision", "insufficient_evidence"),
        "decision_reason": decision.get("reason"),
        "track": decision.get("track", "discovery"),
        "method": "program_deterministic_referees",
    }
