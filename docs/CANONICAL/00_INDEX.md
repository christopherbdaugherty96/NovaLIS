# Nova Canonical Truth — Index

Last reconciled: 2026-11-18. Current scope note: 2026-12-19.

The [December 19 offline hosted conversation pilot decision](../decisions/2026-12-19-hosted-conversation-pilot.md)
is the current bounded engineering scope. It preserves all live-provider and release
HOLDs. The November product-evidence amendment below remains the preceding operating
direction and evidence context.

This folder is a thin **navigation and reconciliation layer**. It does not create runtime facts. Each canonical file summarizes one kind of truth and points to the implementation, generated artifact, proof, or maintained status surface that supports it.

## Authority and evidence order

There is no single artifact that is automatically authoritative for every kind of claim.

Use the source appropriate to the claim:

1. **Implementation:** running code in `nova_backend/` determines what behavior is implemented.
2. **Automated/recorded evidence:** tests, proof packets, and live-verification artifacts are evidence for the revision, environment, and scope they actually exercised.
3. **Mechanically generated runtime claims:** `docs/current_runtime/` — authoritative only for the properties each generator actually measures.
4. **Current ordering / operational interpretation:** the owner operating sequence (`OWNER_OPERATING_SEQUENCE_2026_10_27`) mirrored on the current canonical/status/priority documents.
5. **Design / strategy / future / archive:** intent, constraints, and history; never proof of current implementation or authority.

Generated documents can become incomplete or misleading when their generators have incomplete coverage. A generated PASS must not be expanded into a claim the generator did not test.

## Current development interpretation — owner operating sequence (2026-10-27)

The [2026-11-18 Product-Evidence Operating Amendment](../decisions/2026-11-18-product-evidence-operating-amendment.md)
is current where it modifies ordering: safe, isolated product evaluation may proceed while
release certification remains open. It grants no provider, capability, execution, or
distribution authority. The release security gate remains mandatory.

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

Decision record: [SEQ2 Roadmap Reconciliation](../decisions/2026-10-27-seq2-roadmap-reconciliation.md).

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

## Historical development interpretation — owner operating sequence (2026-10-08; superseded 2026-10-23)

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

## Historical development interpretation — post-#405 (2026-09-20) (superseded 2026-10-08)

The post-#405 beta-readiness boundary superseded older ordering language later in this
file until 2026-10-08:

```text
BETA_READINESS_SEQUENCE_V1: SUPERSEDED
POST-WAVE-C DOCUMENTATION CLOSEOUT: COMPLETE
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
ROLLBACK_RESTORE_CLOSEOUT_STATE: COMPLETE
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
Other feature expansion remains paused. This
synchronization grants no new capability or authority.

### Historical post-#394 development interpretation

The current post-#394 boundary supersedes older ordering language later in this file:

```text
#388 COMPLETE
#368 COMPLETE
#387 COMPLETE / DOCS-ONLY
#393 COMPLETE / EXACT-HEAD PROOF POLICY
#394 GOOGLE WORKSPACE FOUNDATION COMPLETE / MERGED
main at reconciliation start: 691a397d14e93c1e0607a73de2ab54b9bbfc3cc2

PR #335: OPEN / DRAFT / UNMERGED / UNTOUCHED
PR #335 implementation path: SUPERSEDED BY MERGED PR #394

NEXT: Google identity-only live proof
LATER, SEPARATELY AUTHORIZED: Google Tasks READ -> minimal Continuity -> owner daily-use proof
```

This synchronization adds no capability or authority. The identity proof is provider-backed
verification of the merged foundation only. Issue #343 must use this same boundary; its older
#368/#387/#335 sequence is obsolete.

### Historical pre-#394 development interpretation

Wave A1 operational truth synchronization is complete and merged through PR #353:

```text
f25c798c7cb488495a343068463e9214cab0a763
```

Wave A2 strategy reconciliation is complete and merged through PR #355.

Wave B1 runtime-truth instrumentation is complete and merged through PR #356. Post-B1 operational truth sync #357 is also merged. Wave B2 capability narration is complete and merged through PR #358. Wave B3 memory governance is complete and merged through PR #360. Wave B4 reproducibility hygiene is complete and merged through PR #362. Post-B4 operational truth sync #363 established the Wave C initial candidate. Wave C then merged through PR #364 at reviewed head `786c048df6dc4ed8f3c8245c5b365d4296f342f4`; its squash merge established the immutable validated baseline:

```text
validated_baseline_sha: ec20a7146f7d6d55b8983cb7d6d3918d5fad9915
```

PR #365 then recorded the validated-baseline/evidence-waiver state in documentation without changing the validated runtime baseline:

```text
post_wave_c_sync_sha: d5b0dc66259274076b8b7e1a8501bc8fee6b2e2c
validated_baseline_sha: ec20a7146f7d6d55b8983cb7d6d3918d5fad9915
```

`d5b0dc66...` is durable provenance for PR #365 and the PR #366 branch base, not a forever-current `main` claim. Current HEAD must be resolved from Git/repository state when needed.

POST-WAVE-C DOCUMENTATION CLOSEOUT: COMPLETE. PR #366 is merged truth-hygiene provenance and PR #378 is the merged/verified narration/front-door package:

```text
PR #366 squash merge: 4ddd46ad0c3e3c5db55e006680f4a426956581c1
PR #378 reviewed head: 84222288335c399c1ffa73186858e8ba84e9a64a
PR #378 squash merge: 67c3d8fd10e013eef466769cd4c8d96f75d27845
validated_baseline_sha: ec20a7146f7d6d55b8983cb7d6d3918d5fad9915
#388: COMPLETE / TRUTH-CHECKER PREREQUISITE SATISFIED
#368: COMPLETE
#387: COMPLETE / DOCS-ONLY
PR #335 implementation path: SUPERSEDED BY MERGED PR #394
PR #335 state: OPEN / DRAFT / UNMERGED
```

Neither PR #366 nor PR #378 establishes a new runtime validated baseline. Documentation closeout completion does not authorize #335 reconstruction, Google implementation, or any authority expansion.

Wave C is complete and merged. The complete non-hosted proof passed on exact validated baseline `ec20a714...`; GitHub-hosted jobs did not execute because of the external account-billing restriction recorded in Issue #354. The owner explicitly waived hosted execution as a Wave C exit requirement without classifying those jobs as PASS. The later documentation-only #365/#366/#378 commits do not extend that runtime proof to a new baseline.

B1 through B4 and Wave C are complete. Their proof packages remain evidence only for the revisions, environments, and mechanisms actually exercised.

Current order is summarized in `07_ROADMAP_TRUTH.md` and detailed in Issue #343:

```text
Wave A1 operational truth sync                 COMPLETE
-> Wave A2 strategy reconciliation             COMPLETE
-> B1 runtime-truth instrumentation             COMPLETE / MERGED
-> B2 capability narration                      COMPLETE / MERGED
-> B3 memory governance                         COMPLETE / MERGED
-> B4 reproducibility hygiene                   COMPLETE / MERGED
-> Wave C validated-baseline proof checkpoint   COMPLETE / MERGED / VALIDATED
-> post-Wave-C documentation closeout           COMPLETE
   truth-hygiene provenance: PR #366 MERGED
   narration/front-door package: PR #378 MERGED / VERIFIED
-> #388                                         COMPLETE / TRUTH-CHECKER PREREQUISITE SATISFIED
-> #368                                         COMPLETE
-> #387                                         COMPLETE / DOCS-ONLY
-> #393                                         COMPLETE / EXACT-HEAD PROOF POLICY
-> #394                                         GOOGLE WORKSPACE FOUNDATION COMPLETE / MERGED
-> historical PR #335 implementation path       SUPERSEDED BY MERGED PR #394
-> Google identity proof
-> first Google READ/evidence vertical
-> evidence-based Continuity warrant
```

Issue #354 remains an external account/billing infrastructure issue. Its zero-step jobs are `NOT EXECUTED`, not behavioral PASS or FAIL. The owner waived that evidence source for the Wave C baseline; the issue remains separate from Nova runtime truth.

## The canonical truth files

| # | File | Question it answers |
| --- | --- | --- |
| 01 | [01_PROJECT_TRUTH.md](01_PROJECT_TRUTH.md) | What is Nova intended to be? |
| 02 | [02_RUNTIME_TRUTH.md](02_RUNTIME_TRUTH.md) | What runtime surfaces exist now? |
| 03 | [03_GOVERNANCE_TRUTH.md](03_GOVERNANCE_TRUTH.md) | What governance/control-plane boundaries exist and what is actually enforced? |
| 04 | [04_CAPABILITY_TRUTH.md](04_CAPABILITY_TRUTH.md) | Which capabilities exist, and what do their states mean? |
| 05 | [05_FRONTEND_BACKEND_TRUTH.md](05_FRONTEND_BACKEND_TRUTH.md) | How is the code laid out, front and back? |
| 06 | [06_TEST_AND_PROOF_TRUTH.md](06_TEST_AND_PROOF_TRUTH.md) | What evidence exists, what revision/environment does it cover, and how current is it? |
| 07 | [07_ROADMAP_TRUTH.md](07_ROADMAP_TRUTH.md) | What is next, and what gates it? |
| 08 | [08_ARCHIVE_POLICY.md](08_ARCHIVE_POLICY.md) | What counts as historical, and how is it treated? |

## Label vocabulary

- **runtime-backed** — supported by implementation and/or a mechanically relevant runtime check.
- **generated** — emitted by a script; scope is limited to what that script actually measures.
- **current** — hand-maintained and deliberately reconciled with current repository state.
- **live-proven** — observed against a specified running revision/environment.
- **historical proof** — valid evidence for an earlier revision/environment, not a claim about current HEAD.
- **unverified** — implemented or claimed but lacking the required proof for the statement being made.
- **superseded** — replaced as current guidance; retained only for history/reference.
- **historical** — a record of a past state; never a statement about today.

## Permanent truth distinctions

Keep these separate across all canonical files:

```text
connection != capability
capability != authority
OAuth scope != Nova authority
recommendation != permission
request acceptance != verified effect
memory != Operational Continuity
current HEAD != immutable validated baseline
```

## Relationship to other entry points

- [`../INDEX.md`](../INDEX.md) — goal-based router into the docs set.
- [`../../REPO_MAP.md`](../../REPO_MAP.md) — engineering navigation.
- [`../FULL_DOCUMENTATION_MAP.md`](../FULL_DOCUMENTATION_MAP.md) — deep discoverability map.
- [`../status/DAILY_COMMAND_CENTER.md`](../status/DAILY_COMMAND_CENTER.md) — current operational surface.
- [`../../AGENTS.md`](../../AGENTS.md) — agent entry point.
