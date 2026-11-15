# Program protocol

Program-level research decisions are implemented directly under `factor_lab/alpha/`, on top of the campaign controller.  The model-facing team still proposes; only
deterministic referees decide.

## Modules

```text
program_schema.py       artifact schemas + validators
program_store.py        program charters, campaign artifacts, program state
referees.py             feasibility / inference / identification / portfolio / governance
program_replication.py  hidden-partition replication
calibration.py          known-alpha and null synthetic-world calibration
program_memory.py       compact program context
program_pipeline.py     end-to-end artifact assembly for deterministic runs
protocol_audit.py       program protocol audit
preflight.py            preflight checks for program campaigns
program_adapter.py      calibrated long-only period evidence
```

## Artifacts

A campaign stores its program evidence under
`output/factor_lab/alpha/campaigns/<campaign_id>/team/`:

```text
experiment_card.json
feasibility.json
decision_rule.json
inference_plan.json
identification_plan.json
replication.json
representation_plan.json
portfolio_mandate.json       (deployment track only)
data_governance.json
evidence_card.json
calibration.json
```

The program charter and state live under
`output/factor_lab/alpha/programs/<program_id>/`:

```text
program_charter.json
state.json
```

## Commands

```powershell
python -m factor_lab alpha program --program-action create --program-file program.json
python -m factor_lab alpha program --program-action show --program-id PROG-...
python -m factor_lab alpha program --program-action state --program-id PROG-...
python -m factor_lab alpha program --program-action context --program-id PROG-...
python -m factor_lab alpha program --program-action audit --program-id PROG-... --campaign-id CAMP-...
python -m factor_lab alpha campaign --objective "..." --program-id PROG-... --track discovery
python -m factor_lab alpha campaign-audit --campaign-id CAMP-...
python -m factor_lab alpha campaign-preflight --campaign-id CAMP-...
python -m factor_lab alpha calibration
```

## Deterministic decisions

- **FeasibilityReferee**: MDE vs ROPE; an underpowered experiment cannot enter
  promotion.
- **InferenceReferee**: raw-return block bootstrap CI, DSR, CSCV PBO,
  posterior approximation, MDE.
- **IdentificationReferee**: strongest rival, placebo, hidden replication and
  sign consistency; statuses are `clean`, `confounded`, `untested`,
  `not_identifiable`.
- **PortfolioReferee**: portfolio DSR/PBO, capacity, turnover and CI for the
  deployment track.
- **Data governance gate**: platform contracts, snapshot hash, universe policy,
  quality run and lineage must be present and valid; FactorLab is a consumer.

## Boundaries

- the program protocol is not a second research runtime and does not bypass the campaign team.
- A Gate pass or point estimate is never a promotion.
- Promotion requires clean identification, hidden replication, calibrated
  inference and (for deployment) portfolio evidence.
- JSON artifacts are evidence; the platform database is the runtime catalog
  control plane.


## Hidden replication

`program_replication.replication_referee_from_vault` evaluates a hidden slice
through `data_interface.hidden_replication.HiddenReplicationVault`. The vault
authorizes the referee role, returns aggregate metrics only, and writes an
access-log row. The program audit verifies that access log before accepting a
replication result; the raw hidden indices are never stored in the campaign
artifact.
