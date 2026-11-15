"""Program-level program protocol: schemas, referees, audit and end-to-end wiring."""

from __future__ import annotations

import json

import numpy as np
import pytest

from data_interface.governance import validate_governance_bundle
from factor_lab.alpha.protocol_audit import audit_campaign
from factor_lab.alpha.program_pipeline import (
    build_experiment_package,
    create_program_campaign,
    write_experiment_package,
    write_governance_fixture,
)
from factor_lab.alpha.referees import (
    block_bootstrap_ci,
    deflated_sharpe,
    feasibility_referee,
    identification_referee,
    inference_referee,
    pbo_cscv,
)
from factor_lab.alpha.program_schema import (
    EXPERIMENT_SCHEMA,
    PROGRAM_SCHEMA,
    validate_artifact,
)
from factor_lab.alpha.program_store import save_program_charter


def _program(program_id: str = "PROG-test") -> dict:
    return {
        "schema": PROGRAM_SCHEMA,
        "program_id": program_id,
        "question": "Does a test mechanism survive rival spanning?",
        "mechanism": "test mechanism",
        "competing_hypotheses": [
            {"id": "H1", "claim": "mechanism", "prediction": "residual alpha > 0", "test": "spanning"},
            {"id": "H2", "claim": "style proxy", "prediction": "residual alpha = 0", "test": "spanning"},
        ],
        "implications": ["I1", "I2", "I3"],
        "identification": {"strategy": "spanning", "placebo": "shifted-date"},
        "expected_effect": {"metric": "net_excess_annualized", "value": 0.04},
        "power": {"n_periods": 120, "n_eff": 20, "mde": 0.03},
        "portfolio_rule": {"construction": "top_quintile_equal_weight", "turnover_cap": 0.3},
        "stop_rule": "close if H2 is not rejected after 3 experiments",
    }


def test_program_and_experiment_schemas() -> None:
    assert validate_artifact("program_charter", _program()) == []
    bad = _program()
    bad["competing_hypotheses"] = bad["competing_hypotheses"][:1]
    issues = validate_artifact("program_charter", bad)
    assert any("at least 2" in item for item in issues)
    experiment = {
        "schema": EXPERIMENT_SCHEMA,
        "experiment_id": "EXP-1",
        "program_id": "PROG-test",
        "implication": "I1",
        "hypothesis_ids": ["H1", "H2"],
        "sample": {"n_periods": 120},
        "rival_tests": ["size"],
        "placebo": "shifted-date",
        "data_governance": {
            "contract_ids": ["CTR-test-close"],
            "snapshot_id": "SNP-test",
            "universe_policy_id": "UNI-test",
            "quality_run_id": "DQ-test",
            "lineage_id": "LIN-test",
        },
    }
    assert validate_artifact("experiment_card", experiment) == []


def test_feasibility_rejects_mde_above_rope() -> None:
    result = feasibility_referee(
        experiment_id="EXP-1",
        expected_effect=0.04,
        rope=0.01,
        n_periods=60,
        n_eff=20,
        tracking_error_annualized=0.08,
    )
    assert result["mde"] > result["rope"]
    assert result["status"] == "fail"


def test_inference_referees_are_deterministic_and_bounded() -> None:
    rng = np.random.default_rng(4)
    returns = 0.003 + rng.normal(0, 0.01, 120)
    first = block_bootstrap_ci(returns, horizon=20, n_boot=200, seed=7)
    second = block_bootstrap_ci(returns, horizon=20, n_boot=200, seed=7)
    assert first == second
    assert first["lower"] < first["estimate"] < first["upper"]
    dsr = deflated_sharpe(returns, n_trials=10)
    assert 0.0 <= dsr <= 1.0
    matrix = np.column_stack([returns, returns[::-1], returns * 0.5])
    pbo = pbo_cscv(matrix, n_blocks=4)
    assert 0.0 <= pbo["pbo"] <= 1.0
    result = inference_referee(returns, experiment_id="EXP-1", n_trials=10, trial_return_matrix=matrix, block_bootstrap_n=200)
    assert result["n_periods"] == 120
    assert 0.0 <= result["pbo"]["pbo"] <= 1.0


def test_identification_referee_statuses() -> None:
    plan = {"strategy": "spanning", "rivals": ["size"], "placebo": "shifted-date", "hidden_replication": "hidden"}
    replication = {"status": "pass"}
    base = dict(experiment_id="EXP-1", plan=plan, replication=replication, placebo_pvalue=0.4)
    clean = identification_referee(rival_results=[{"name": "size", "residual_alpha": 0.001, "t": 0.5, "status": "pass"}], **base)
    assert clean["status"] == "clean"
    confounded = identification_referee(rival_results=[{"name": "size", "residual_alpha": -0.01, "t": 3.0, "status": "fail"}], **base)
    assert confounded["status"] == "confounded"
    untested = identification_referee(rival_results=[], **base)
    assert untested["status"] == "untested"
    none_plan = dict(plan, strategy="none", not_identifiable_reason="no experiment")
    assert identification_referee(rival_results=[], **{**base, "plan": none_plan})["status"] == "not_identifiable"


def test_governance_bundle_roundtrip(tmp_path) -> None:
    bundle = write_governance_fixture(tmp_path)
    check = validate_governance_bundle(bundle, root=tmp_path)
    assert check["ok"] is True
    broken = dict(bundle, contract_ids=["CTR-missing"])
    assert validate_governance_bundle(broken, root=tmp_path)["ok"] is False


def test_program_end_to_end_audit(tmp_path, monkeypatch) -> None:
    from factor_lab.core import config

    monkeypatch.setattr(config, "LAB_ROOT", tmp_path / "factor_lab")
    governance_root = tmp_path / "governance"
    bundle = write_governance_fixture(governance_root)
    program = _program()
    save_program_charter(program, root=tmp_path / "factor_lab" / "alpha" / "programs")
    campaign = create_program_campaign(program_id=program["program_id"], objective="program end-to-end", campaign_id="CAMP-programe2e")
    rng = np.random.default_rng(2)
    returns = 0.003 + rng.normal(0, 0.01, 120)
    rivals = [
        {"name": "size", "residual_alpha": 0.001, "t": 0.5, "status": "pass"},
        {"name": "value", "residual_alpha": 0.0, "t": 0.2, "status": "pass"},
    ]
    package = build_experiment_package(
        program=program,
        governance_bundle={**bundle, "root": str(governance_root)},
        period_returns=returns,
        rival_results=rivals,
        placebo_pvalue=0.4,
        tracking_error_annualized=0.02,
        rope=0.01,
        n_trials=10,
        horizon=20,
    )
    write_experiment_package(campaign["campaign_id"], package)
    from factor_lab.alpha.protocol_audit import audit_campaign
    from factor_lab.alpha.preflight import preflight

    audit = audit_campaign(campaign["campaign_id"])
    assert audit["ok"] is True, audit["issues"]
    assert audit_campaign(campaign["campaign_id"])["schema"] == "factor_lab.alpha.protocol_audit.v1"
    check = preflight(campaign["campaign_id"])
    assert check["schema"] == "factor_lab.alpha.preflight.v1"
    assert check["ok"] is True, check["issues"]

    # Promotion without a clean replication must be rejected by the audit.
    evidence_path = tmp_path / "factor_lab" / "alpha" / "campaigns" / campaign["campaign_id"] / "team" / "evidence_card.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["decision"] = "promote"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    assert audit_campaign(campaign["campaign_id"])["ok"] is False


def test_replication_calibration_and_program_memory(tmp_path, monkeypatch) -> None:
    from factor_lab.core import config
    from factor_lab.alpha.calibration import run_calibration
    from factor_lab.alpha.program_memory import build_program_context, record_experiment
    from factor_lab.alpha.referees import portfolio_referee
    from factor_lab.alpha.program_replication import replication_referee
    from factor_lab.alpha.program_store import list_programs, save_program_charter

    monkeypatch.setattr(config, "LAB_ROOT", tmp_path / "factor_lab")
    program = _program("PROG-memory")
    save_program_charter(program)
    assert [row["program_id"] for row in list_programs()] == ["PROG-memory"]
    rng = np.random.default_rng(3)
    returns = list(0.002 + rng.normal(0, 0.01, 100))
    replication = replication_referee(returns, experiment_id="EXP-r", hidden=list(range(0, 25)))
    assert replication["schema"] == "factor_lab.alpha.replication.v1"
    assert replication["status"] in {"pass", "fail"}
    portfolio = portfolio_referee(returns, experiment_id="EXP-p", turnover=0.1)
    assert 0.0 <= portfolio["dsr"] <= 1.0
    state = record_experiment(
        "PROG-memory",
        experiment_id="EXP-r",
        decision="grey",
        evidence={
            "metrics": {"annualized_net_excess": 0.02},
            "posterior": 0.7,
            "pbo": 0.2,
            "identification": {"status": "clean"},
            "replication": {"status": "pass"},
        },
        calibration={"status": "pass"},
    )
    assert state["last_experiment_id"] == "EXP-r"
    context = build_program_context("PROG-memory")
    assert context["experiments"][0]["experiment_id"] == "EXP-r"
    calibration = run_calibration(n_known=2, n_null=2, n_periods=80, seed=1)
    assert "false_rejection" in calibration and "false_discovery" in calibration
    assert calibration["schema"] == "factor_lab.alpha.calibration.v1"


def test_long_only_adapter_exposes_calibrated_period_returns() -> None:
    import pandas as pd
    from factor_lab.alpha.compiler import AlphaContext
    from factor_lab.alpha.program_adapter import period_returns_from_expression

    rng = np.random.default_rng(9)
    dates = pd.bdate_range("2023-01-02", periods=220)
    columns = [f"{index:06d}" for index in range(30)]
    returns = pd.DataFrame(rng.normal(0.0005, 0.018, (220, 30)), index=dates, columns=columns)
    close = 10.0 * (1.0 + returns).cumprod()
    volume = pd.DataFrame(rng.lognormal(13, 0.5, (220, 30)), index=dates, columns=columns)
    context = AlphaContext.from_fields(
        {
            "close": close,
            "open": close * 1.001,
            "high": close * 1.01,
            "low": close * 0.99,
            "volume": volume,
            "amount": volume * close,
            "returns": close.pct_change(fill_method=None),
        },
        close=close,
    )
    payload = period_returns_from_expression("rank(close)", context, horizon=20)
    assert payload["schema"] == "factor_lab.alpha.period_evidence.v1"
    assert len(payload["period_returns"]) == payload["metrics"]["n_dates"]
    assert all(isinstance(value, float) for value in payload["period_returns"])


def test_adapter_series_flows_into_program_audit(tmp_path, monkeypatch) -> None:
    import pandas as pd
    from factor_lab.alpha.compiler import AlphaContext
    from factor_lab.core import config
    from factor_lab.alpha.program_adapter import period_returns_from_expression
    from factor_lab.alpha.protocol_audit import audit_campaign
    from factor_lab.alpha.program_pipeline import build_experiment_package, create_program_campaign, write_experiment_package, write_governance_fixture
    from factor_lab.alpha.program_store import save_program_charter

    monkeypatch.setattr(config, "LAB_ROOT", tmp_path / "factor_lab")
    governance_root = tmp_path / "governance"
    bundle = write_governance_fixture(governance_root)
    program = _program("PROG-adapter-e2e")
    save_program_charter(program)
    campaign = create_program_campaign(program_id=program["program_id"], objective="adapter program e2e", campaign_id="CAMP-programadapter")
    rng = np.random.default_rng(12)
    dates = pd.bdate_range("2023-01-02", periods=240)
    columns = [f"{index:06d}" for index in range(40)]
    returns = pd.DataFrame(rng.normal(0.0005, 0.018, (240, 40)), index=dates, columns=columns)
    close = 10.0 * (1.0 + returns).cumprod()
    volume = pd.DataFrame(rng.lognormal(13, 0.5, (240, 40)), index=dates, columns=columns)
    context = AlphaContext.from_fields(
        {
            "close": close,
            "open": close * 1.001,
            "high": close * 1.01,
            "low": close * 0.99,
            "volume": volume,
            "amount": volume * close,
            "returns": close.pct_change(fill_method=None),
        },
        close=close,
    )
    evidence = period_returns_from_expression("rank(close)", context, horizon=20)
    package = build_experiment_package(
        program=program,
        governance_bundle={**bundle, "root": str(governance_root)},
        period_returns=evidence["period_returns"],
        rival_results=[
            {"name": "size", "residual_alpha": 0.0, "t": 0.2, "status": "pass"},
            {"name": "value", "residual_alpha": 0.0, "t": 0.1, "status": "pass"},
        ],
        placebo_pvalue=0.5,
        replication_status="pass",
        tracking_error_annualized=0.02,
        rope=0.01,
        n_trials=5,
        horizon=20,
    )
    write_experiment_package(campaign["campaign_id"], package)
    audit = audit_campaign(campaign["campaign_id"])
    assert audit["ok"] is True, audit["issues"]
    assert evidence["metrics"]["n_dates"] > 0
    assert len(evidence["period_returns"]) == evidence["metrics"]["n_dates"]


def test_referee_calibration_passes_design_regime() -> None:
    from factor_lab.alpha.calibration import run_calibration

    result = run_calibration(n_known=20, n_null=20, seed=20261115)
    assert result["schema"] == "factor_lab.alpha.calibration.v1"
    assert result["design"]["implied_information_ratio"] == 1.0
    assert result["power_curve"]
    assert result["status"] in {"pass", "warn"}
