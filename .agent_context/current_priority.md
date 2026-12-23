# Current Priority

## Active checkpoint

- **Only task** — reduce and validate Codex context use on [PR #574](https://github.com/christopherbdaugherty96/NovaLIS/pull/574), branch `codex/shorten-agent-reading-3fd09dd6`.
- **Resume** — check the latest head and checks. Review the instructions and status redirects, run `python scripts/check_operational_truth_consistency.py` and compare the same tasks against the base. See the PR for measurements and limitations.
- **Exit** — efficiency changes validated and reviewed. The 60–80% target concerns avoidable input. Record actual usage separately when available.
- **Paused** — PR #573, all Nova runtime work and unrelated development. Preserve existing work, security, approvals and HOLDs. No automatic restart or merge.

## Standing decisions

The following records constrain future work. Their sequencing applies only within
authorized scope. Use the checkpoint above for the current assignment.

The [December 19 pilot](../docs/decisions/2026-12-19-hosted-conversation-pilot.md)
is fictional, offline and default-off, with a two-attempt limit and $0.61 ceiling.
No live API requests, real credentials, spending, hosted activation, budget
increase, new capability or change to Data-Out, B0, desktop or distribution HOLDs.

### Product evidence amendment — 2026-11-18

```text
OWNER_OPERATING_AMENDMENT_2026_11_18: ACTIVE
TRACK A: safe local operation
TRACK B: product evidence
NEXT: low-overhead lightweight five-turn acceptance
THEN: model viability decision
THEN: unchanged 31-turn benchmark only after the lightweight gate passes
RELEASE GATE: full required Data-Out + Windows release proof before distribution
```

Dated evidence: backend startup and model identity are accepted on the isolated baseline.
The 2K/128 profile completed one useful response in about 13.7 seconds but reached 95.9%
RAM use; the five-turn test remains unproven. Test-only evaluation is authorized. Permanent
profile defaults, provider expansion, stronger-model access, and distribution are not.

See `docs/decisions/2026-11-18-product-evidence-operating-amendment.md`.

The October 27 sequence below remains in force except where the amendment allows bounded
Track B evaluation before complete release certification.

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

## Historical evidence

[Full prior checkpoint, proof records, decisions and handoffs](https://github.com/christopherbdaugherty96/NovaLIS/blob/4f4c18baeec93442c52957155934bea601cddc3d/.agent_context/current_priority.md#L63-L463).
PR #394 superseded #335. Do not modify, reconstruct, rebase or merge #335.
Preserve the exact-revision proof policy (#393). The #354 hosted CI waiver
was limited to Wave C. Jobs with zero executed steps prove no behavior.

```text
OWNER_OPERATING_SEQUENCE_2026_10_23: HISTORICAL
NEXT: T1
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
