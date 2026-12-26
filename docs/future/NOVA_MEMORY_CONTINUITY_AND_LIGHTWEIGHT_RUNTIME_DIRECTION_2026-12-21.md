# NovaLIS — Owner-Approved Memory, Continuity and Lightweight Runtime Direction

**Date:** 2026-12-21  
**Status:** Owner-approved December 21 planning direction. December 23 product proposals are for evaluation only.  
**Reference revision:** `3fd09dd6e3b20c9d6c1dda0e0fd73cbed09eb3e2` (PR #571)  
**Audience:** future Codex sessions, maintainers and architecture reviewers.

This document records the owner's approval of the planning direction discussed on 2026-12-21, including the expanded personal knowledge vault. It is a handoff and prioritization record; it does not authorize implementation, merge, deployment, provider activation, external disclosure, spending, changes to personal state, or lifting any existing HOLD. Re-read current main and the active owner sequence before starting any work. If newer evidence conflicts with this dated record, explicitly reconcile it rather than silently replacing the active scope.

## Executive summary

- Preserve Nova as a governed, local-first personal intelligence application: Awareness → Decision → Authority → Execution → Outcome, connected by Continuity.
- An 8 GB Windows laptop has genuine local inference constraints, but is not proven incapable of running Nova's core. Application overhead, model inference, Windows pressure and development/verification infrastructure are separate resource problems. Measure before recommending new hardware or a rewrite.
- Prioritize a reliable lightweight core, with optional reasoning and knowledge retrieval invoked when needed. Preserve explicitly enabled essential services and governance.
- Finish the bounded offline replay review in [#573](https://github.com/christopherbdaugherty96/NovaLIS/pull/573) first. The recent synthetic pilot is not evidence of live reasoning or dynamic hosted continuity.
- Before benchmarking, establish repeatable desktop startup, use and shutdown within the existing gates. Then attribute resource consumption using comparable measurements on the owner's actual Windows machine, subject to separate authorization.
- Consolidate relevant conversation and governed memory into a bounded context package; reuse the existing Second Brain work, rather than create another memory engine.
- Expand the intended Obsidian-based knowledge workspace (working name: Christopher's Knowledge Vault) to the full personal knowledge ecosystem, not just software projects or prior conversation. Start only with a fictional, isolated, read-only vault experiment.
- Preserve original sources of truth, confidence/provenance, confidentiality, explicit authorization and inspectable receipts. Knowledge can inform decisions; it cannot authorize them.
- Prove one dependable daily-use flow before adding capabilities, autonomy, new databases, providers or dashboard surfaces.

## 1. Recorded baseline and evidence

The frozen B0 baseline dated 2026-12-17 at `049da800` classified 27 capabilities: 0 fully operationally verified, 17 blocked by security/authorization, 3 blocked by configuration/dependencies, 7 unverified. This is a complete operational verification classification, not a count of implemented components. The frozen evidence remains unchanged. Bounded post-B0 local calendar/memory/reminder demonstrations are not reclassification or full desktop acceptance.

Latest main at the review reference revision contains [PR #571](https://github.com/christopherbdaugherty96/NovaLIS/pull/571); the returned main workflow runs were successful at review time. An older open [PR #459](https://github.com/christopherbdaugherty96/NovaLIS/pull/459) records a consumer North Star proposal, not current runtime proof. Do not close or merge it as a side effect of this handoff.

| Evidence | What was demonstrated or changed | Limit |
|---|---|---|
| [#243](https://github.com/christopherbdaugherty96/NovaLIS/pull/243) | Second Brain schemas, parsing, wikilinks and read-only vault lint; 75 reported foundation tests | Not an operational vault query/context integration |
| [#360](https://github.com/christopherbdaugherty96/NovaLIS/pull/360) | Explicit durable memory, provenance, correction, supersession/deletion and restart evidence | Not autonomous learning or broad model-based conversation |
| [#465](https://github.com/christopherbdaugherty96/NovaLIS/pull/465) | Typed shared conversation timeline, bounded history, relevant labeled context | Local model diagnostics did not establish consistently low latency or general continuity |
| [#533](https://github.com/christopherbdaugherty96/NovaLIS/pull/533) | Streamed ledger append validation; one paired Windows launcher comparison: 169.5 s → 103.5 s and peak single monitored child working set 3,042.7 → 91.6 MiB | Specific isolated process measurement (~97% reduction); not whole-app memory, not a repeated controlled benchmark |
| [#561](https://github.com/christopherbdaugherty96/NovaLIS/pull/561) | Isolated no-model Windows startup RAM preflight 61/61, minimum 2,098 MiB; original prompts 4/4, memory sources 5/5; no automatic governed refresh attempts in five minutes | No production cutover or full desktop acceptance |
| [#562](https://github.com/christopherbdaugherty96/NovaLIS/pull/562) | Truthful calendar availability responses | Not complete calendar acceptance |
| [#563](https://github.com/christopherbdaugherty96/NovaLIS/pull/563) | Default-off hosted transport seam | No production composition, live API traffic or established recovery proof |
| [#565–567](https://github.com/christopherbdaugherty96/NovaLIS/pull/567) | Repository presentation, B0 hash documentation correction and dependency graph rescan trigger | Verify dependency alerts independently; no security waiver |
| [#568](https://github.com/christopherbdaugherty96/NovaLIS/pull/568) | Reminder ID collision repair and receipt correlation | Not visible Windows notification proof |
| [#569](https://github.com/christopherbdaugherty96/NovaLIS/pull/569) | Four-turn fictional WebSocket sequence: two news fixtures, story 2, unrelated topic, return to story 2; two mocked hosted calls | Second fixed request used prior user prompts/source facts, not first provider answer; no live continuity proof |
| [#570](https://github.com/christopherbdaugherty96/NovaLIS/pull/570) | Reject incomplete/failed/cancelled responses and preserve accounting uncertainty handling | Default-off validator repair, no activation |
| [#571](https://github.com/christopherbdaugherty96/NovaLIS/pull/571) | Simulated attempt status, modeled usage and truthful failures in normal chat | Modeled usage is not actual billing |

Historical hardware readings and local-model trials were constrained by Windows memory/disk pressure. The physical laptop's present effective configuration and a direct, matched Ollama-versus-Nova comparison were **not** acquired during this review. A prior VM/power-loss proof environment requirement is distinct from an end-user application requirement. Intermittent WebSocket teardown and historical startup/deployment issues remain to be diagnosed where they affect the authorized lane. Do not infer that all test passes verify an application release.

## 2. Architecture direction: one Nova, not a parallel rewrite

| Runtime responsibility | Proposed operating profile |
|---|---|
| Lightweight core | Conversation/session state, deterministic interpretation and routing, explicit memory operations, permissions, governor mediation, truthful outcomes |
| Enabled essential services | Required reminder delivery and other explicitly configured responsibilities; measure lifecycle and preserve reliability |
| On-demand reasoning | Local Ollama behind existing admission and context constraints; optional separately approved hosted reasoning, never automatic unauthorized fallback |
| On-demand knowledge | Bounded retrieval of relevant notes, facts, decisions and references; no whole-vault prompt injection |
| Governed execution | Existing GovernorMediator → Governor → CapabilityRegistry → ExecuteBoundary → Executor → ledger/receipt boundaries |
| Development/verification tools | Separate from the normally running end-user application where safe |

Keep local operation meaningful when a model is unavailable. Deterministic actions and reads should not require model loading if already supported. Do not disable safety checks, alter notification responsibilities, or loosen authority merely to improve performance. Reuse existing OpenClaw integration boundaries for eligible automation; do not replace Nova with a tool wrapper.

## 3. Laptop resource attribution

Investigate the effective configuration; source defaults are not proof of actual loaded settings. At the review reference, source defaults included primary `gemma4:e4b`, separate fallback `gemma2:2b`, context capacity 32,768, generation cap 512, and a declared keep-alive value. The example lightweight profile used 2,048 context and 128 output tokens with a smaller model. The declared keep-alive was not shown to be present in the manager's strict approved request shape. Review request-shape constraints before changing options. A 16× configured context capacity does not imply 16× memory usage.

Investigate startup probes and services, model loading/residency, dashboard polling, ledger growth/validation, per-request runtime checks, context construction and the intentional terminal-output integrity behavior. Do not mistake UI time before visible output for model generation time.

### Proposed matched benchmark (separate authorization on the actual laptop)

1. Record Windows idle baseline: physical RAM, available memory, committed memory/headroom, disk free space and relevant process tree.
2. Observe Nova core startup and representative deterministic requests with no model loaded, retaining the approved service profile.
3. If separately authorized, run direct local Ollama with fictional data and identical model digest, messages, prompt/context budget and generation options.
4. Run the equivalent governed Nova request under the same conditions; compare cold and warm cases and repeat enough times to identify variation.
5. Observe startup/readiness, repeated turns, idle behavior, shutdown/restart and memory residency. Attribute costs incrementally rather than disabling components blindly.

Record private working set and commit (avoid double-counting shared pages), CPU, disk I/O/free space, time to first visible output, prompt evaluation and generation times, end-to-end latency, model options and any gate failures. Save only permitted sanitized evidence. The previous safeguards remain in force; do not bypass preflight, terminate unrelated processes, change startup defaults, perform power-loss tests, or use actual private data without separate authorization. Cloud-run metrics must not be represented as measurements of the owner's laptop.

**Decision rule:** optimize a reproduced bottleneck, select the least intrusive repair, retest with the same fixture, and present remaining model-versus-application constraints. No hardware purchase or large redesign is established as necessary.

## 4. Memory and continuity contract

Keep distinct layers, not competing sources of truth:

- **Session:** recent complete turns, active topics, structured deterministic results, unresolved references. Retained history does not automatically become durable personal fact.
- **Governed durable memory:** confirmed explicit facts/preferences; provenance, supersession, conflicts and deletion. Candidate or legacy information stays labeled and cannot silently promote itself.
- **Knowledge vault:** linked Markdown notes, project checkpoints, research, document references and approved summaries; non-authorizing, human-readable and portable.
- **Operational truth:** original calendar/file/service state, runtime evidence and ledger receipts according to their separate responsibilities. A note, plan or model claim is not execution proof.

Inspect existing context selection and assembly, including `brain_server.py`, `general_chat_runtime.py`, `context_pack.py` and existing memory stores. Earlier review found multiple bounded retrieval inputs, limited lexical ranking and potential provenance/freshness/warning loss across the context bridge (including unavailable-versus-no-match ambiguity). Reproduce on current code before labeling defects. Use a single bounded, relevance-ranked context contract where practical: source identity, authority label, freshness, why selected, scope, conflict/stale indicators, unavailable state, and explicit budget. No unreviewed vault note may become system instruction, permission, or tool command.

The near-term bounded replay design is narrower than general memory: the second fixture request may receive only the first completed, settled, same-session plain-text assistant answer. A proposed 512-byte UTF-8 maximum rejects overlong input rather than silently truncating. Validate session correlation, exact allowed composition and plain-text bounds; reject incomplete, failed, unsettled, oversized or cross-session responses. Test distinctive first-answer detail recall and source-grounding in the return answer with synthetic responses. Keep the existing two-attempt cap, proposed $0.61 ceiling, default-off composition, disclosure constraints, accounting and HOLDs. Review the exact design before any code change; no actual provider traffic.

## 5. Expanded personal knowledge vault

The approved scope is an eventual comprehensive personal knowledge workspace, not a vault limited to Nova's development history. These are **logical navigation domains** (maps of content, tags, properties or folders), not a requirement to create all folders or connectors now. The existing Second Brain raw/knowledge/entities/concepts/synthesis/proposals/logs/templates/indexes layout and schemas should be reused; reconcile domain views with that structure rather than creating a rival physical hierarchy.

| Domain | Intended contents (generic examples only) |
|---|---|
| Inbox | Quick capture, unprocessed notes, ideas, review queue |
| Personal | Profile, preferences, goals, important decisions and records |
| Files and documents | References to original files, documents, PDFs, receipts and permitted excerpts |
| Projects | Current state, decisions, roadmaps, research, checkpoints and dependencies |
| Career and work | Resume references, employment records, applications, interviews, professional development |
| Education and study | Courses, notes, study plans, assessments, certifications and learning progress |
| Calendar and schedule | References/snapshots of events, appointments, deadlines and recurring responsibilities |
| Finances (restricted) | Budgeting, goals and references to sensitive records |
| Health and wellness (restricted) | Permitted notes and references to sensitive records |
| Home and daily life | Responsibilities, maintenance, purchases, transportation and household organization |
| People and relationships | Permitted contacts, relationship context and important interactions |
| Ideas and research | Brainstorming, investigations, opportunities and concepts |
| Notes and journal | Daily notes, reflections, meetings and observations |
| Goals and planning | Short/long-term goals, action plans, progress, open commitments |
| Conversation and continuity | Reviewed summaries, topic checkpoints, open questions and decision history |
| Archive | Completed projects, historical entries and superseded notes |

**Privacy/source ownership:** the actual vault is private and outside the public Git repository; only schemas, fictional fixtures and sanitized architecture documentation belong in the public project. The public repo's documentation overlay is not the private owner vault. Prefer references to original documents rather than wholesale copying. Calendar and document providers remain authoritative for live state. Permission for one source or past conversation is not blanket permission to retrieve, ingest, store, sync, disclose or modify another. Sensitive domains require explicit scoped access. Keep derived excerpts and indexes governed by deletion, correction and source-access rules. No real personal files, credentials, medical/financial/legal details or conversation transcripts are included in this planning document. External model disclosure must be separately reviewed, specifically authorized and bounded.

Cross-domain examples: “What should I focus on today?”, “Where did I leave off studying?”, “Continue working on my project”, “What responsibilities have I forgotten?” Retrieve a small selection of relevant, current, permitted evidence; distinguish unavailable sources from an empty result and uncertain knowledge from confirmed facts. Never claim an action without a verified outcome.

### First knowledge pilot

Use existing [Second Brain Foundation](../../future/brain/SECOND_BRAIN_FOUNDATION.md), [Obsidian research and implementation plan](NOVA_SECOND_BRAIN_OBSIDIAN_RESEARCH_AND_IMPLEMENTATION_PLAN_2026-05-18.md), and [implementation backlog](../../future/brain/second_brain/implementation_backlog.md). The repo includes a planning vault scaffold and read-only foundations, not the finished query/index/context bridge. Verify current paths/contracts before implementation. Start with a small isolated fictional vault, deterministic bounded lexical/relationship retrieval and existing schemas. Defer vector search, embedding services, watchers, MCP/REST expansion, automatic writes/promotion and knowledge-graph UI until a measured gap justifies them. Retain human review for any future proposed writes.

Evaluate exact and paraphrased recall, topic return after distraction, restart persistence where authorized, source grounding, stale/corrected/deleted/conflicting notes, missing/unavailable sources, cross-session/domain leakage, prompt-injection-like note content, prohibited disclosure and no new authority. Record retrieval quality, prompt size, memory and latency. Compare against the existing context path before expanding.

## 6. Prioritized work sequence and gates

| Order | Lane | Evidence required before considering progression |
|---|---|---|
| 1 | Current offline conversation replay | Review #573 for exact same-session replay of one settled answer, distinctive-detail recall, negative cases and truthful accounting. Further implementation needs separate approval. |
| 2 | Desktop reliability and lightweight runtime attribution | Verify startup, operation and shutdown before matched, authorized Windows baseline/core/direct model/Nova model runs. Isolate measured bottlenecks. |
| 3 | Targeted optimization | Reproduced issue and matched before/after evidence; preserve existing constraints, essential services and truthful receipts |
| 4 | Context consolidation | Reproduced relevance/provenance issues; bounded context contract, unavailable/conflict/deletion and continuity regression evidence |
| 5 | Read-only Second Brain pilot | Fictional vault retrieval, privacy isolation, non-authorizing boundary and resource/quality evidence |
| 6 | Daily-use evaluation | Evaluate reasoning with authorized inference, verify existing capabilities, then trial one bounded daily workflow. Desktop and B0 acceptance remain separate decisions. |

Do not execute all lanes at once. No parallel capability expansion, unattended autonomy, new paid provider path, or mass refactor based on this record. Review decisions against actual evidence and the active owner sequence. Preserve B0, desktop, release, recovery and Data-Out HOLDs. The full operational and live-hosted gates remain separate; the proposed ceiling is not payment authorization.

### Proposed owner outcomes — December 23

The [Consumer North Star proposal (#459)](https://github.com/christopherbdaugherty96/NovaLIS/pull/459) asks whether Nova keeps important things from slipping through the cracks. Its interface is a proposal, not a shipped feature or a change to gate order.

- **Today** surfaces priorities, commitments and a Morning Brief. News intelligence and Topic/Story Watch should explain what changed since the last update and cite the source.
- **Waiting** shows outstanding replies, decisions and unfinished tasks. Confirm inferred commitments with the owner before saving them.
- **Done** shows verified outcomes. Check calendar events and reminders against their source and observe actual desktop effects before expanding those capabilities.
- **Ask Nova** should answer questions about permitted documents, cite relevant passages and resume a project across conversations with the last decision, open question and next step.

**Proposed seven-day owner-use evaluation.** Resume one project each day. Score reasoning quality first: correct conclusions, supporting evidence and honest uncertainty. Record missed items, wrong recalls, repeated explanations and unverified outcomes. Did the owner voluntarily return because Nova remembered something useful? This trial would require approval and cannot certify release readiness.

**Design direction.** Use progressive reasoning: answer simple requests cheaply and reserve deeper analysis for complex work. Compare authorized local and hosted models on the same tasks through existing boundaries. Provider flexibility grants no permission to transmit data or spend.

**Deferred.** Personal use comes first. Improve the interface and public GitHub presentation after dependable use. Keep eventual commercial distribution subject to release gates. Advanced automation requires separate approval. Shopify, Auralis Digital and persistent business assistance remain deferred. Continuous reasoning and persistent research are research topics only. No background activity or automation is authorized.

## 7. Future Codex session handoff

As of December 23, [#574](https://github.com/christopherbdaugherty96/NovaLIS/pull/574) closed token optimization. The owner's subsequent direction supersedes its pause on **#573 only**. Check the current PR head and the active checkpoint against later owner decisions. Review offline replay, accounting and the reported intermittent WebSocket teardown separately. Preserve all HOLDs and require separate approval for implementation beyond scope, merges, live transmission, spending, state mutation, recovery or deployment.

## Final decision

Continue Nova as one governed intelligence system. Improve how it operates, remembers and maintains continuity before pursuing more capability expansion. Treat Obsidian as the private, portable, long-term knowledge foundation; treat Nova as the interpretation, continuity and governed execution interface. No hardware upgrade or rewrite is presently justified by a matched benchmark, and no production-readiness claim follows from this plan.
