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
