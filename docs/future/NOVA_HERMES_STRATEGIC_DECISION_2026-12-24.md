# Nova / Hermes strategic decision — 2026-12-24

Owner approved Phases 1–3 only in conversation on 2026-12-24. This record is future planning, not a runtime change or an override of the active checkpoint. Phase 4+ requires separate explicit owner approval. No production integration, installation, removal, memory migration, live hosted calls, expanded permissions, spending or HOLD changes are authorized by this record.

## Objective and sequencing
Reduce duplicate maintenance, not necessarily runtime footprint. Preserve the current Nova baseline. Freeze new generic conversational routing and agent infrastructure during evaluation except authorized stability repairs. Reconcile with .agent_context/current_priority.md before starting: current task is installed desktop recovery and owner acceptance, then Windows idle/Nova/direct Ollama/equivalent Nova inference measurements. Leave #572 draft. Do not silently replace the active checkpoint.

## Hard ceiling: 23 engineering hours
- Baseline preservation and rollback: 2 h
- Comparative source audit: 3 h
- Gate 1 governance: 3 h
- Gate 2 memory: 2 h
- Gate 3 receipts: 2 h
- Gate 4 runtime cost: 4 h
- Acceptance regression: 6 h
- Decision: 1 h

Limits, not estimates. Stop at ceiling. Inconclusive defaults to native execution; revisit only on new evidence. Pin exact Nova/Hermes commits, dependencies and model settings. Verify claimed hook version thresholds (v0.10.0+ block, v0.18.1+ approval escalation) against source; not established facts. Test rollback, baseline 76-turn suite and backward-readable Nova memory before consolidation.

## Gates
1. Independent governance (hard blocker): fail closed including Nova unreachable; test ordinary and nested tools, MCP, subprocesses, scheduled jobs and configuration changes, specifically agent attempts to set approvals.single_query_mode approve. Agent ability to reconfigure its approval mode is a failure under the approved record; effective authority must never increase. Hook firing alone is insufficient. Stop the spike after 3 h.
2. Memory: Hermes MEMORY.md/USER.md writes are candidates, Nova can reject without breaking working context, user-visible provenance distinguishes confirmed and inferred facts. Nova remains authoritative.
3. Receipts: distinguish proposal, authorization, attempt and actual independently evidenced outcome, including nested execution, subprocess and MCP; self-report insufficient.
4. Cost: comparable RAM, latency, reliability and maintenance overhead. Benchmark Windows idle, Nova no inference, Hermes no inference, direct Ollama, Nova and Hermes with identical model/prompts, and isolated combined test composition if permitted. No production integration. Expect inference pressure but do not assume relative core footprint. Prior ~95.6 MiB backend, 95.9% system RAM and ~11 s ledger latency are separate tests, not directly comparable.

## Cut line
Retain Nova identity, desktop, Governor, personal memory, Knowledge Vault, Context Pack, Data-Out, spending controls, deterministic calendar/reminder utilities, receipts and acceptance tests. Evaluate replacement of OpenClaw runtime, general intent routing, agent loops, generic planning, skill framework, provider integrations, tool orchestration and session management. Preserve behavioral requirements even if implementations change.

## Acceptance and decision
Prior review of #520–575 (56 PR records) is the behavioral regression corpus, not sunk cost. 76/76 read-only turns are a floor, not sufficient; include calendar continuity, reminder confirmation/state, memory provenance, bounded replay, spending and disclosure denial, outcome truth, startup/shutdown and rollback. Full regression follows successful applicable safety gates.
All gates pass: full adoption candidate only. Governance fails or inconclusive: reject Hermes as general executor, retain native execution. Reasoning-only partial adoption requires independent proof of no tool execution, unauthorized disclosure or authoritative memory modification, plus applicable memory, receipt, cost and regression evidence. Report adopt candidate / partial candidate / reject / inconclusive, with evidence and limitations. No automatic Phase 4.
