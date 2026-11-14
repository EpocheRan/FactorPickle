# Program protocol v3

`factor_lab.alpha.v3` implements program-level research decisions on top of the
existing campaign controller.  The model-facing team still proposes; only
deterministic referees decide.

## Modules

```text
schemas.py      artifact schemas + validators
store.py        program charters, campaign artifacts, program state
referees.py     feasibility / inference / identification / portfolio / governance
replication.py  hidden-partition replication
calibration.py  known-alpha and null synthetic-world calibration
memory.py       compact program context
pipeline.py     end-to-end artifact assembly for deterministic runs
audit.py        protocol audit v3
preflight.py    preflight checks for v3 campaigns
```

## Artifacts

A campaign stores its v3 evidence under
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
python -m factor_lab alpha v3-calibration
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

- v3 is not a second research runtime and does not bypass the campaign team.
- A Gate pass or point estimate is never a promotion.
- Promotion requires clean identification, hidden replication, calibrated
  inference and (for deployment) portfolio evidence.
- JSON artifacts are evidence; the platform database is the runtime catalog
  control plane.
