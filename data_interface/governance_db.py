"""DB-backed platform governance repository.

The repository is the runtime read path used by program audit/preflight.  It
queries the control-plane tables created by
``data_interface.governance_migration`` and validates a bundle against the
same schemas as the contract-as-code fixtures.
"""

from __future__ import annotations

import json
from typing import Any

from data_interface.common.questdb_client import QuestDBClient
from data_interface.governance import (
    CONTRACT_SCHEMA,
    LINEAGE_SCHEMA,
    QUALITY_SCHEMA,
    SNAPSHOT_SCHEMA,
    validate_contract,
    validate_lineage,
    validate_quality,
    validate_snapshot,
)

DATA_GOVERNANCE_SCHEMA = "factor_lab.alpha.data_governance_report.v1"


def _loads(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:  # noqa: BLE001
        return default


class GovernanceRepository:
    def __init__(self, client: QuestDBClient | None = None) -> None:
        self._client = client

    @property
    def client(self) -> QuestDBClient:
        if self._client is None:
            self._client = QuestDBClient()
        return self._client

    def _one(self, sql: str, params: tuple[Any, ...]) -> Any:
        return self.client.query(sql, params, fetch_all=False)

    def load_contract(self, contract_id: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT contract_id,asset_id,version,status,domain,owner,schema_json,pit_json,quality_json,access_json "
            "FROM data_contract WHERE contract_id = %s AND status = 'active' ORDER BY version DESC LIMIT 1",
            (contract_id,),
        )
        if not row:
            return None
        schema = _loads(row[6], {})
        return {
            "schema": CONTRACT_SCHEMA,
            "contract_id": str(row[0]),
            "asset_id": str(row[1]),
            "version": int(row[2]),
            "status": str(row[3]),
            "domain": str(row[4] or ""),
            "owner": str(row[5] or ""),
            "fields": schema.get("fields") or {},
            "source_table": schema.get("source_table"),
            "source_column": schema.get("source_column"),
            "pit": _loads(row[7], {}),
            "quality": _loads(row[8], {}),
            "access": _loads(row[9], {}),
        }

    def load_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT snapshot_id,dataset,hash,window_start,window_end,contract_ids,universe_id,coverage,status "
            "FROM dataset_snapshot WHERE snapshot_id = %s LIMIT 1",
            (snapshot_id,),
        )
        if not row:
            return None
        return {
            "schema": SNAPSHOT_SCHEMA,
            "snapshot_id": str(row[0]),
            "dataset": str(row[1]),
            "hash": str(row[2]),
            "window": {"start": str(row[3]), "end": str(row[4])},
            "contract_ids": list(_loads(row[5], [])),
            "universe_policy_id": str(row[6]),
            "coverage": None if row[7] is None else float(row[7]),
            "status": str(row[8]),
        }

    def load_universe(self, universe_id: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT universe_id,name,policy_json,status FROM data_universe_policy WHERE universe_id = %s AND status = 'active' LIMIT 1",
            (universe_id,),
        )
        if not row:
            return None
        payload = _loads(row[2], {})
        payload.setdefault("universe_id", str(row[0]))
        payload.setdefault("name", str(row[1]))
        payload.setdefault("status", str(row[3]))
        return payload

    def load_quality(self, run_id: str) -> dict[str, Any] | None:
        rows = self.client.query(
            "SELECT snapshot_id,asset_id,metric,value,threshold,status FROM data_quality_run WHERE run_id = %s ORDER BY asset_id,metric",
            (run_id,),
        ) or []
        if not rows:
            return None
        rank = {"pass": 0, "warn": 1, "fail": 2}
        statuses = [str(row[5]) for row in rows]
        status = max(statuses, key=lambda item: rank.get(item, 2))
        return {
            "schema": QUALITY_SCHEMA,
            "run_id": str(run_id),
            "snapshot_id": str(rows[0][0]),
            "status": status,
            "metrics": {
                f"{row[1]}.{row[2]}": None if row[3] is None else float(row[3])
                for row in rows
            },
            "checks": [
                {"asset_id": row[1], "metric": row[2], "value": row[3], "threshold": row[4], "status": row[5]}
                for row in rows
            ],
        }

    def load_lineage(self, lineage_id: str) -> dict[str, Any] | None:
        rows = self.client.query(
            "SELECT edge_id,source_asset,target_asset,relation FROM data_lineage_edge WHERE run_id = %s ORDER BY edge_id",
            (lineage_id,),
        ) or []
        if not rows:
            return None
        return {
            "schema": LINEAGE_SCHEMA,
            "lineage_id": str(lineage_id),
            "edges": [
                {"edge_id": row[0], "source": row[1], "target": row[2], "relation": row[3]}
                for row in rows
            ],
        }

    def bundle_for_dataset(self, dataset: str) -> dict[str, Any]:
        version = "v2" if dataset == "factor" else "v1"
        snapshot_id = f"SNP-{dataset}-{version}"
        snapshot = self.load_snapshot(snapshot_id)
        if snapshot is None:
            raise ValueError(f"snapshot not found in DB: {snapshot_id}")
        return {
            "contract_ids": list(snapshot.get("contract_ids") or []),
            "snapshot_id": snapshot_id,
            "universe_policy_id": snapshot.get("universe_policy_id") or "UNI-platform-v1",
            "quality_run_id": f"DQ-{dataset}-{version}",
            "lineage_id": f"LIN-{dataset}-{version}",
        }

    def validate_bundle(self, bundle: dict[str, Any]) -> dict[str, Any]:
        issues: list[str] = []
        contracts = []
        for contract_id in bundle.get("contract_ids") or []:
            payload = self.load_contract(str(contract_id))
            if payload is None:
                issues.append(f"contract not found: {contract_id}")
                continue
            issues.extend(validate_contract(payload))
            contracts.append(payload)
        snapshot = self.load_snapshot(str(bundle.get("snapshot_id") or ""))
        if snapshot is None:
            issues.append(f"snapshot not found: {bundle.get('snapshot_id')}")
        else:
            issues.extend(validate_snapshot(snapshot))
        universe = self.load_universe(str(bundle.get("universe_policy_id") or ""))
        if universe is None:
            issues.append(f"universe policy not found: {bundle.get('universe_policy_id')}")
        quality = self.load_quality(str(bundle.get("quality_run_id") or ""))
        if quality is None:
            issues.append(f"quality run not found: {bundle.get('quality_run_id')}")
        else:
            issues.extend(validate_quality(quality))
            if str(quality.get("status")) == "fail":
                issues.append("quality status is fail")
        lineage = self.load_lineage(str(bundle.get("lineage_id") or ""))
        if lineage is None:
            issues.append(f"lineage not found: {bundle.get('lineage_id')}")
        else:
            issues.extend(validate_lineage(lineage))
        return {
            "schema": DATA_GOVERNANCE_SCHEMA,
            "ok": not issues,
            "issues": issues,
            "root": "db:questdb",
            "bundle": dict(bundle),
            "status": "pass" if not issues else "fail",
            "contracts": len(contracts),
        }
