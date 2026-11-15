"""Frozen-plan execution and execution-audit regression tests."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from factor_lab.alpha.behavior_gate import behavior_hashes, run_behavior_gate
from factor_lab.alpha.compiler import AlphaContext
from factor_lab.alpha.program_adapter import period_returns_from_expression
from factor_lab.alpha.program_execution import execute_frozen_experiment
from factor_lab.alpha.program_pipeline import create_program_campaign, write_governance_fixture
from factor_lab.alpha.program_prereg import freeze_program_preregistration
from factor_lab.alpha.program_schema import (
    DECISION_RULE_SCHEMA,
    EXPERIMENT_SCHEMA,
    IDENTIFICATION_PLAN_SCHEMA,
    INFERENCE_PLAN_SCHEMA,
    PORTFOLIO_RULE_SCHEMA,
    REPRESENTATION_SCHEMA,
)
from factor_lab.alpha.program_store import save_program_charter
from factor_lab.alpha.protocol_audit import audit_campaign
from factor_lab.alpha.preflight import preflight
from factor_lab.core import config


def _context(days: int = 260, symbols: int = 40) -> AlphaContext:
    rng = np.random.default_rng(23)
    dates = pd.bdate_range("2023-01-02", periods=days)
    columns = [f"{index:06d}" for index in range(symbols)]
    returns = pd.DataFrame(rng.normal(0.0006, 0.018, (days, symbols)), index=dates, columns=columns)
    close = 10.0 * (1.0 + returns).cumprod()
    volume = pd.DataFrame(rng.lognormal(13, 0.5, (days, symbols)), index=dates, columns=columns)
    return AlphaContext.from_fields(
        {"close": close, "open": close * 1.001, "high": close * 1.01, "low": close * 0.99, "volume": volume, "amount": volume * close, "returns": close.pct_change(fill_method=None)},
        close=close,
    )


def _program() -> dict:
    return {
        "schema": "factor_lab.alpha.program.v1",
        "program_id": "PROG-exec-v4",
        "question": "Does a frozen test expression survive the execution audit?",
        "mechanism": "execution binding test",
        "competing_hypotheses": [
            {"id": "H1", "claim": "real", "prediction": "positive", "test": "spanning"},
            {"id": "H2", "claim": "proxy", "prediction": "zero", "test": "spanning"},
        ],
        "implications": ["I1", "I2", "I3"],
        "identification": {"strategy": "spanning", "placebo": "shifted-date"},
        "expected_effect": {"metric": "net_excess_annualized", "value": 0.04},
        "power": {"n_periods": 120, "n_eff": 20, "mde": 0.03},
        "portfolio_rule": {"construction": "top_quintile_equal_weight", "turnover_cap": 0.60},
        "stop_rule": "close after the frozen execution test",
    }


def _plan(campaign: dict, bundle: dict) -> dict:
    experiment = {
        "schema": EXPERIMENT_SCHEMA,
        "experiment_id": "EXP-exec-v4",
        "program_id": "PROG-exec-v4",
        "implication": "I1",
        "hypothesis_ids": ["H1", "H2"],
        "sample": {"n_periods": 120, "horizon": 20, "window_start": "2023-01-02", "window_end": "2025-10-31", "universe": "test", "fees": "actual"},
        "rival_tests": ["size"],
        "placebo": "shifted-date",
        "data_governance": bundle,
    }
    identification = {
        "schema": IDENTIFICATION_PLAN_SCHEMA,
        "experiment_id": "EXP-exec-v4",
        "strategy": "spanning",
        "strongest_rival": "size",
        "rivals": ["size"],
        "placebo": "shifted-date",
        "hidden_replication": "hidden-quarter",
    }
    inference = {
        "schema": INFERENCE_PLAN_SCHEMA,
        "experiment_id": "EXP-exec-v4",
        "primary_statistic": "annualized_net_excess",
        "ci_method": "circular_block_bootstrap",
        "n_boot": 300,
        "mde": 0.03,
        "rope": 0.02,
        "decision_rule": "frozen",
        "diagnostics": ["ci", "dsr", "pbo", "posterior", "mde"],
    }
    decision = {
        "schema": DECISION_RULE_SCHEMA,
        "experiment_id": "EXP-exec-v4",
        "rules": {
            "promote": {"rope": 0.02, "pbo_max": 0.30, "posterior_min": 0.95},
            "kill": {"ci_upper_below_rope": True, "identification": ["confounded", "not_identifiable"]},
            "grey": {"budget": 2, "on_exhaustion": "kill"},
            "stop_rule": "frozen stop",
        },
    }
    representation = {
        "schema": REPRESENTATION_SCHEMA,
        "experiment_id": "EXP-exec-v4",
        "inputs": ["close"],
        "transforms": ["rank"],
        "cv": {"scheme": "purged", "embargo_days": 20},
        "baseline": "equal_weight",
        "distill": "none",
        "pit": {"policy": "daily_adjusted_close"},
    }
    portfolio = {
        "schema": PORTFOLIO_RULE_SCHEMA,
        "experiment_id": "EXP-exec-v4",
        "construction": "top_quintile_equal_weight",
        "turnover_cap": 0.60,
        "benchmark": "equal_weight",
        "buffer": {"enter_top_pct": 0.20, "retain_top_pct": 0.30},
    }
    factor_package = {"expression": "rank(close)", "family": "fam-test"}
    return freeze_program_preregistration(
        campaign["campaign_id"],
        experiment_card=experiment,
        identification_plan=identification,
        inference_plan=inference,
        decision_rule=decision,
        representation_plan=representation,
        portfolio_rule=portfolio,
        factor_package=factor_package,
        program_charter=_program(),
        rival_plan=[{"name": "size", "method": "spanning", "expression": "rank(close)"}],
    )


def test_frozen_execution_obeys_turnover_and_audit(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "LAB_ROOT", tmp_path / "factor_lab")
    governance_root = tmp_path / "gov"
    bundle = write_governance_fixture(governance_root)
    program = _program()
    save_program_charter(program)
    campaign = create_program_campaign(program_id=program["program_id"], objective="frozen execution", campaign_id="CAMP-exec-v4")
    frozen = _plan(campaign, {**bundle, "root": str(governance_root)})
    context = _context()
    evidence = period_returns_from_expression(
        "rank(close)", context, horizon=20, start="2023-01-02", end="2025-10-31",
        enter_fraction=0.20, retain_fraction=0.30,
    )
    turnover = evidence["metrics"]["turnover"]
    result = execute_frozen_experiment(
        campaign["campaign_id"],
        period_returns=evidence["period_returns"],
        turnover=turnover,
        rival_plan=[{"name": "size", "method": "spanning", "expression": "rank(close)"}],
        rival_results=[{"name": "size", "residual_alpha": 0.0, "t": 0.2, "status": "pass"}],
        regime_splits=[
            {"name": "full", "annualized_net_excess": 0.02, "status": "pass"},
            {"name": "h1", "annualized_net_excess": 0.01, "status": "pass"},
        ],
        neutralization={"status": "unavailable", "reason": "no_industry_field"},
        behavior_hashes=behavior_hashes(run_behavior_gate()),
        tracking_error_annualized=0.03,
        expected_effect=0.04,
        horizon=20,
        governance_bundle={**bundle, "root": str(governance_root)},
    )
    assert result["execution_manifest"]["turnover"] <= result["execution_manifest"]["turnover_cap"]
    audit = audit_campaign(campaign["campaign_id"])
    assert audit["ok"] is True, audit["issues"]
    check = preflight(campaign["campaign_id"])
    assert check["ok"] is True, check["issues"]


def test_execution_audit_rejects_wrong_turnover(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "LAB_ROOT", tmp_path / "factor_lab")
    governance_root = tmp_path / "gov"
    bundle = write_governance_fixture(governance_root)
    save_program_charter(_program())
    campaign = create_program_campaign(program_id="PROG-exec-v4", objective="frozen execution", campaign_id="CAMP-exec-bad")
    _plan(campaign, {**bundle, "root": str(governance_root)})
    context = _context()
    evidence = period_returns_from_expression("rank(close)", context, horizon=20)
    with pytest.raises(ValueError, match="turnover"):
        execute_frozen_experiment(
            campaign["campaign_id"],
            period_returns=evidence["period_returns"],
            turnover=0.99,
            rival_plan=[{"name": "size", "method": "spanning", "expression": "rank(close)"}],
            rival_results=[{"name": "size", "residual_alpha": 0.0, "t": 0.2, "status": "pass"}],
            regime_splits=[
                {"name": "full", "annualized_net_excess": 0.02, "status": "pass"},
                {"name": "h1", "annualized_net_excess": 0.01, "status": "pass"},
            ],
            neutralization={"status": "unavailable", "reason": "no_industry_field"},
            behavior_hashes=behavior_hashes(run_behavior_gate()),
            tracking_error_annualized=0.03,
            governance_bundle={**bundle, "root": str(governance_root)},
        )


def test_frozen_context_execution_audit(tmp_path, monkeypatch) -> None:
    from factor_lab.alpha.program_execution import execute_frozen_plan_with_context

    monkeypatch.setattr(config, "LAB_ROOT", tmp_path / "factor_lab")
    governance_root = tmp_path / "gov"
    bundle = write_governance_fixture(governance_root)
    save_program_charter(_program())
    campaign = create_program_campaign(program_id="PROG-exec-v4", objective="frozen context", campaign_id="CAMP-exec-ctx")
    _plan(campaign, {**bundle, "root": str(governance_root)})
    result = execute_frozen_plan_with_context(
        campaign["campaign_id"],
        _context(),
        windows=[
            {"name": "full", "start": "2023-01-02", "end": "2025-10-31"},
            {"name": "h1", "start": "2023-01-02", "end": "2024-06-30"},
            {"name": "h2", "start": "2024-07-01", "end": "2025-10-31"},
        ],
        neutralization={"status": "unavailable", "reason": "no_industry_field"},
        behavior_hashes=behavior_hashes(run_behavior_gate()),
        horizon=20,
    )
    assert result["execution_manifest"]["rival_results"]
    assert result["execution_manifest"]["regime_splits"]
    audit = audit_campaign(campaign["campaign_id"])
    assert audit["ok"] is True, audit["issues"]


def test_unfrozen_campaign_is_rejected(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "LAB_ROOT", tmp_path / "factor_lab")
    save_program_charter(_program())
    campaign = create_program_campaign(program_id="PROG-exec-v4", objective="unfrozen", campaign_id="CAMP-unfrozen")
    audit = audit_campaign(campaign["campaign_id"])
    assert audit["ok"] is False
    assert any("pre_registration" in issue for issue in audit["issues"])


def test_feasibility_fail_terminates_infeasible() -> None:
    from factor_lab.alpha.referees import decide

    rule = {"rules": {"promote": {"rope": 0.02}, "kill": {}, "grey": {"budget": 2}}}
    decision = decide(
        evidence={"identification": {"status": "clean"}, "replication": {"status": "pass"}, "data_governance": {"ok": True}},
        decision_rule=rule,
        feasibility={"status": "fail"},
    )
    assert decision["decision"] == "infeasible"


def test_rival_runner_executes_double_sort() -> None:
    from factor_lab.alpha.program_rivals import run_rival_plan

    context = _context()
    results = run_rival_plan(
        "rank(close)",
        context,
        [{"name": "size_double_sort", "method": "double_sort", "control_expression": "rank(amount)"}],
        horizon=20,
    )
    assert results[0]["method"] == "double_sort"
    assert len(results[0]["terciles"]) == 3
    assert results[0]["status"] in {"pass", "fail"}
