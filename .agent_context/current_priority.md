# Current Priority

## Current approved work — offline hosted conversation pilot (2026-12-19)

The owner approved fictional, default-off offline pilot preparation. No live API
request, real credential use, spending, budget increase, new capability, or HOLD lift
is authorized. See `docs/decisions/2026-12-19-hosted-conversation-pilot.md`.
The November local-model evaluation sequence below is deferred while this bounded
pilot is prepared; its historical evidence remains valid within its tested scope.

## Current owner operating amendment — 2026-11-18

```text
OWNER_OPERATING_AMENDMENT_2026_11_18: ACTIVE
TRACK A: safe local operation
TRACK B: product evidence
NEXT: low-overhead lightweight five-turn acceptance
THEN: model viability decision
THEN: unchanged 31-turn benchmark only after the lightweight gate passes
RELEASE GATE: full required Data-Out + Windows release proof before distribution
```

Immediate truth: backend startup and model identity are accepted on the isolated baseline.
The 2K/128 profile completed one useful response in about 13.7 seconds but reached 95.9%
RAM use; the five-turn test remains unproven. Test-only evaluation is authorized. Permanent
profile defaults, provider expansion, stronger-model access, and distribution are not.

See `docs/decisions/2026-11-18-product-evidence-operating-amendment.md`.

The October 27 sequence below remains in force except where the amendment allows bounded
Track B evaluation before complete release certification.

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

## Historical freeze — 2026-10-05 (superseded 2026-10-08)

FROZEN 2026-10-05 at main 1dfd6862: no new work. See README known limitations. Resume only per the day-30 nova-guard decision.

Superseded 2026-10-08: Guard metrics do not gate Nova; work resumes only under the owner
operating sequence above.

## Historical Alpha 0 decision — 2026-10-02 (superseded 2026-10-08)

```text
ALPHA_0_SEQUENCE: SUPERSEDED
sanitized protected main: 34b8adc6952fb0698bfb2975e68b3f8a15610628
verified main 868de9d9 (below): HISTORICAL

ALPHA 0 CONTRACT:
- local-only; actual-peer locality closed for HTTP and WebSocket
- remote bridge DISABLED IN CODE (refuses in every configuration)
- no reachable restore/recovery activation; no recovery, restore, or upgrade claims
- built only from a clean exact-SHA export plus artifact forbidden-content scan
- every provider toggle blocks every corresponding outbound path
- attributable to exact source SHA and proof package

SEQUENCE:
1. Locality closure (missing peer fails closed; no production testclient/testserver;
   one bind check for every launcher; /docs, /redoc, /openapi.json restricted; real TCP/WS tests)
2. Remote bridge disabled in code
3. Authorization input + timeout/receipt repairs (negation-safe confirmation;
   APPROVAL_GRANTED persisted; durable outcome-unknown + retry hold; concurrency proof)
4. Provider-toggle / Data-Out enforcement (caps 31, 48, 62, general-chat deep mode)
5. Clean-export installer pipeline + artifact-content scan
6. Alpha 0 combined proof (A-set)
7. New attributable Windows artifact
8. One external technical Windows operator
9. Evidence-driven corrections
10. Recovery adoption with restrictive restore semantics
11. Full locality + authorization + recovery proof (A-set + R-set)
12. Frozen private-beta candidate
13. Three-user private beta

ALSO REQUIRED: inspect any archived earlier installer; if it contains src\data,
provider_keys.json, credentials, or runtime state, treat affected credentials as exposed and rotate.

NOT AUTHORIZED: bridge repair/redesign, recovery wiring before step 10,
new capabilities, connector expansion, broad documentation synchronization.
```

Coordination and handoffs for active work live in `.agent_context/handoffs/`.
Those files are collaboration records, not runtime truth or execution authority.

## Historical post-#405 beta-readiness truth — 2026-09-20 (superseded 2026-10-08)

```text
BETA_READINESS_SEQUENCE_V1: SUPERSEDED
POST-WAVE-C DOCUMENTATION CLOSEOUT: COMPLETE
verified main after Lane 5A rollback/restore proof: 868de9d92c701834f1c4fba422ab9c47a01ea33f

#397 through #405: COMPLETE / MERGED
daily operating loop: STABLE
startup health truth: VERIFIED
Home activity usefulness: LIVE-ACCEPTED BEFORE/AFTER RESTART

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

Keep #406 bounded to deterministic unique memory identity, collision regression
coverage, unambiguous ID-addressed mutation, and explicit handling of existing
duplicate persisted IDs. It does not authorize a memory redesign.

Google/provider expansion remains paused. Operational Continuity implementation remains paused.
New capabilities remain paused. Voice expansion remains paused. Broader UI work remains paused.
Other feature expansion remains paused. Intelligence remains separate from authority. This truth sync
does not grant new execution authority. Older priority text below is historical
wherever it conflicts with this block.

## Historical post-#394 truth — 2026-08-28

```text
#388: COMPLETE
#368: COMPLETE
#387: COMPLETE / DOCS-ONLY
#393: COMPLETE / EXACT-HEAD PROOF POLICY
#394: GOOGLE WORKSPACE FOUNDATION COMPLETE / MERGED
verified repository head at sync start: 691a397d14e93c1e0607a73de2ab54b9bbfc3cc2

Historical PR #335: OPEN / DRAFT / UNMERGED / UNTOUCHED
Implementation path: SUPERSEDED BY MERGED PR #394
Use #335 as historical reference only; do not reconstruct or merge it.

NEXT AUTHORIZED INPUT: Google identity-only live proof against the merged #394 foundation.
LATER, SEPARATELY AUTHORIZED: Google Tasks READ -> minimal Continuity -> owner daily-use proof.
```

The identity proof is proof-only: connect, confirm account identity and exact scopes, verify
encrypted credential storage and status, exercise refresh/reconnect/revoke/disconnect, and check
that tokens never leak. It adds no capability and authorizes no Google domain-data access.
Google Tasks READ, Continuity implementation, Gmail, Google writes, external writes, and broader
authority remain unstarted and require their own reviewed authorization.

## Historical pre-#394 handoff (superseded by the block above)

## Post-Wave-C Documentation Closeout — COMPLETE — 2026-08-25

Current planning lane:

```text
B2: COMPLETE / MERGED
B3: COMPLETE / MERGED
B4: COMPLETE / MERGED
WAVE C: COMPLETE / MERGED / VALIDATED
POST-WAVE-C DOCUMENTATION CLOSEOUT: COMPLETE
truth-hygiene provenance: PR #366 MERGED
narration/front-door package: PR #378 MERGED
#388: COMPLETE / TRUTH-CHECKER PREREQUISITE SATISFIED
#368: COMPLETE
#387: COMPLETE / DOCS-ONLY
PR #335 implementation path: SUPERSEDED BY MERGED PR #394
PR #335 state: OPEN / DRAFT / UNMERGED
post_wave_c_sync_sha: d5b0dc66259274076b8b7e1a8501bc8fee6b2e2c
post_closeout_narration_merge_sha: 67c3d8fd10e013eef466769cd4c8d96f75d27845
validated_baseline_sha: ec20a7146f7d6d55b8983cb7d6d3918d5fad9915
```

Handoff anchors:

```text
Wave C initial candidate: 404689ef07f42480966c59ba30c07db5c4f101e1
B1 reviewed head: 381dbaeca73786f789cc6e68fd3b6bf193296041
B1 generated-artifact commit: e668ec0c09df6e0d304427431e95a26619a9f507
B1 PR #356: MERGED
B2 reviewed head: b95039c2dc483ad330205de5dac8e3b3f94d8836
B2 PR #358: MERGED
B2 squash merge: e84a9d55f8575c687765b1df19e8f794b180599b
post-B2 sync #359 merge: b1dad94e08e2d01b1cd7f0cf43981cff80b0de2e
B3 reviewed head: 3e8a68aa5d17712fbb2106f052e309a2f33e120e
B3 PR #360: MERGED
B3 squash merge: 8cc67213bd7e06e862d50bc2c1bf29d8ac72f064
post-B3 sync #361 merge: bb99a5edbc9397d6b96b91fe0e9fe01bf57f9bd1
B4 reviewed head: 7b70a91b3a294e829a36edac067da7e4b567774e
B4 PR #362: MERGED
B4 squash merge: 5c243a822f79ea09b0031124d4bafbf32d18842c
post-B4 sync #363 merge: 404689ef07f42480966c59ba30c07db5c4f101e1
Wave C PR #364: MERGED
PR #364 reviewed head: 786c048df6dc4ed8f3c8245c5b365d4296f342f4
PR #364 squash merge / validated_baseline_sha: ec20a7146f7d6d55b8983cb7d6d3918d5fad9915
PR #365 documentation sync / PR #366 branch base: d5b0dc66259274076b8b7e1a8501bc8fee6b2e2c
PR #366: MERGED / post-Wave-C truth-hygiene contract package
PR #366 squash merge: 4ddd46ad0c3e3c5db55e006680f4a426956581c1
PR #378 reviewed head: 84222288335c399c1ffa73186858e8ba84e9a64a
PR #378: MERGED / narration-front-door closeout package
PR #378 squash merge: 67c3d8fd10e013eef466769cd4c8d96f75d27845
```

B1 through B4 and Wave C are complete and merged. Their proof, generated truth, operational synchronization, and review records remain evidence only for the revisions and environments actually exercised. The complete Wave C non-hosted proof passed on exact validated baseline `ec20a714...`; the owner waived GitHub-hosted Actions as a required evidence source while preserving their `NOT EXECUTED` classification. PR #365, PR #366, and PR #378 later advanced `main` with documentation/truth synchronization only and did not establish a new runtime validated baseline.

## Completed gates

```text
Wave A1 — MERGED via PR #353
  f25c798c7cb488495a343068463e9214cab0a763

Wave A2 — MERGED via PR #355
  060380f2e8c6437ff888773f0078647547ff4622

Wave B1 — MERGED via PR #356
  reviewed head: 381dbaeca73786f789cc6e68fd3b6bf193296041
  squash merge: 969c369b453fffca0eb2b8dad65ff3f285df8fbc
  proof / generated truth / operational truth / final review: COMPLETE

Wave B2 — MERGED via PR #358
  reviewed head: b95039c2dc483ad330205de5dac8e3b3f94d8836
  squash merge: e84a9d55f8575c687765b1df19e8f794b180599b
  capability narration projection / consumer migration / review: COMPLETE

Wave B3 — MERGED via PR #360
  reviewed head: 3e8a68aa5d17712fbb2106f052e309a2f33e120e
  squash merge: 8cc67213bd7e06e862d50bc2c1bf29d8ac72f064
  bounded memory truth / provenance / review: COMPLETE

Wave B4 — MERGED via PR #362
  reviewed head: 7b70a91b3a294e829a36edac067da7e4b567774e
  squash merge: 5c243a822f79ea09b0031124d4bafbf32d18842c
  canonical dependency truth / compatibility projection / install proof: COMPLETE
```

Issue #354 remains open as a separate account/billing infrastructure issue. Its zero-step jobs are neither behavioral PASS nor behavioral FAIL. The owner waived hosted execution as a mandatory Wave C exit source; the issue is not Nova runtime evidence.

## B1 completed evidence

```text
Ruff: PASS
focused B1 tests: 13 PASS
auditor/governance tests: 29 PASS
operational consistency: PASS before/after generation
runtime-doc drift: PASS before/after generation
scope_version: behaviorally_active_v2
runtime_surface_file_count: 230 existing files
runtime_surface_hash: c5cadfeff5db3e22fea0f1c2efeb05016765c20bb7cd24e33ad758361fd9acd9
runtime_fingerprint_hash: 9c0d4ee90572e3356811436bc490de13fb82fc1393c63aa5774b36fd05154f34
generated-artifact commit: e668ec0c09df6e0d304427431e95a26619a9f507
_MOCs: excluded
exact A2-to-B1 diff: CLEAN
```

## Historical action — Issue #368 bounded technical lane (complete)

This historical section records the pre-#394 decision boundary. Issues #368 and #387 are now complete, and merged PR #394 superseded PR #335 as the implementation path.

This state transition does not authorize runtime, generated-artifact, capability, OAuth/Google, #335, Google domain-data, OpenClaw-authority, provider-routing, external-write, or Operational Continuity changes.

The merged B2 projection preserves these distinct fields:

```text
exists
enabled
configured
verification_status
available_on_this_path
requires_approval
authority_class
```

`authorized` remains request-specific, not static capability metadata. Connection, capability, OAuth scope, and Nova authority remain distinct.

B3 is complete: ordinary chat no longer silently creates authoritative personal memory; explicit and observed memory remain distinct; provenance, confidence, conflict, supersession, and promotion semantics remain visible. Superseded history is not current memory.

B4 is complete: `pyproject.toml` is canonical dependency truth; requirements-style compatibility surfaces are mechanically checked; the historical `python-multipart` mismatch is resolved; and the supported install path was proven on the reviewed B4 revision. Do not reopen or redesign packaging without new evidence.

Wave C is complete. Exact validated-baseline proof passed and `validated_baseline_sha` is `ec20a7146f7d6d55b8983cb7d6d3918d5fad9915`. PR #365, #366, and #378 are later documentation/truth provenance and are not new runtime validated baselines. Documentation closeout is complete at this revision, but #335 reconstruction still requires a later separate owner decision.

## Google Foundation / CI state

PR #335 remains:

```text
OPEN / DRAFT / UNMERGED
head: befb69ef75881a9f418472549b64243219c138f9
historical base: c44b6d0cd72f0f91a6ec517427ad3fe2076beb30
Foundation/auth/identity only
```

Do not modify, reconstruct, rebase, or merge historical PR #335; merged PR #394 supersedes that implementation path.

Issue #354 remains:

```text
infrastructure/open
zero-step hosted Actions
not behavioral pass/fail evidence
external account/billing limitation
owner-waived as mandatory Wave C exit evidence
```

## Ordered sequence

```text
B1 COMPLETE / MERGED
-> B2 capability narration / COMPLETE / MERGED
-> B3 memory governance / COMPLETE / MERGED
-> B4 reproducibility hygiene / COMPLETE / MERGED
-> Wave C proof / semantic-contract stabilization / COMPLETE / MERGED / VALIDATED
-> post-Wave-C truth-hygiene provenance / PR #366 / COMPLETE / MERGED
-> narration/front-door closeout package / PR #378 / COMPLETE / MERGED
-> post-Wave-C documentation closeout / COMPLETE
-> #388 / COMPLETE / TRUTH-CHECKER PREREQUISITE SATISFIED
-> #368 / COMPLETE
-> #387 / COMPLETE / DOCS-ONLY
-> #393 / COMPLETE / EXACT-HEAD PROOF POLICY
-> #394 / GOOGLE WORKSPACE FOUNDATION COMPLETE / MERGED
-> historical PR #335 implementation path / SUPERSEDED BY MERGED PR #394
-> Google identity-only live proof
-> Google Tasks READ / first provider-backed Google evidence vertical
-> evidence-based Operational Continuity warrant
```

B1 through B4, Wave C, the post-Wave-C documentation closeout, Issues #388/#368/#387, the #393 proof policy, and the #394 Google Workspace Foundation are complete. Historical PR #335 is not a current lane and must not be reconstructed.

## Scope lock

Wave C authorization and the bounded documentation-closeout work are complete and closed at this revision. This completion sync does not authorize broader post-Wave-C work. Do not reopen Wave C or begin the next substantive engineering lane without separate authorization:

```text
memory architecture beyond the completed B3 truth/provenance repair
dependency modernization, unrelated upgrades, or packaging redesign beyond completed B4
Wave C reopening, capability expansion, or repairs without reproduced evidence
network behavior / NetworkMediator wiring
capability registry
OAuth / #335
Google domain-data access
Operational Continuity runtime
OpenClaw authority
provider routing
external-write behavior
README/front-door rewrite outside separately reviewed documentation closeout
_MOCs publication / Obsidian overlay refresh
```

## Permanent truth boundaries

```text
connection != capability
capability != authority
OAuth scope != Nova authority
recommendation != permission
request acceptance != verified effect
memory != Operational Continuity
current HEAD != immutable validated baseline
```

Generated evidence is authoritative only for what its generator mechanically measures. Tests prove only the revision/environment/scope actually exercised. A proof PASS on `f44cb8b8...` does not automatically prove a later corrective head.
