# NovaLIS

[![Automated checks](https://github.com/christopherbdaugherty96/NovaLIS/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/christopherbdaugherty96/NovaLIS/actions/workflows/ci.yml)

**Version 0.5 Alpha — Current State**

**A local-first AI assistant with governed execution.** Nova separates reasoning from permission: it can help interpret information and propose actions, while device, state, and network actions pass through explicit capability and authority checks. The project focuses on making those boundaries visible to the person using it.

**Stack:** Python, FastAPI, WebSockets, a JavaScript dashboard, and local model integration. **Primary platform:** Windows. **Stage:** v0.5 alpha.

[Quickstart](QUICKSTART.md) · [Architecture](#how-it-works) · [Verification](#verification-and-current-limits) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [License](LICENSE)

## Nova currently consists of:
A JavaScript dashboard.
WebSocket conversation infrastructure.
Local model integration.
Conversation context handling.
Governed memory.
Permission and execution boundaries.
Persistent action receipts.
Scheduling and reminder infrastructure.
Experimental hosted reasoning.
Bounded OpenClaw-related automation components.
The central design principle is:
Intelligence does not equal authority.
AI models can reason, interpret and propose actions, but Nova determines whether the proposed action is authorized and whether its outcome can be verified.

## What I built

- A Governor-mediated execution path with a capability registry, per-action approval where required, an execution boundary, and action receipts.
- A local dashboard and WebSocket conversation path that expose capability, model, connection, and outcome status.
- Bounded local workflows for diagnostics, calendar reads, explicit memory, and other registered capabilities. Provider-backed features have separate configuration and disclosure gates.
- A verification process that distinguishes code existence, fixture tests, historical certification, and observed operation on an exact revision.

## How it works

```mermaid
flowchart LR
    U[User request] --> W[Dashboard / WebSocket]
    M[Reasoning layer] --> W
    W -- Governed action request --> G[Governor]
    G --> R[Capability registry and approvals]
    R --> B[Execution boundary]
    B --> E[Bounded executor]
    E --> O[Outcome and receipts]
    O --> W
```

The diagram is a simplified view. Reasoning can recommend an action; it cannot grant itself authority. Memory and prior approvals do not silently authorize a new action. See the [governance truth](docs/CANONICAL/03_GOVERNANCE_TRUTH.md) and [runtime state](docs/current_runtime/CURRENT_RUNTIME_STATE.md) for the detailed boundaries.

## Run locally

Use a disposable checkout for development and avoid adding provider credentials for a first look. [QUICKSTART.md](QUICKSTART.md) covers installation, startup, and safe first commands. The default dashboard address is `http://127.0.0.1:8000/`.

The shortest first check is `system status`. It reports local runtime and model readiness even when inference is locked. A fictional local `.ics` calendar and explicit memory commands can exercise other local paths without activating an external provider.

## Current Status

Version 0.5 Alpha is a technical-user / early-adopter state, not a finished mainstream release.

Windows is Nova's primary beta-support target. The Windows installer path exists, but
clean-machine certification is still a later acceptance gate. macOS and Linux may be
used for source-based development only; they are not certified or supported beta
platforms.

The installer is not a generally distributed release artifact.

## Future Directions

The immediate priority is to finish local operational verification and address demonstrated failures. Provider access, stronger models, and distribution remain separately gated by owner decisions and security proof.

## Verification and current limits

The runtime registry contains **27 capabilities**, but registered does not mean configured, authorized, or operationally verified. A [frozen controlled B0 summary and capability matrix](docs/capability_verification/baselines/B0-2026-12-17/README.md) on 2026-12-17 recorded **0/27 fully operationally verified** on its exact revision. It included 518 passing test executions and one initial Windows temporary-path failure that passed on an unchanged short-path repeat. The tests provide bounded evidence; they are not 518 independent capability demonstrations or evidence that the remaining capabilities are broken.

The B0 work directly observed parts of diagnostics, topic mapping, local calendar, and governed memory. It did not run a full desktop startup, physical device effects, model inference, or live outbound provider calls. Provider-backed features remain subject to Data-Out, credential, authorization, and spending decisions. Four capabilities have historical P1–P5 certification locks; those locks do not replace current end-to-end proof.

Read the [capability inventory](docs/capability_verification/CAPABILITY_INVENTORY.md), [certification status](docs/capability_verification/STATUS.md), and [current work status](docs/status/CURRENT_WORK_STATUS.md) with their dates and evidence scope in mind. [CANONICAL/00_INDEX.md](docs/CANONICAL/00_INDEX.md) explains how repository truth is reconciled.

## Interface and demo

- **Observed local UI (2026-12-17):** explicit fictional memory save and list, plus local diagnostics, through the live dashboard/WebSocket path. [Method and limits](docs/demo_proof/2026-12-17_local_ui/README.md) · [Activity and Receipts screenshot](docs/product/assets/nova-local-receipts-proof-2026-12-17.jpg)

![Nova chat showing local diagnostics and a fictional memory save and list](docs/product/assets/nova-local-memory-proof-2026-12-17.jpg)

- [Recorded historical demo flow (2026-04-28)](docs/demo_proof/2026-04-28_user_test/video/nova_user_test_demo_flow.webm)
- [Historical UI proof index and screenshots](docs/demo_proof/2026-04-28_user_test/PROOF_INDEX.md)

The April captures show an earlier alpha interface. The December local UI capture is a separate bounded proof session after B0; it does not change the frozen B0 classifications or certify any capability end to end.

## Security and contributions

External disclosure enforcement and clean Windows distribution proof remain open gates. Do not treat an API key or a connected account as permission to send data or act. See [SECURITY.md](SECURITY.md) before using provider credentials or building an installer.

This project uses AI tools for development and review; changes are assessed against code, tests, and recorded proof. See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution boundaries and the [AI workflow note](docs/WORKFLOW_AI_TOOLING.md).

Licensed under the terms in [LICENSE](LICENSE).

## Current owner operating sequence — 2026-10-27

This recorded implementation sequence remains gated. The December B0 work is a bounded verification step; it does not authorize any implementation lane.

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

## Historical owner operating sequence — 2026-10-23

The prior sequence is retained for provenance. It is superseded and grants no current authorization.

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

## Historical owner operating sequence — 2026-10-08

The earlier [roadmap provenance](docs/CANONICAL/00_INDEX.md) listed `NEXT: egress inventory`. It is historical and does not order current work.
