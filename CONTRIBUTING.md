# CONTRIBUTING - Nova (Governance-First Rules)

This repository is governance-constrained.

## Runtime Behavior Authority

For runtime existence and enabled-state claims, use the implementation and generated
[current runtime state](docs/current_runtime/CURRENT_RUNTIME_STATE.md). Live reliability claims
also require observed evidence for the exact revision and environment.

## Canonical Governance Authority

The repository's truth and governance boundaries are indexed in:

- [Canonical truth index](docs/CANONICAL/00_INDEX.md)
- [Governance truth](docs/CANONICAL/03_GOVERNANCE_TRUTH.md)
- [Current runtime state](docs/current_runtime/CURRENT_RUNTIME_STATE.md)

## Allowed Contributions

- Bug fixes that preserve governed behavior
- Clarifying docs that defer runtime truth to `CURRENT_RUNTIME_STATE.md`
- Tests that enforce existing boundaries
- Refactors with no behavior drift

## Forbidden Contributions

- New autonomous behavior
- Background execution loops
- Direct executor bypasses
- Direct network bypasses around `NetworkMediator`
- Any capability change without explicit runtime/governance update

## Review Standard

Every change should declare:

- behavior change: yes/no
- impacted runtime surfaces
- required test updates

If documents conflict, resolve the claim by its evidence type using the
[canonical truth index](docs/CANONICAL/00_INDEX.md). Runtime code determines implemented behavior;
generated runtime state reports only the properties it mechanically inspects.
