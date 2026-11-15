# Factor Lab workspace

## Documentation contract

All README and documentation files describe only the current implementation.
Never add or preserve historical versions, migration records, old plans,
deleted content, changelogs, superseded designs, or intermediate states.
Git history carries changes. When editing docs, rewrite the current truth
instead of appending "changed", "removed", "old" or "legacy" narratives.
This applies to every README in the repository.

## Alpha engine

The workspace is an Alpha research engine. If the user asks to research
factors or run an Alpha campaign:

1. Read `FACTOR_LAB.md`.
2. Read `factor_lab/alpha/ENGINEERING_CONTRACT.md`; it is binding.
3. Run `python -m factor_lab doctor`.
4. Bootstrap the team: `python -m factor_lab alpha team plan`; use
   `list_agents` and spawn every missing member with `spawn_teammate` and the
   plan prompts; then `list_agents`, `python -m factor_lab alpha team verify`,
   and `python -m factor_lab alpha behavior --behavior-action verify`.
5. **Campaign protocol (mandatory; alpha-program):** every new campaign must delegate model-facing work via shared tasks and `send_message`: a ProgramLead research
   question, an ExperimentBuilder artifact, an EvidenceScout cited discovery step, and
   a RepresentationPlanner decision (plan or explicit falsifiable skip reason). EvidenceExtractor is
   used when external sources need structured extraction. Record task ids and
   teammate outputs under `output/factor_lab/alpha/campaigns/<campaign_id>/team/`.
   A Lead-only research campaign is a protocol violation; the Lead may run
   deterministic services only on teammate outputs (or for a mechanical re-run
   explicitly labeled `protocol: deterministic-maintenance`).
   Program work uses `alpha-program`: a program charter with competing
   hypotheses, an experiment card, data-governance bundle, and the deterministic
   Feasibility / Inference / Identification / Portfolio referees. The modules
   live directly under `factor_lab/alpha/`.
   Each campaign writes `team/team_manifest.json`; every campaign round records
   `agents`, `team_tasks` and `protocol`. Run
   `python -m factor_lab alpha campaign-audit --campaign-id <id>` and
   `python -m factor_lab alpha campaign-preflight --campaign-id <id>`; a strict
   audit failure is a protocol failure even when the factor evidence is
   reproducible. Program work additionally runs
   `python -m factor_lab alpha program --program-action audit ...` and binds a
   platform data-governance bundle (contracts / snapshot / universe / quality /
   lineage). Do not retro-edit historical rounds.
   Before evaluation, freeze the complete program plan with
   `program_prereg.freeze_program_preregistration` (`team/pre_registration.frozen.json`);
   execute it through `program_execution` and require `team/execution_manifest.json`
   (realized turnover vs cap, every rival/double sort, regime splits,
   neutralization status, behavior hashes). Generic template assembly is not a
   valid pre-registration. A feasibility-fail experiment terminates as
   `infeasible` and does not consume grey budget.
   ML routing: every new campaign has an explicit RepresentationPlanner decision; ProgramLead
   must return `ml_branch`, and a false branch needs a concrete falsifiable
   reason. EvidenceScout must produce a cited discovery map even when the answer
   is "no new external evidence" (record reuse/gaps). See
   `campaign_protocol.external_evidence_policy` and `representation_planner_policy`.
6. Keep research state under `output/factor_lab`.

The five model-facing roles are `ProgramLead`, `EvidenceScout`, `RepresentationPlanner`,
`ExperimentBuilder`, and `EvidenceExtractor`. Runner, Research Runtime, Evaluator,
Supervisor, Falsifier, Registrar, Allocator, DataGovernanceReferee,
FeasibilityReferee, InferenceReferee, IdentificationReferee and PortfolioReferee
are deterministic services.
The agent runtime is DeepSeek Harness; do not build a separate agent runtime.
The canonical protocol is emitted by `alpha team plan` under
`campaign_protocol`.

## Agent-team change control

Any optimization to the agent-team logic is itself a source change. If we change
routing, delegation, roles, campaign protocol, task-board workflow, manifest
requirements or audit rules, the same change must update the relevant source of
truth before use:

- `factor_lab/alpha/team/roles.json` for roles and campaign policy;
- behavior `system.md` / `contract.json` / `evals.jsonl` for model-facing rules;
- `factor_lab/alpha/campaign.py`, `protocol_audit.py` and `preflight.py` for
  enforcement;
- regression tests and current docs.

Conversation-only protocol changes are not binding. Do not rely on chat memory
as the source of truth.

## Rules

- Keep data access behind `data_interface`; Alpha loads panels through
  `factor_lab.runtime.data_interface_adapter` and `panel_builder`. The platform
  governance control plane is migrated with
  `python -m data_interface.governance_migration`; the DB is the runtime
  control plane and JSON is contract-as-code/evidence. Data
  governance is platform-owned: `basic_data_catalog` / `asset_catalog` are
  discovery surfaces; contracts, PIT, snapshots, quality, lineage, access and
  incidents live in the platform control plane. JSON contracts are
  contract-as-code/evidence, not the runtime catalog.
- Factor-evaluation algorithms live in the shared IO-free `factor_metrics`
  core (the production report's calibrated implementations); do not add a
  second formula implementation in a product. See
  `docs/design/factor_evaluation_contract.md`.
- Never add direct QuestDB/SQL access to Alpha modules.
- Write only disposable runtime artifacts under `output/factor_lab`; never
  write roles, prompts, behavior contracts, eval suites, policy or config there.
- Generated factor artifacts are runtime data under
  `output/factor_lab/factors/generated/`; do not copy them into Git.
- Edge Cards are evidence, not promotion. Only validated/active cards may be
  allocated; unvalidated cards never reach the account.
- Research uses long-only net excess as primary evidence; long-short is a diagnostic, not a promotion veto. Deployment remains long-only.
- New campaigns write `team/research_context.json` and must read its hard negatives/source hashes before proposing a question; memory policy and data provenance are enforced by `campaign-audit`. The validation ledger lives under `output/factor_lab/alpha/memory/`. DeepSeek Flash compression is optional and configured only in gitignored `config.json`.
- Every expression that touches labels is trial-accounted. Search/dev/ML/holdout events also go to the append-only `output/factor_lab/alpha/trial_events.jsonl` sink; holdout is locked and its use log is `output/factor_lab/alpha/holdout_uses.jsonl`.
- Before opening or resuming a campaign, run `python -m factor_lab alpha campaign-preflight --campaign-id <id>`; it verifies the program charter, required artifacts, deterministic referees and team provenance.
- Missing data or environment readiness is a blocker; report it and do not
  fabricate results.
- Web discovery must preserve URLs, retrieval times, and citations. Raw HTML
  is not admitted into the ProgramLead context.
- Do not use LLM output to override a deterministic Gate verdict.
- Never open a research campaign as Lead-only: create the team tasks, delegate
  the model-facing work, record teammate outputs in the campaign `team/`
  directory, and label mechanical re-runs `protocol: deterministic-maintenance`.
