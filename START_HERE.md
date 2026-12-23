# Start Here

Last reviewed: 2026-10-08

This is the shortest human path through NovaLIS.

Nova is a local-first, governed awareness and decision-support system that maintains context,
identifies what matters, reduces uncertainty, and coordinates authorized tools only when evidence
and authority justify action.

Nova is currently an alpha build for technical users and early adopters. It is not a finished
consumer product. See the [active checkpoint](.agent_context/current_priority.md#active-checkpoint) for the current assignment and the owner records below for authority boundaries.

**First visit:** read the [project overview](README.md), follow the [local Quickstart](QUICKSTART.md),
then check the [frozen 2026-12-17 B0 baseline](docs/capability_verification/baselines/B0-2026-12-17/README.md).
B0 recorded **0/27 fully operationally verified** on its exact revision. The dated owner
sequences below are governance records; [jump to the Fast Path](#the-fast-path) for setup.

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

The October 23 sequence remains below as historical provenance and no longer orders work.

## Historical owner operating sequence — 2026-10-23 (superseded 2026-10-27)

```text
OWNER_OPERATING_SEQUENCE_2026_10_23: HISTORICAL
COMPLETE: D1
COMPLETE: F9b
COMPLETE: SEQ1
NEXT: T1
THEN: SF
THEN: NL1
THEN: model/laptop testing
THEN: REL1
THEN: installer
THEN: rehearsal
THEN: 2026-11-13 review
```

The fixed November 13 review date and this ordering are historical only. They do not set a current deadline or authorize work.

The October 8 sequence remains below as older historical provenance and no longer orders work.

## Historical owner operating sequence — 2026-10-08 (superseded 2026-10-23)

```text
OWNER_OPERATING_SEQUENCE_2026_10_08: HISTORICAL
owner decision: NovaLIS #457 (2026-10-08); product direction: christopherbdaugherty96/Nova#3
GOAL: Nova is the product.
GUARD: Nova subsystem; Guard adoption and 30-day metrics do not gate Nova
COMPLETE: nova-guard PR #7 (closed cleanly; Guard frozen)
COMPLETE: actual-peer locality P1 (PR #447)
COMPLETE ON MERGE: #457 bounded operational-truth + repository-governance migration (no runtime change)
NEXT: egress inventory
THEN: provider-neutral Data-Out enforcement at the common outbound boundary
THEN: zero-attempt denial proof (deny -> zero transmission, zero attempted external connection, explicit local result, durable decision/disclosure evidence)
THEN: clean attributable Alpha-0 Windows artifact (exact-SHA clean export + forbidden-content scan)
THEN: one defined external technical-operator workflow against that exact artifact
THEN: evidence-driven blocker-only fixes
THEN: frozen private-beta candidate
THEN: three real users
THEN: minimal Continuity only if product evidence earns it
RECOVERY: foundations preserved (Lane 5A); further recovery implementation needs a later explicit owner decision or evidence-backed need; not a prerequisite for the private-beta candidate
```

Google/provider expansion remains paused. Operational Continuity implementation remains paused.
New capabilities remain paused. Voice expansion remains paused. Broader UI work remains paused.
Guard expansion remains paused. Recovery wiring remains paused. Other feature expansion remains paused.
This sequence grants no new capability or authority. Data-Out work closes the existing outbound
boundary at the common outbound layer; it is not caller-by-caller provider patching or provider
expansion.

This block supersedes the post-#405 beta-readiness order (2026-09-20), the Alpha 0 sequence
(2026-10-02), and the 2026-10-05 freeze with its day-30 Guard gate. Those blocks remain below
only as historical provenance; any older current, next, or ordering language in this document is
superseded by this block. The July master roadmap is long-term architecture history, not the
current work order. Permanent truth boundaries remain in force.

## Historical post-#405 beta-readiness order — 2026-09-20 (superseded 2026-10-08)

```text
BETA_READINESS_SEQUENCE_V1: SUPERSEDED
verified main after Lane 5A rollback/restore proof: 868de9d92c701834f1c4fba422ab9c47a01ea33f
#397 through #405: COMPLETE / MERGED
COMPLETE: #406 governed-memory ID collision correctness (PR #411; main `ca66a06d`)
COMPLETE: #408 durability/state-ownership decision (PR #412; main `2592ad91`)
COMPLETE: durability implementation lane 1 - canonical state registry/migration detection (PR #413; main `e74fdca0`)
COMPLETE: durability implementation lane 2 - corruption-safe readers (PR #416; main `80e1c86f`)
COMPLETE: durability implementation lane 3 - maintenance locking + mutation quiescence (PR #419; main `2bfe202e`)
COMPLETE: durability implementation lane 4 - versioned snapshot + manifest (PR #421; main `4e32b501`)
FRESH-MAIN CLOSEOUT: PASS (314 focused durability/operational-truth tests passed; 1 expected Windows POSIX-FIFO skip; runtime structural smoke PASS)
COMPLETE: #409 release integrity / repository control (PR #423; main `aa39515f`)
COMPLETE: #410 private-beta freeze criteria (PR #410; main `3ad3f544`)
AUTHORIZED / ACTIVE: Lane 5A recovery construction (owner authorization; base main `3ad3f544`)
COMPLETE: Lane 5A step 1 - inactive recovery candidate migration (PR #424; main `298b7731`)
MIGRATION PROOF: PASS (173 durability tests passed; 1 expected Windows POSIX-FIFO skip)
COMPLETE: Lane 5A step 2 - recovery candidate validation (PR #426; main `9de640cd`)
VALIDATION PROOF: PASS (184 durability tests passed; 1 expected Windows POSIX-FIFO skip)
COMPLETE: Lane 5A step 3 - controlled recovery activation (PR #427; main `678dda6c`)
ACTIVATION PROOF: PASS (192 durability tests passed; 1 expected Windows POSIX-FIFO skip)
COMPLETE: Lane 5A authority-foundation correction (PR #428; main `3a3e9d33`)
AUTHORITY FOUNDATION PROOF: PASS (201 durability tests passed; 1 expected Windows POSIX-FIFO skip)
RECOVERY AUTHORITY MODEL: dual-slot highest-valid-generation selection
COMPLETE: Lane 5A step 4 - rollback/restore proof (PR #430; main `868de9d9`)
ROLLBACK/RESTORE PROOF: PASS (208 durability tests passed; 1 expected Windows POSIX-FIFO skip; runtime structural smoke PASS)
COMPLETE: beta user-facing truth pass (PR #433; main `ad64048e`)
COMPLETE: rollback/restore operational-truth checker contract (PR #436; main `0003a2e`)
FRESH-MAIN PROOF: PASS (39 focused checker-contract tests; Ruff; operational-truth consistency; runtime structural smoke)
COMPLETE: first Synthetic Beta Cohort v1 (PR #438; test-only evidence, not product acceptance)
COMPLETE: connected-user cohort test-spec correction (PR #439; main `486ad3dddc3f75412085b968c28561ab57e25686`)
CONFIRMED P1 BEFORE BETA ACCEPTANCE: the local-only boundary is unsafe if `NOVA_HOST` accepts a non-loopback bind; repair and fresh proof are required before any Windows acceptance run.
NEXT REQUIRED ENGINEERING: bounded local-boundary P1 repair (no remote mode or authority expansion)
THEN: fresh-main security and truth proof
THEN: installer supply-chain and privacy/Data-Out/secrets audit
THEN: build a new exact Windows candidate artifact; the prior artifact is historical only
THEN: clean Windows operator proof against that exact artifact
THEN: freeze exact candidate identity
THEN: rerun #434 and remaining acceptance checks against that frozen candidate
THEN: owner acceptance/distribution decision
THEN: 3 real non-developer users
```

Google/provider expansion remains paused. Operational Continuity implementation remains paused.
New capabilities remain paused. Voice expansion remains paused. Broader UI work remains paused.
Other feature expansion remains paused. This order superseded older ordering language below and
granted no new capability or authority.

---

## Current Truth First

Consult these references by topic:

1. [Canonical Truth Index](docs/CANONICAL/00_INDEX.md) — how to read repo truth
2. [Daily Command Center](docs/status/DAILY_COMMAND_CENTER.md) — dated work-status record
3. [Frozen B0 baseline](docs/capability_verification/baselines/B0-2026-12-17/README.md) — exact-revision operational evidence
4. [Capability Inventory](docs/capability_verification/CAPABILITY_INVENTORY.md) — earlier dated verification record
5. [Product Definition](docs/product/PRODUCT_DEFINITION.md) — identity, mission, phases
6. [Current Runtime State](docs/current_runtime/CURRENT_RUNTIME_STATE.md) — generated runtime truth

If any doc below conflicts with these, resolve by CANONICAL truth rules; for runtime-existence
claims, generated runtime docs win.

---

## The Fast Path

1. Read this page.
2. Follow [Quickstart](QUICKSTART.md).
3. Run Nova locally.
4. Try the commands in [First 5 Minutes](docs/product/FIRST_5_MINUTES.md).
5. Check the [frozen B0 baseline](docs/capability_verification/baselines/B0-2026-12-17/README.md), then read the [historical readiness snapshot](docs/product/WHAT_WORKS_TODAY.md) with its date.
6. Read the [Conversation and Memory Model](docs/product/CONVERSATION_AND_MEMORY_MODEL.md).
7. Check [Known Limitations](docs/product/KNOWN_LIMITATIONS.md).

Use generated runtime truth docs for exact current capability status:

- [Current Runtime State](docs/current_runtime/CURRENT_RUNTIME_STATE.md)
- [Runtime Capability Reference](docs/current_runtime/RUNTIME_CAPABILITY_REFERENCE.md)
- [Governance Matrix](docs/current_runtime/GOVERNANCE_MATRIX.md)

---

## What To Look For First

Do not evaluate Nova only by feature count.

Use its permanent architectural model:

```text
Awareness -> Decision -> Authority -> Execution -> Outcome
```

Capability describes what the runtime can technically do; it does not grant permission.

Evaluate whether it makes these things clear:

- What the user asked for
- What Nova thinks the request means
- Whether a real action is involved
- Which capability is allowed to act
- Whether the action is bounded or blocked
- Whether the result is visible and reviewable

Nova now has Action Receipts and a Trust Receipt API for inspecting governed-action outcomes. A fuller Trust Review Card / Trust Panel remains future work.

---

## Best First Commands

Try these supported explicit commands with a disposable local runtime:

1. `system status`
2. `calendar` (after configuring a fictional local `.ics` file)
3. `memory save Portfolio Demo: The fictional test team prefers blue notebooks.`
4. `memory list`

These are first-run checks, not full capability certification. Memory writes persist in the
configured runtime state and still pass through Nova's governed path. Provider-backed and
desktop-effect examples are in [Use Cases](USE_CASES.md) with their setup and authority gates.

---

## Best Reading Order

For a first-time visitor:

1. [README](README.md)
2. [Quickstart](QUICKSTART.md)
3. [First 5 Minutes](docs/product/FIRST_5_MINUTES.md)
4. [Try These Commands](docs/product/TRY_THESE_COMMANDS.md)
5. [Frozen B0 baseline](docs/capability_verification/baselines/B0-2026-12-17/README.md)
6. [Historical readiness snapshot](docs/product/WHAT_WORKS_TODAY.md)
7. [Conversation and Memory Model](docs/product/CONVERSATION_AND_MEMORY_MODEL.md)
8. [Capability Signoff Matrix](docs/product/CAPABILITY_SIGNOFF_MATRIX.md)
9. [Known Limitations](docs/product/KNOWN_LIMITATIONS.md)
10. [Documentation Index](docs/INDEX.md)

For implementation detail:

- [Governed System Architecture](docs/product/GOVERNED_SYSTEM_ARCHITECTURE.md)
- [Current Runtime State](docs/current_runtime/CURRENT_RUNTIME_STATE.md)
- [Governance Matrix](docs/current_runtime/GOVERNANCE_MATRIX.md)

---

## Earlier Grounded Truth Snapshot

The following records earlier live-use and implementation evidence. It is not the current
end-to-end operational acceptance result; use the [B0 baseline](docs/capability_verification/baselines/B0-2026-12-17/README.md) for that scope.

Earlier sessions observed a governed runtime and awareness surfaces:

- conversational interaction and frontend/backend WebSocket communication
- governed information retrieval, weather, news, calendar, arithmetic, and morning awareness
- capability registry, authority checks, receipts, runtime-truth generation, and drift verification
- bounded/manual-first OpenClaw runtime surfaces, without broad autonomous authority
- stabilization Waves A1, A2, B1, B2, B3, B4, and Wave C are complete and merged
- immutable Wave C validated runtime baseline: `ec20a7146f7d6d55b8983cb7d6d3918d5fad9915`

However:

- Nova is not a finished continuously reliable consumer product
- GitHub-hosted Wave C jobs remain `NOT EXECUTED` under the external account/billing limitation in Issue #354; the owner waived that source as mandatory Wave C exit evidence without calling it PASS
- `POST-WAVE-C DOCUMENTATION CLOSEOUT: COMPLETE`; truth/checker hardening is merged through PR #385
- PR #366 truth-hygiene provenance: MERGED
- PR #378 narration/front-door package: MERGED / VERIFIED
- #388: COMPLETE / TRUTH-CHECKER PREREQUISITE SATISFIED
- #368: NEXT BOUNDED TECHNICAL LANE
- #387: AFTER #368 / DOCS-ONLY
- PR #335 reconstruction: PENDING SEPARATE OWNER DECISION / NOT AUTHORIZED
- PR #335 remains draft/unmerged historical Google Foundation/auth/identity code and is not a current Nova capability
- Google Tasks, Gmail, Calendar OAuth/domain data, Drive, Docs, and Sheets are not current Nova capabilities through PR #335
- Operational Continuity is strategically accepted but implementation-inactive and non-authorizing
- economic, browser/computer-use, financial-write, outreach, posting, contracting,
  autonomous-business, and broad delegation lanes remain inactive

Do not infer permission from capability, a roadmap, memory, prior approval, OAuth scope, connection state, or a future issue/PR.

---

## What Nova Is Right Now

A local-first governed awareness and decision-support system with real runtime capabilities and
explicit authority boundaries. It can reason, recommend, and use currently governed surfaces; it
is not authorized to pursue broad goals or expand its own authority.

---

## What Nova Is Not Yet

- not an autonomous agent
- not a broad workflow automation system
- not a polished daily-use product
- not a Google Workspace personal-operations layer yet
- not an implemented Operational Continuity system

---

## Historical decision sequence — 2026-08 (superseded)

The documentation prerequisite is complete. The current sequence is:

1. Issue #388 is COMPLETE; its TRUTH-CHECKER PREREQUISITE is SATISFIED.
2. Issue #368 is the NEXT BOUNDED TECHNICAL LANE.
3. Issue #387 is AFTER #368 / DOCS-ONLY.
4. PR #335 reconstruction remains PENDING SEPARATE OWNER DECISION / NOT AUTHORIZED.
5. The owner may later decide whether to authorize reconstruction/reconciliation of PR #335 against exact validated baseline `ec20a7146f7d6d55b8983cb7d6d3918d5fad9915`.
6. If separately authorized, harden the bounded #335 OAuth/identity lifecycle defects, perform exact-head verification, and complete an independent security/architecture review.
7. Make the #335 merge decision separately.
8. Prove Google identity-only connection live without treating OAuth scope as Nova authority.
9. Add Google Tasks READ as the first provider-backed Google evidence vertical and prove provenance/freshness/evidence boundaries.
10. Only then evaluate an evidence-based Operational Continuity implementation warrant.

This page records the navigation path and durable boundary. It does not activate any lane.
