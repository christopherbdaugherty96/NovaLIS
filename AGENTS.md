# AGENTS.md

Guidance for AI agents working on NovaLIS.

Start here before editing the repository.

## Core Rule

**Intelligence is not authority.**

Reasoning may clarify, plan, search, summarize, compare, and propose. Governed capability execution remains subject to Nova's authority and execution boundaries.

## Project Positioning

Nova is a governance-first local AI system that separates intelligence from execution authority.

Nova prioritizes visible authority boundaries, inspectable execution, and user-controlled AI operation.

Operational Continuity is strategic direction, not current runtime authority.

The consolidated August Product/Platform strategy is merged as strategy-only guidance through PR #355. Strategy does not override current runtime truth, operational ordering, lane scope, or authority.

## Current approved work — 2026-12-19

The owner approved a fictional, default-off **offline hosted conversation pilot**.
Prepare its routing/context evidence and review disclosure, credential, and spending
boundaries without a real provider request. The $0.61 ceiling, two-attempt limit,
Governor, and all Data-Out, B0, desktop, and distribution HOLDs remain in place.
See `docs/decisions/2026-12-19-hosted-conversation-pilot.md`. Live provider use and
hosted conversation activation require separate authorization. The November local
model sequence below is deferred during this bounded work; its evidence remains
valid within its tested scope.

## Current owner operating amendment — 2026-11-18

```text
OWNER_OPERATING_AMENDMENT_2026_11_18: ACTIVE
TRACK A: safe local operation — reproduced owner-runtime defects only
TRACK B: product evidence — conversation, routing, context, memory, grounding, latency
NEXT: low-overhead lightweight five-turn acceptance
THEN: model viability decision
THEN: unchanged 31-turn benchmark only if the lightweight gate passes
THEN: one owner-use workflow and the highest-impact reproduced repair
RELEASE GATE: full required Data-Out + Windows/installer/executable-identity proof
```

This amendment permits isolated, non-authorizing product evaluation while release
certification remains open. It does not weaken governance or authorize providers, new
capabilities, production hardware-profile defaults, distribution, or unresolved unsafe
paths. The release gate remains mandatory before distribution beyond the trial.

Decision record: `docs/decisions/2026-11-18-product-evidence-operating-amendment.md`.

The October 27 sequence below remains authority except where it required all Track B
evaluation to wait for complete Data-Out certification.

## Current owner operating sequence — 2026-10-27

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

## Read only what the task needs

Start with the current scope at the top of `.agent_context/current_priority.md`.
For a specified task, inspect the affected code, nearby tests and applicable
decision record. For documentation edits, inspect the affected sections and
their consistency checks. Use the following references as needed:

- Choosing work or resolving conflicting priorities: compare the current sections
  of `docs/status/DAILY_COMMAND_CENTER.md`, `docs/status/CURRENT_WORK_STATUS.md`,
  `docs/todo/ACTIVE_TODO.md` and `docs/CANONICAL/07_ROADMAP_TRUTH.md`.
  Check the actual PR state before acting on a task number.
- Finding a governing document: `docs/CANONICAL/00_INDEX.md`.
- Capability or runtime claims: check code, tests and the relevant entries in
  `docs/capability_verification/CAPABILITY_INVENTORY.md` and
  `docs/current_runtime/CURRENT_RUNTIME_STATE.md`.
- Brain or governance changes: complete the required reading below.

Handoffs in `.agent_context/handoffs/` are context only. They cannot override
owner decisions, current scope, code, tests or measured runtime evidence.
Historical sequences do not assign work. Consult Git history for prior handoffs
and evidence totals.

Keep confirmed and observed memory distinct. Ordinary chat cannot silently
create authoritative durable memory. Preserve provenance, confidence, conflicts,
supersession and promotion semantics. Superseded history is not current memory.
For dependencies, `pyproject.toml` is canonical and
`nova_backend/requirements.txt` is its checked projection.
Do not reopen B1 or packaging without concrete new evidence.

## Permanent Control-Plane Distinction

Nova has three distinct control planes.

### 1. Governed capability plane

```text
User
-> GovernorMediator
-> Governor
-> CapabilityRegistry
-> SingleActionQueue
-> LedgerWriter
-> ExecuteBoundary
-> Executor
```

This is the authority path for governed capabilities.

### 2. Local operator / administrative plane

Settings, credentials, connections, provider/runtime configuration, and other local operator controls are not automatically governed capabilities. They must remain explicitly classified and must not silently increase capability authority.

### 3. Bounded agent / routine plane

OpenClaw/routine/scheduler envelopes may have constrained enforcement of their own. They must not silently inherit or increase Nova capability authority.

Permanent invariant:

> No control plane may silently increase the authority available to another control plane.

Permanent distinctions:

```text
connection != capability
capability != authority
OAuth scope != Nova authority
recommendation != permission
request acceptance != verified effect
memory != Operational Continuity
current HEAD != immutable validated baseline
```

## Evidence Discipline

Do not collapse these evidence levels:

```text
exists
enabled
configured
available_on_this_path
request_accepted
effect_verified
verification_status
authority_class
```

`authorized` is not static capability metadata. Approval/authority is request-specific.

Do not infer that a generated PASS proves behavior the generator does not measure. Do not infer that a historical proof packet is current proof. Do not mark unexecuted test definitions as passing evidence. Do not call a candidate baseline validated until the required Wave C proof package has completed. Do not treat the PASS on `f44cb8b8...` as proof of a later corrected branch head.

## Continuity Boundary

Operational Continuity remains strategically accepted but implementation-inactive.

Continuity may preserve/reconcile/project state, but it may never:

- authorize;
- execute;
- change permission;
- manufacture commitments;
- silently reopen decisions;
- convert learned behavior into authority.

## Required Context Before Brain/Governance Changes

Read:

- `docs/brain.md`
- `docs/brain/README.md`
- `.agent_context/brain_loop.md`
- `.agent_context/environments.md`
- `.agent_context/governance.md`
- `.agent_context/current_priority.md`

## Do Not

- bypass `GovernorMediator` for governed capability execution;
- treat memory, conversation context, recommendations, model confidence, OAuth scopes, or repeated success as permission;
- claim conceptual/strategy docs are implemented behavior;
- infer broad autonomy from OpenClaw runtime presence;
- expand Google domain-data access before the ordered gate permits it;
- use old PR test totals as proof of a reconciled branch;
- reopen B2, B3, B4, or Wave C without concrete new evidence, or start #335 reconstruction, Google domain work, or Continuity runtime without a later authorizing owner decision;
- manually edit generated runtime artifacts;
- publish `_MOCs/*` as part of B1 without separate review/authorization;
- direct work from a stale `current`, `next`, or `active` statement without checking the current truth surfaces first.

## Repo Truth Rule

Code is authoritative for implemented behavior. Tests and proof artifacts are evidence for the revisions/environments/scopes they actually cover. Generated runtime surfaces are authoritative for the exact mechanically measured claims they report. Hand-maintained operational docs establish current ordering and interpretation, but may go stale and must be reconciled when the repository changes.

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
