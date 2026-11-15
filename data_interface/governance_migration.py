"""One-way, idempotent migration for the platform data-governance control plane.

Run from the repository root:

    python -m data_interface.governance_migration

The migration creates the control-plane tables, backfills field contracts from
``basic_data_catalog``, materialises domain snapshots, quality runs and lineage
edges, and records an access policy + migration incident.  It never changes
existing market/financial tables.

The database is the runtime source of truth; JSON files remain
contract-as-code/evidence for review and tests.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from data_interface.common.questdb_client import QuestDBClient

DDL_PATH = Path(__file__).resolve().parent / "sql" / "data_governance.sql"

DATASETS: dict[str, tuple[str, ...]] = {
    "market": ("ohlcv_1d", "trading_days", "stock_basic_info", "index_weight", "stk_limit", "suspend_d"),
    "fundamental": ("fin_report_meta", "fin_income_statement", "fin_balance_sheet", "fin_cash_flow", "fin_valuation_daily"),
    "flow": ("moneyflow_daily", "margin_detail", "block_trade", "top_list"),
    "concept": ("concept_board_dim", "concept_board_daily", "concept_member_snapshot", "concept_classification"),
    "events": ("announcement", "forecast", "express", "namechange", "repurchase", "stk_holdernumber"),
    "factor": ("custom_factor_registry", "custom_factor_value_daily", "custom_factor_value_latest"),
}

WINDOW_START = datetime(2016, 1, 4)
WINDOW_END = datetime(2025, 10, 31)
MIGRATION_TIMESTAMP = datetime(2026, 11, 15)
DATASET_VERSION = {"factor": "v2"}


def _now() -> datetime:
    return MIGRATION_TIMESTAMP


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _loads(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:  # noqa: BLE001
        return default


def _hash(*parts: Any) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def contract_id_for(basic_id: str) -> str:
    return "CTR-" + hashlib.sha256(str(basic_id).encode("utf-8")).hexdigest()[:16]


def _split_ddl(sql: str) -> list[str]:
    statements: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        current.append(line)
        if stripped.endswith(";"):
            statement = "\n".join(current).strip()
            if statement:
                statements.append(statement.rstrip(";"))
            current = []
    if current:
        statements.append("\n".join(current).strip().rstrip(";"))
    return statements


def apply_schema(client: QuestDBClient) -> list[str]:
    applied: list[str] = []
    ddl = DDL_PATH.read_text(encoding="utf-8")
    for statement in _split_ddl(ddl):
        first = statement.splitlines()[0].strip()
        table = first.split("IF NOT EXISTS", 1)[-1].strip().split()[0].strip('"')
        if not client.execute_ddl(statement):
            raise RuntimeError(f"DDL failed for {table}")
        applied.append(table)
    return applied


def _existing_ids(client: QuestDBClient, table: str, column: str) -> set[str]:
    try:
        rows = client.query(f'SELECT DISTINCT "{column}" FROM "{table}"') or []
        return {str(row[0]) for row in rows if row and row[0] is not None}
    except Exception:  # noqa: BLE001 - empty/missing table is treated as no rows
        return set()


def _catalog_rows(client: QuestDBClient) -> list[dict[str, Any]]:
    rows = client.query(
        "SELECT basic_id,name,category,source,source_table,source_column,data_type,freq,pit,unit,description,status "
        "FROM basic_data_catalog"
    ) or []
    return [
        {
            "basic_id": str(row[0]),
            "name": str(row[1] or ""),
            "category": str(row[2] or "other"),
            "source": str(row[3] or "questdb"),
            "source_table": str(row[4]),
            "source_column": str(row[5]),
            "data_type": str(row[6] or "object"),
            "freq": str(row[7] or ""),
            "pit": str(row[8] or "unknown"),
            "unit": None if row[9] is None else str(row[9]),
            "description": str(row[10] or ""),
            "status": str(row[11] or "active"),
        }
        for row in rows
    ]


def _table_counts(client: QuestDBClient) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in sorted({table for tables in DATASETS.values() for table in tables}):
        try:
            row = client.query(f'SELECT count() FROM "{table}"', fetch_all=False)
            counts[table] = int(row[0]) if row else 0
        except Exception:  # noqa: BLE001
            counts[table] = 0
    return counts


FACTOR_FIELDS = (
    "factor_id", "name", "category", "subcategory", "source_dataset", "source_vendor",
    "source_fields", "freq", "window", "lag", "value_kind", "update_mode", "unit",
    "direction", "price_basis", "dependencies", "warmup", "formula", "enabled", "materialization",
)


def factor_catalog_rows() -> list[dict[str, Any]]:
    rows = []
    for column in FACTOR_FIELDS:
        basic_id = f"custom_factor_registry.{column}"
        rows.append(
            {
                "basic_id": basic_id,
                "name": column,
                "category": "factor",
                "source": "questdb",
                "source_table": "custom_factor_registry",
                "source_column": column,
                "data_type": "object",
                "freq": "1d",
                "pit": "factor registry metadata; PIT by updated_at",
                "unit": None,
                "description": "Factor asset registry field.",
                "status": "active",
            }
        )
    return rows


def seed_contracts(client: QuestDBClient, catalog: list[dict[str, Any]]) -> int:
    existing = _existing_ids(client, "data_contract", "contract_id")
    now = _now()
    rows = []
    for item in catalog:
        if item["status"] != "active" or item["basic_id"] in existing:
            continue
        contract_id = contract_id_for(item["basic_id"])
        if contract_id in existing:
            continue
        fields = {
            item["source_column"]: {
                "type": item["data_type"],
                "pit": item["pit"],
                "source": f'{item["source_table"]}.{item["source_column"]}',
                "unit": item["unit"],
            }
        }
        schema = {"fields": fields, "source_table": item["source_table"], "source_column": item["source_column"]}
        pit = {
            "mode": "point_in_time",
            "description": item["pit"],
            "knowledge_source": f'{item["source_table"]}.ts',
        }
        quality = {"coverage_required": 0.90, "freshness": item["freq"] or "daily", "tier": "standard"}
        access = {"class": "internal", "license": "platform", "redistribution": "forbidden"}
        rows.append(
            (
                now,
                contract_id,
                item["basic_id"],
                1,
                "active",
                item["category"],
                item["source"],
                _json(schema),
                _json(pit),
                _json(quality),
                _json(access),
                WINDOW_START,
                None,
            )
        )
        existing.add(contract_id)
    if rows:
        client.execute_many(
            'INSERT INTO data_contract (updated_at,contract_id,asset_id,version,status,domain,owner,schema_json,pit_json,quality_json,access_json,valid_from,valid_to) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_universe(client: QuestDBClient) -> bool:
    existing = _existing_ids(client, "data_universe_policy", "universe_id")
    if "UNI-platform-v1" in existing:
        return False
    now = _now()
    policy = {
        "schema": "factor_lab.alpha.universe_policy.v1",
        "universe_id": "UNI-platform-v1",
        "name": "platform-research-universe",
        "rules": {
            "min_list_days": 60,
            "exclude_st": True,
            "exclude_suspended": True,
            "min_float_mv": 0,
        },
    }
    client.execute(
        'INSERT INTO data_universe_policy (updated_at,universe_id,name,policy_json,status) VALUES (%s,%s,%s,%s,%s)',
        (now, "UNI-platform-v1", "platform-research-universe", _json(policy), "active"),
    )
    return True


def seed_snapshots(client: QuestDBClient, catalog: list[dict[str, Any]], counts: dict[str, int]) -> dict[str, str]:
    existing = _existing_ids(client, "dataset_snapshot", "snapshot_id")
    now = _now()
    snapshot_ids: dict[str, str] = {}
    for dataset, tables in DATASETS.items():
        version = DATASET_VERSION.get(dataset, "v1")
        snapshot_id = f"SNP-{dataset}-{version}"
        snapshot_ids[dataset] = snapshot_id
        contract_ids = [
            contract_id_for(item["basic_id"])
            for item in catalog
            if item["source_table"] in tables and item["status"] == "active"
        ]
        digest = _hash(dataset, [(table, counts.get(table, 0)) for table in tables], WINDOW_START, WINDOW_END)
        total_rows = sum(counts.get(table, 0) for table in tables)
        coverage = None
        client.execute(
            'INSERT INTO dataset_snapshot (created_at,snapshot_id,dataset,hash,window_start,window_end,contract_ids,universe_id,coverage,status) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                now,
                snapshot_id,
                dataset,
                f"sha256:{digest}",
                WINDOW_START,
                WINDOW_END,
                _json(contract_ids),
                "UNI-platform-v1",
                coverage,
                "warn" if total_rows else "fail",
            ),
        )
    return snapshot_ids


def seed_quality(client: QuestDBClient, counts: dict[str, int], snapshot_ids: dict[str, str]) -> int:
    run_ids = {f"DQ-{dataset}-{DATASET_VERSION.get(dataset, 'v1')}" for dataset in DATASETS}
    existing = _existing_ids(client, "data_quality_run", "run_id")
    now = _now()
    rows = []
    for dataset, tables in DATASETS.items():
        run_id = f"DQ-{dataset}-{DATASET_VERSION.get(dataset, 'v1')}"
        if run_id in existing:
            continue
        snapshot_id = snapshot_ids[dataset]
        total = sum(counts.get(table, 0) for table in tables)
        present = sum(1 for table in tables if counts.get(table, 0) > 0)
        for metric, value, threshold, status in (
            ("tables_present", float(present), float(len(tables)), "pass" if present == len(tables) else "warn"),
            ("rows", float(total), 1.0, "pass" if total > 0 else "fail"),
        ):
            rows.append((now, run_id, snapshot_id, dataset, metric, value, threshold, status, _json({"tables": list(tables)})))
    if rows:
        client.execute_many(
            'INSERT INTO data_quality_run (checked_at,run_id,snapshot_id,asset_id,metric,value,threshold,status,details) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_lineage(client: QuestDBClient, catalog: list[dict[str, Any]], snapshot_ids: dict[str, str]) -> int:
    existing = _existing_ids(client, "data_lineage_edge", "edge_id")
    now = _now()
    rows = []
    for dataset, tables in DATASETS.items():
        run_id = f"LIN-{dataset}-{DATASET_VERSION.get(dataset, 'v1')}"
        for index, item in enumerate(item for item in catalog if item["source_table"] in tables):
            edge_id = f"LIN-{dataset}-{DATASET_VERSION.get(dataset, 'v1')}-{index:04d}"
            if edge_id in existing:
                continue
            rows.append((now, edge_id, item["source_table"], item["basic_id"], "exposes_field", run_id))
    if rows:
        client.execute_many(
            'INSERT INTO data_lineage_edge (created_at,edge_id,source_asset,target_asset,relation,run_id) '
            "VALUES (%s,%s,%s,%s,%s,%s)",
            rows,
        )
    return len(rows)


HIDDEN_SLICE_SEEDS = {
    "market": 11,
    "fundamental": 12,
    "flow": 13,
    "concept": 14,
    "events": 15,
    "factor": 16,
}


def seed_hidden_slices(client: QuestDBClient, snapshot_ids: dict[str, str]) -> int:
    existing = _existing_ids(client, "data_hidden_slice", "slice_id")
    now = _now()
    rows = []
    for dataset, seed in HIDDEN_SLICE_SEEDS.items():
        slice_id = f"HSL-{dataset}-v1"
        if slice_id in existing:
            continue
        snapshot_id = snapshot_ids[dataset]
        content_hash = _hash("hidden-replication", dataset, snapshot_id, seed)
        rows.append(
            (
                now,
                slice_id,
                dataset,
                snapshot_id,
                int(seed),
                0.25,
                WINDOW_START,
                WINDOW_END,
                "ACC-hidden-replication-v1",
                f"sha256:{content_hash}",
                "active",
            )
        )
    if rows:
        client.execute_many(
            'INSERT INTO data_hidden_slice (created_at,slice_id,dataset,snapshot_id,seed,fraction,window_start,window_end,policy_id,content_hash,status) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_hidden_access_policy(client: QuestDBClient) -> bool:
    existing = _existing_ids(client, "data_access_policy", "policy_id")
    if "ACC-hidden-replication-v1" in existing:
        return False
    now = _now()
    client.execute(
        'INSERT INTO data_access_policy (updated_at,policy_id,asset_id,role,permission,license,constraints) '
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (
            now,
            "ACC-hidden-replication-v1",
            "hidden:platform",
            "hidden-replication-referee",
            "read",
            "platform",
            '{"scope":"hidden-replication","raw_rows":"denied","aggregate_only":true}',
        ),
    )
    return True


def seed_access(client: QuestDBClient, catalog: list[dict[str, Any]]) -> int:
    existing = _existing_ids(client, "data_access_policy", "policy_id")
    now = _now()
    rows = []
    for category in sorted({item["category"] for item in catalog}):
        policy_id = f"ACC-{category}-v1"
        if policy_id in existing:
            continue
        rows.append((now, policy_id, f"domain:{category}", "research", "read", "platform", '{"redistribution":"forbidden"}'))
    if rows:
        client.execute_many(
            'INSERT INTO data_access_policy (updated_at,policy_id,asset_id,role,permission,license,constraints) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            rows,
        )
    return len(rows)


def record_incident(client: QuestDBClient) -> bool:
    incident_id = "INC-governance-migration-20261115"
    existing = _existing_ids(client, "data_incident", "incident_id")
    if incident_id in existing:
        return False
    now = _now()
    client.execute(
        'INSERT INTO data_incident (opened_at,incident_id,kind,asset_id,severity,description,impact,status,closed_at) '
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            now,
            incident_id,
            "migration",
            "platform",
            "info",
            "Backfilled platform governance control plane from basic_data_catalog.",
            "Contracted fields, domain snapshots, quality runs, lineage edges and access policies are now queryable.",
            "closed",
            now,
        ),
    )
    return True


def verify(client: QuestDBClient) -> dict[str, Any]:
    tables = ("data_contract", "data_universe_policy", "dataset_snapshot", "data_hidden_slice", "data_hidden_access_log", "data_quality_run", "data_lineage_edge", "data_access_policy", "data_incident")
    counts: dict[str, int] = {}
    for table in tables:
        try:
            row = client.query(f'SELECT count() FROM "{table}"', fetch_all=False)
            counts[table] = int(row[0]) if row else 0
        except Exception:  # noqa: BLE001
            counts[table] = -1
    return {
        "schema": "factor_lab.alpha.governance_migration_report.v1",
        "ok": all(
            value > 0
            for table, value in counts.items()
            if table != "data_hidden_access_log"
        )
        and counts.get("data_contract", 0) >= 400,
        "counts": counts,
        "datasets": sorted(DATASETS),
    }


def migrate(client: QuestDBClient | None = None) -> dict[str, Any]:
    client = client or QuestDBClient()
    applied = apply_schema(client)
    catalog = _catalog_rows(client) + factor_catalog_rows()
    counts = _table_counts(client)
    contracts = seed_contracts(client, catalog)
    universe = seed_universe(client)
    snapshots = seed_snapshots(client, catalog, counts)
    hidden_slices = seed_hidden_slices(client, snapshots)
    hidden_policy = seed_hidden_access_policy(client)
    quality = seed_quality(client, counts, snapshots)
    lineage = seed_lineage(client, catalog, snapshots)
    access = seed_access(client, catalog)
    incident = record_incident(client)
    report = verify(client)
    report.update(
        {
            "applied_tables": applied,
            "inserted": {
                "contracts": contracts,
                "universe": universe,
                "hidden_slices": hidden_slices,
                "hidden_policy": hidden_policy,
                "quality_rows": quality,
                "lineage_rows": lineage,
                "access_rows": access,
                "incident": incident,
            },
            "snapshots": snapshots,
            "catalog_rows": len(catalog),
        }
    )
    return report


if __name__ == "__main__":
    import sys

    print(json.dumps(migrate(), ensure_ascii=False, indent=2, default=str))
    sys.exit(0)
