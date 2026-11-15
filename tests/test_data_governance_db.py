"""DB governance repository and migration contract tests (no live DB required)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from data_interface.governance_db import GovernanceRepository
from data_interface.governance_migration import DATASETS, _split_ddl, contract_id_for


class _FakeClient:
    def __init__(self) -> None:
        self.contract = {
            "CTR-1": (
                "CTR-1",
                "market.close",
                1,
                "active",
                "market",
                "platform",
                json.dumps({"fields": {"close": {"type": "float64", "pit": "daily_adjusted", "source": "ohlcv_1d.close"}}, "source_table": "ohlcv_1d", "source_column": "close"}),
                json.dumps({"mode": "point_in_time"}),
                json.dumps({"coverage_required": 0.9}),
                json.dumps({"class": "internal"}),
            )
        }

    def query(self, sql: str, params=None, *, fetch_all: bool = True):
        if "FROM data_contract" in sql:
            return self.contract.get(params[0])
        if "FROM dataset_snapshot" in sql:
            if params[0] != "SNP-market-v1":
                return None
            return ("SNP-market-v1", "market", "sha256:x", datetime(2016, 1, 4), datetime(2025, 10, 31), '["CTR-1"]', "UNI-platform-v1", None, "warn")
        if "FROM data_universe_policy" in sql:
            return ("UNI-platform-v1", "platform", json.dumps({"universe_id": "UNI-platform-v1"}), "active")
        if "FROM data_quality_run" in sql:
            return [("SNP-market-v1", "market", "rows", 100.0, 1.0, "pass")]
        if "FROM data_lineage_edge" in sql:
            return [("LIN-1", "ohlcv_1d", "market.close", "exposes_field")]
        raise AssertionError(sql)


def test_contract_ids_and_ddl_are_deterministic() -> None:
    assert contract_id_for("market.close") == contract_id_for("market.close")
    assert contract_id_for("market.close") != contract_id_for("market.open")
    ddl = _split_ddl((Path("data_interface/sql/data_governance.sql")).read_text(encoding="utf-8"))
    assert any("data_contract" in statement for statement in ddl)
    assert any("data_universe_policy" in statement for statement in ddl)
    assert any("data_incident" in statement for statement in ddl)
    assert {"market", "fundamental", "flow", "concept", "events", "factor"} <= set(DATASETS)


def test_db_repository_validates_bundle() -> None:
    repository = GovernanceRepository(_FakeClient())
    bundle = {
        "contract_ids": ["CTR-1"],
        "snapshot_id": "SNP-market-v1",
        "universe_policy_id": "UNI-platform-v1",
        "quality_run_id": "DQ-market-v1",
        "lineage_id": "LIN-market-v1",
    }
    report = repository.validate_bundle(bundle)
    assert report["ok"] is True, report["issues"]
    assert report["root"] == "db:questdb"
    assert report["contracts"] == 1
    broken = dict(bundle, snapshot_id="SNP-missing")
    assert repository.validate_bundle(broken)["ok"] is False


class _FakeVaultClient:
    def __init__(self) -> None:
        self.logs = []

    def query(self, sql: str, params=None, *, fetch_all: bool = True):
        if "FROM data_hidden_slice" in sql:
            return ("HSL-market-v1", "market", "SNP-market-v1", 11, 0.25, None, None, "ACC-hidden-replication-v1", "sha256:x", "active")
        if "FROM data_access_policy" in sql:
            return ("ACC-hidden-replication-v1", "hidden:platform", "hidden-replication-referee", "read", "platform", '{"aggregate_only":true}')
        if "FROM data_hidden_access_log" in sql:
            return list(self.logs) if self.logs else []
        raise AssertionError(sql)

    def execute(self, sql: str, params=None):
        self.logs.append((params[1], params[6], params[7], params[8], params[0]))
        return True


def test_hidden_replication_vault_is_aggregate_only_and_authorized() -> None:
    from data_interface.hidden_replication import HiddenReplicationError, HiddenReplicationVault

    client = _FakeVaultClient()
    vault = HiddenReplicationVault(client)
    returns = [0.001 * ((index % 7) - 3) for index in range(120)]
    result = vault.evaluate(
        returns,
        slice_id="HSL-market-v1",
        actor="hidden-replication-referee",
        experiment_id="EXP-vault",
        horizon=20,
    )
    assert result["status"] in {"pass", "fail"}
    assert result["access_id"]
    assert "indices" not in result
    assert all("annualized_mean" in row for row in result["results"])
    access = vault.verify_access("HSL-market-v1", experiment_id="EXP-vault")
    assert access["ok"] is True
    try:
        vault.evaluate(returns, slice_id="HSL-market-v1", actor="research-agent", experiment_id="EXP-denied")
    except HiddenReplicationError:
        pass
    else:
        raise AssertionError("unauthorized actor must be denied")
