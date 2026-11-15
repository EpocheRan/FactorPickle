# Platform data governance

Data governance is a platform capability.  FactorLab, backtest, research,
portfolio and trading are consumers; none of them owns a private definition of
PIT, universe or quality.

## Control plane

The runtime source of truth is the platform database:

```text
data_catalog        field identity / definition / source / owner / access
data_contract       versioned schema + PIT + quality + access policy
dataset_snapshot    hash / window / contract versions / universe policy
data_quality_run    coverage / freshness / consistency / anomaly results
data_lineage_edge   field -> factor -> strategy -> portfolio
data_access_policy  roles, licensing, redistribution
data_incident       change / backfill / restatement / impact
```

`basic_data_catalog` remains the field identity directory.  `asset_catalog` is a
view over basic and custom assets; it is a discovery surface, not a contract or
quality store.

## Contract-as-code

Declarative contracts may live in Git for review and CI:

```text
data_governance/contracts/<contract_id>.json
data_governance/universes/<policy_id>.json
```

They are published into the database and must not be read as a second runtime
catalog.  Generated `snapshot.json`, `quality_report.json`, `lineage.json` and
`evidence_card.json` are immutable evidence.

## Consumer API

All consumers read through `data_interface` and bind:

```text
contract_id
snapshot_id
universe_policy_id
quality_run_id
lineage_id
```

A governance bundle is validated by
`data_interface.governance.validate_governance_bundle`.  A missing or failed
bundle invalidates the experiment for promotion.

## Rules

- No direct QuestDB/SQL access from Alpha modules.
- No consumer-local PIT or universe copy.
- JSON is contract/evidence, not the live catalog.
- A field without a contract cannot enter research, backtest or strategy.
- Restatements and backfills require an incident record and impact analysis.
- Hidden replication slices are separate from the locked forward holdout.


## Live control plane

The control-plane tables are migrated with:

```powershell
python -m data_interface.governance_migration
```

The migration is idempotent: it creates missing tables, backfills field
contracts from `basic_data_catalog`, materialises domain snapshots and quality
runs, writes lineage/access records and records a migration incident.

`data_interface/governance_db.py` is the DB read path:
`GovernanceRepository.validate_bundle` reads contracts, snapshots, universe
policy, quality and lineage from QuestDB. Program audit/preflight use this
repository when the bundle has no file root; tests and contract-as-code review
can still use the file-backed path.


## Hidden replication access

Hidden slices are control-plane objects, not returned index lists:

```text
data_hidden_slice        slice metadata: dataset, snapshot, seed, fraction, policy
data_hidden_access_log   actor, experiment, result hash, status
```

`data_interface/hidden_replication.py` exposes an aggregate-only vault. The
`hidden-replication-referee` role is authorized by
`ACC-hidden-replication-v1`; an optional
`FACTORPICKLE_HIDDEN_REPLICATION_TOKEN` provides process-level capability
enforcement. Program audit verifies the access log before accepting a hidden
replication result.
