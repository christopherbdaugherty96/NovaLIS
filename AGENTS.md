# NovaLIS

**Intelligence is not authority.** Reasoning can inform or propose actions.
Only the owner can change scope. Strategy, handoffs and dated sequences do
not assign work or lift HOLDs.

## Resume

Read the [active checkpoint](.agent_context/current_priority.md#active-checkpoint)
through line 9, then verify the PR, branch and head. On Windows:

```powershell
Get-Content .agent_context/current_priority.md -TotalCount 9
```

- Start with changed paths and local edits. Search by symbol or heading,
  read matching ranges and nearby tests. Follow dependencies and conflicting
  evidence. Reuse unchanged results. Consult applicable instructions and decisions.
- Request PR fields as needed. For checks start with name, status and run ID,
  then inspect failed jobs and relevant log excerpts.
- Run focused tests quietly (`python -m pytest -q --tb=short <test>`), then
  all required gates. Preserve exit status, totals, skips, failures and evidence.
  Limit displayed output without stopping tests.
- Report the change, evidence, blockers and next step once. Keep proof on the PR.
  When scope, blockers or next steps change, replace the checkpoint in place
  within nine lines. Avoid duplicating task updates in reference files.

## Standing limits

The [pilot](docs/decisions/2026-12-19-hosted-conversation-pilot.md) is offline,
fictional and default-off. Preserve Governor enforcement, two attempts, $0.61
ceiling and Data-Out, B0, desktop and distribution HOLDs. No live requests,
real credentials, spending or hosted activation.

The [November amendment](docs/decisions/2026-11-18-product-evidence-operating-amendment.md)
allows isolated, non-authorizing evaluation ahead of release certification
only when in scope. Track A covers reproduced owner-runtime defects only.
For Track B preserve the five-turn gate, model decision, unchanged 31-turn
benchmark on pass, one owner workflow and highest-impact reproduced repair. No production profile defaults or unsafe paths.
Distribution requires full Data-Out, Windows, installer and executable identity proof.

## Standing owner operating sequence — 2026-10-27

```text
OWNER_OPERATING_SEQUENCE_2026_10_27: ACTIVE
COMPLETE: D1
COMPLETE: F9b
COMPLETE: SEQ1
COMPLETE: T1
COMPLETE: SEQ2
NEXT: provider-neutral Data-Out
THEN: approved stronger-model access
THEN: Morning Brief + Topic/Story Watch
THEN: SF + NL1
THEN: owner-use acceptance
THEN: REL1 + installer + clean Windows proof + outside users
```

REQUIRED BEFORE DISTRIBUTION BEYOND THE TRIAL: provider-neutral Data-Out enforcement + zero-attempt denial proof (T1 covers trial isolation only).

T1 MERGED: PR #475; main `9b04979944e82bcabaa1c4baf242b6275b138ba1`.
Each downstream implementation lane requires separate owner authorization.
Shopify, Auralis Digital, and persistent business assistance remain deferred goals.

Google/provider expansion remains paused. Operational Continuity implementation remains paused.
New capabilities remain paused. Voice expansion remains paused. Broader UI work remains paused.
Guard expansion remains paused. Recovery wiring remains paused. Other feature expansion remains paused.
This sequence grants no new capability or authority.

## Authority and evidence

Never bypass the governed capability path:

```text
User -> GovernorMediator -> Governor -> CapabilityRegistry
-> SingleActionQueue -> LedgerWriter -> ExecuteBoundary -> Executor
```

- Explicitly classify operator settings, credentials, connections and provider
  configuration separately from capabilities. Keep OpenClaw, routines and
  schedulers bounded. No plane may silently inherit or increase another's authority.
- Approval is per request. Connections, OAuth scopes, capabilities, recommendations,
  model confidence, prior success, learned behavior, conversation and memory cannot grant permission.
- Preserve explicit vs observed memory, provenance, confidence, conflict,
  supersession and promotion rules. Ordinary chat cannot silently create
  authoritative memory. Superseded records are historical. Operational Continuity
  may preserve, reconcile or project state. It cannot authorize, execute, change
  permissions, manufacture commitments or silently reopen decisions.
- Verify runtime claims against code, tests and measured properties. Keep
  existence, enablement, configuration, availability on this path, request
  acceptance, verified effect, verification status and authority class distinct.
  Never hand-edit generated runtime artifacts.
- Proof covers only the tested revision, environment and scope. No PASS for
  skipped or unrun checks. Prior PRs and the immutable baseline cannot certify
  HEAD. Validation requires the full Wave C proof package.
- Reopening B1–B4, packaging or Wave C requires concrete new evidence.
  `pyproject.toml` governs the checked `nova_backend/requirements.txt` projection.
  Do not modify, reconstruct, rebase or merge #335 (superseded by #394).
  Respect ordered gates and separate owner authorization for Google domain
  data, Continuity runtime or publishing `_MOCs/*`.

## Required Context Before Brain/Governance Changes

Read all six files in full:

- `docs/brain.md`
- `docs/brain/README.md`
- `.agent_context/brain_loop.md`
- `.agent_context/environments.md`
- `.agent_context/governance.md`
- `.agent_context/current_priority.md`

## Historical markers for the operational truth checker

Superseded records only. These do not assign work.

```text
OWNER_OPERATING_SEQUENCE_2026_10_23: HISTORICAL
NEXT: T1
POST-WAVE-C DOCUMENTATION CLOSEOUT: COMPLETE
truth-hygiene provenance: PR #366 MERGED
narration/front-door package: PR #378 MERGED / VERIFIED
validated_baseline_sha: ec20a7146f7d6d55b8983cb7d6d3918d5fad9915
```
