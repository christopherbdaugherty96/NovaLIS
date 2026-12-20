# Daily Command Center

## Current approved work — offline hosted conversation pilot (2026-12-19)

Prepare and verify the fictional, default-off conversation pilot offline. Preserve the
$0.61 ceiling, two-attempt restriction, and all live provider, Data-Out, desktop, B0,
and distribution HOLDs. See the [owner decision](../decisions/2026-12-19-hosted-conversation-pilot.md).
The earlier local lightweight five-turn sequence below remains historical product
evidence, not the active engineering task during this approved pilot.

## Current command — product-evidence amendment (2026-11-18)

```text
TRACK A: preserve safe local operation
TRACK B NEXT: low-overhead lightweight five-turn acceptance
AFTER PASS: model viability decision -> unchanged 31-turn benchmark
PRODUCT TARGET: one complete owner-use workflow
RELEASE GATE: required Data-Out and clean Windows proof remain mandatory
```

The current lightweight evidence is PARTIAL: one real 2K/128 response completed in about
13.7 seconds, but memory reached 95.9% and the five-turn test stopped. Do not treat this as
conversation acceptance or a permanent hardware profile.

Decision record: [Product-Evidence Operating Amendment](../decisions/2026-11-18-product-evidence-operating-amendment.md).

The October 27 sequence below remains applicable except where this amendment permits
bounded product evaluation before release certification is complete.

## Current command — owner operating sequence (2026-10-27)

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

## Historical command — owner operating sequence (2026-10-08; superseded 2026-10-23)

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

## Historical command — post-#405 release-control transition (2026-09-20) (superseded 2026-10-08)

```text
BETA_READINESS_SEQUENCE_V1: SUPERSEDED
POST-WAVE-C DOCUMENTATION CLOSEOUT: COMPLETE
verified main after Lane 5A rollback/restore proof: 868de9d92c701834f1c4fba422ab9c47a01ea33f
#397 through #405: COMPLETE / MERGED

#397 private-state routing safety          COMPLETE / MERGED
#398 deterministic DailyLoop               COMPLETE / MERGED
#399 What matters today UX                  COMPLETE / MERGED
#400 immediate follow-up grounding          COMPLETE / MERGED
#401 canonical read-only outcome truth      COMPLETE / MERGED
#402 user/history ranking                   COMPLETE / MERGED
#403 recommendation heading presentation   COMPLETE / MERGED
#404 startup/runtime health truth           COMPLETE / MERGED
#405 Home activity usefulness               COMPLETE / MERGED / LIVE-ACCEPTED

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

The daily-use presentation stabilization lane is closed. PR #405 passed its hosted
checks, exact-head review signal, protected merge, and merged-main Home replay before
and after restart. The first test-only synthetic cohort is complete (PR #438), and
PR #439 corrected its connected-user route expectation. The immediate blocker before
a new Windows candidate is the confirmed bounded local-boundary P1; #434 remains a
later frozen-candidate rerun, not the current implementation lane.

Google/provider expansion remains paused. Operational Continuity implementation remains paused.
New capabilities remain paused. Voice expansion remains paused. Broader UI work remains paused.
Other feature expansion remains paused. This
truth sync grants no new capability or execution authority. The older post-#394
command below is historical wherever it conflicts with this block.

## Historical command — post-#394 truth sync (2026-08-28)

```text
#388 COMPLETE
#368 COMPLETE
#387 COMPLETE / DOCS-ONLY
#393 COMPLETE / EXACT-HEAD PROOF POLICY
#394 GOOGLE WORKSPACE FOUNDATION COMPLETE / MERGED
main at reconciliation start: 691a397d14e93c1e0607a73de2ab54b9bbfc3cc2

Historical PR #335: OPEN / DRAFT / UNMERGED / UNTOUCHED
Implementation path: SUPERSEDED BY MERGED PR #394

NEXT: Google identity-only live proof
LATER / SEPARATE AUTHORIZATION REQUIRED: Google Tasks READ -> minimal Continuity -> owner daily-use proof
```

Do not add code unless the live identity proof exposes a bounded defect with separate approval.
This truth sync does not authorize Google domain-data reads, writes, new capabilities, Continuity,
or authority expansion. The older command-center material below is historical when it conflicts
with this block.

## Historical pre-#394 command center

## 2026-08-25 — Post-Wave-C documentation closeout complete

```text
CURRENT PLANNING STATE:
  Post-Wave-C documentation closeout — COMPLETE.
  Truth-hygiene provenance — PR #366 MERGED.
  Narration/front-door package — PR #378 MERGED / VERIFIED.
  #388 — COMPLETE / TRUTH-CHECKER PREREQUISITE SATISFIED.
  #368 — COMPLETE.
  #387 — COMPLETE / DOCS-ONLY.
  #393 — COMPLETE / EXACT-HEAD PROOF POLICY.
  #394 — GOOGLE WORKSPACE FOUNDATION COMPLETE / MERGED.
  PR #335 implementation path — SUPERSEDED BY MERGED PR #394.
  PR #335 state — OPEN / DRAFT / UNMERGED.

SUBSTATE:
  B1 COMPLETE / MERGED.
  B2 COMPLETE / MERGED.
  B3 COMPLETE / MERGED.
  B4 COMPLETE / MERGED.
  Wave C COMPLETE / MERGED / VALIDATED.
  validated_baseline_sha ec20a7146f7d6d55b8983cb7d6d3918d5fad9915.
  PR #365 merge / #366 branch base d5b0dc66259274076b8b7e1a8501bc8fee6b2e2c.
  PR #366 squash merge 4ddd46ad0c3e3c5db55e006680f4a426956581c1.
  PR #378 squash merge 67c3d8fd10e013eef466769cd4c8d96f75d27845.

B1 MERGE:
  PR #356 — MERGED
  reviewed head — 381dbaeca73786f789cc6e68fd3b6bf193296041
  squash merge — 969c369b453fffca0eb2b8dad65ff3f285df8fbc
  post-B1 sync #357 merge — 864ceba9747384b3bdca4a693dca938b3899864e

B2 MERGE:
  PR #358 — MERGED
  reviewed head — b95039c2dc483ad330205de5dac8e3b3f94d8836
  squash merge — e84a9d55f8575c687765b1df19e8f794b180599b
  post-B2 sync/current B3 base — b1dad94e08e2d01b1cd7f0cf43981cff80b0de2e

B3 MERGE:
  PR #360 — MERGED
  reviewed head — 3e8a68aa5d17712fbb2106f052e309a2f33e120e
  squash merge — 8cc67213bd7e06e862d50bc2c1bf29d8ac72f064
  post-B3 sync #361/B4 base — bb99a5edbc9397d6b96b91fe0e9fe01bf57f9bd1

B4 MERGE:
  PR #362 — MERGED
  reviewed head — 7b70a91b3a294e829a36edac067da7e4b567774e
  squash merge — 5c243a822f79ea09b0031124d4bafbf32d18842c

POST-B4 SYNC / WAVE C:
  PR #363 — MERGED
  merge/initial candidate — 404689ef07f42480966c59ba30c07db5c4f101e1
  PR #364 — MERGED
  reviewed head — 786c048df6dc4ed8f3c8245c5b365d4296f342f4
  squash merge/validated baseline — ec20a7146f7d6d55b8983cb7d6d3918d5fad9915

POST-WAVE-C DOCUMENTATION SYNC:
  PR #365 — MERGED
  merge/#366 branch base — d5b0dc66259274076b8b7e1a8501bc8fee6b2e2c
  runtime baseline change — NONE
  PR #366 — MERGED / truth-hygiene provenance
  squash merge — 4ddd46ad0c3e3c5db55e006680f4a426956581c1
  PR #378 — MERGED / narration-front-door package
  squash merge — 67c3d8fd10e013eef466769cd4c8d96f75d27845
  runtime validated-baseline change — NONE

B1 GENERATED-ARTIFACT EVIDENCE COMMIT:
  e668ec0c09df6e0d304427431e95a26619a9f507

CORRECTED PROOF:
  Ruff — PASS
  focused B1 tests — 13 PASS
  auditor/governance tests — 29 PASS
  operational consistency — PASS before/after generation
  runtime-doc drift — PASS before/after generation

FINGERPRINT:
  scope — behaviorally_active_v2
  existing-file count — 230
  runtime surface hash — c5cadfeff5db3e22fea0f1c2efeb05016765c20bb7cd24e33ad758361fd9acd9
  fingerprint hash — 9c0d4ee90572e3356811436bc490de13fb82fc1393c63aa5774b36fd05154f34

GENERATED OUTPUT:
  CURRENT_RUNTIME_STATE.md — regenerated
  RUNTIME_FINGERPRINT.md — regenerated
  BYPASS_SURFACES.md — regenerated identically
  _MOCs — excluded

HOSTED CI:
  Issue #354 = external account/billing infrastructure/open.
  Inspected Actions jobs executed zero steps.
  This is neither behavioral PASS nor behavioral FAIL evidence.
  Owner waiver accepted for the Wave C exit; hosted jobs remain NOT EXECUTED.

CURRENT ORDER:
  A1 / A2 / B1 / B2 / B3 / B4 / Wave C — COMPLETE.
  -> post-Wave-C documentation closeout — COMPLETE.
  -> PR #366 truth-hygiene provenance — MERGED.
  -> PR #378 narration/front-door package — MERGED / VERIFIED.
  -> #388 — COMPLETE / TRUTH-CHECKER PREREQUISITE SATISFIED.
  -> #368 — COMPLETE.
  -> #387 — COMPLETE / DOCS-ONLY.
  -> #393 — COMPLETE / EXACT-HEAD PROOF POLICY.
  -> #394 — GOOGLE WORKSPACE FOUNDATION COMPLETE / MERGED.
  -> historical PR #335 implementation path — SUPERSEDED BY MERGED PR #394.
  -> Google identity-only live proof.
  -> Google Tasks READ / first provider-backed Google evidence vertical.
  -> evidence-based Continuity warrant.

BLOCKED:
  #335 reconstruction until a later separate owner decision grants authorization.
  Google domain work beyond separately authorized future evidence lanes.
  Operational Continuity runtime.
```

Status: manual operational surface.

## Historical: what mattered (pre-#405)

B1's bounded P1/P2 corrections, exact-head proof, corrected generation, artifact publication, exact diff review, operational synchronization, and merge are complete. B2's capability-narration projection, consumer migration, review, and merge through PR #358 are also complete.

B3's bounded memory truth/provenance repair is complete and merged through PR #360. B4's bounded dependency-truth repair is complete and merged through PR #362. Post-B4 sync #363 established `404689ef...` as the Wave C initial candidate. Wave C merged through PR #364; the complete non-hosted proof passed on exact baseline `ec20a714...`, which remains the immutable validated baseline under the explicit owner evidence waiver. PR #365 later merged documentation-only synchronization at `d5b0dc66...`; PR #366 merged the truth-hygiene contract at `4ddd46ad...`; PR #378 merged and was verified at `67c3d8fd...`. None of those documentation/truth commits established a new runtime validated baseline.

The post-Wave-C documentation closeout, Issues #388/#368/#387, the #393 proof policy, and the merged #394 Google Workspace Foundation are complete. Historical PR #335 is superseded as an implementation path and is not an active engineering lane.

## Permanent evidence discipline

```text
implementation != executed proof
request accepted != effect verified
generated structure != semantic correctness
connection != capability
capability != authority
OAuth scope != Nova authority
memory != Operational Continuity
current HEAD != immutable validated baseline
prior candidate PASS != corrected-head PASS
```

## Not active

```text
B3 memory architecture beyond the completed bounded truth/provenance repair
B4 dependency modernization or packaging redesign beyond the completed repair
Wave C redesign, capability expansion, or repairs without reproduced evidence
historical PR #335 reconstruction or merge (superseded by merged PR #394)
Google Tasks domain work
Gmail expansion
Google Calendar writes
Operational Continuity runtime
broad multi-provider routing
large graph/memory infrastructure
predictive learning
multi-agent orchestration
broad browser/computer-use
expanded OpenClaw autonomy
autonomous business operation
broad SaaS productization
Protection Wall runtime expansion
```

## Historical handoff (pre-#405)

Post-Wave-C documentation closeout, #388/#368/#387, #393, and #394 are complete. The next input is Google identity-only live proof of the merged foundation. Historical PR #335 is superseded and must not be reconstructed. No Google Tasks, domain-data, or write implementation begins without separate reviewed authorization.
