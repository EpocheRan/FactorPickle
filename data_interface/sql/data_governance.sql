-- Platform data-governance control plane (QuestDB DDL).
-- basic_data_catalog / asset_catalog remain the field discovery surface.
-- Contracts, snapshots, quality, lineage, access and incidents are versioned.

CREATE TABLE IF NOT EXISTS "data_contract" (
    updated_at   TIMESTAMP,
    contract_id  SYMBOL,
    asset_id     SYMBOL,
    version      INT,
    status       SYMBOL,
    domain       SYMBOL,
    owner        SYMBOL,
    schema_json  STRING,
    pit_json     STRING,
    quality_json STRING,
    access_json  STRING,
    valid_from   TIMESTAMP,
    valid_to     TIMESTAMP
) TIMESTAMP(updated_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(updated_at, contract_id, version);

CREATE TABLE IF NOT EXISTS "data_universe_policy" (
    updated_at   TIMESTAMP,
    universe_id  SYMBOL,
    name         STRING,
    policy_json  STRING,
    status       SYMBOL
) TIMESTAMP(updated_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(updated_at, universe_id);

CREATE TABLE IF NOT EXISTS "dataset_snapshot" (
    created_at     TIMESTAMP,
    snapshot_id    SYMBOL,
    dataset        SYMBOL,
    hash           SYMBOL,
    window_start   TIMESTAMP,
    window_end     TIMESTAMP,
    contract_ids   STRING,
    universe_id    SYMBOL,
    coverage       DOUBLE,
    status         SYMBOL
) TIMESTAMP(created_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(created_at, snapshot_id);

CREATE TABLE IF NOT EXISTS "data_quality_run" (
    checked_at   TIMESTAMP,
    run_id       SYMBOL,
    snapshot_id  SYMBOL,
    asset_id     SYMBOL,
    metric       SYMBOL,
    value        DOUBLE,
    threshold    DOUBLE,
    status       SYMBOL,
    details      STRING
) TIMESTAMP(checked_at) PARTITION BY MONTH WAL
DEDUP UPSERT KEYS(checked_at, run_id, asset_id, metric);

CREATE TABLE IF NOT EXISTS "data_lineage_edge" (
    created_at    TIMESTAMP,
    edge_id       SYMBOL,
    source_asset  SYMBOL,
    target_asset  SYMBOL,
    relation      SYMBOL,
    run_id        SYMBOL
) TIMESTAMP(created_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(created_at, edge_id);

CREATE TABLE IF NOT EXISTS "data_hidden_slice" (
    created_at    TIMESTAMP,
    slice_id      SYMBOL,
    dataset       SYMBOL,
    snapshot_id   SYMBOL,
    seed          INT,
    fraction      DOUBLE,
    window_start  TIMESTAMP,
    window_end    TIMESTAMP,
    policy_id     SYMBOL,
    content_hash  SYMBOL,
    status        SYMBOL
) TIMESTAMP(created_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(created_at, slice_id);

CREATE TABLE IF NOT EXISTS "data_hidden_access_log" (
    accessed_at  TIMESTAMP,
    access_id    SYMBOL,
    slice_id     SYMBOL,
    actor        SYMBOL,
    action       SYMBOL,
    experiment_id SYMBOL,
    status       SYMBOL,
    result_hash  SYMBOL,
    details      STRING
) TIMESTAMP(accessed_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(accessed_at, access_id);

CREATE TABLE IF NOT EXISTS "data_access_policy" (
    updated_at   TIMESTAMP,
    policy_id    SYMBOL,
    asset_id     SYMBOL,
    role         SYMBOL,
    permission   SYMBOL,
    license      STRING,
    constraints  STRING
) TIMESTAMP(updated_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(updated_at, policy_id, asset_id, role);

CREATE TABLE IF NOT EXISTS "data_incident" (
    opened_at     TIMESTAMP,
    incident_id   SYMBOL,
    kind          SYMBOL,
    asset_id      SYMBOL,
    severity      SYMBOL,
    description   STRING,
    impact        STRING,
    status        SYMBOL,
    closed_at     TIMESTAMP
) TIMESTAMP(opened_at) PARTITION BY YEAR WAL
DEDUP UPSERT KEYS(opened_at, incident_id);
