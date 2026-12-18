# Local UI proof — 2026-12-17

This is a bounded portfolio walkthrough recorded after the frozen B0 baseline. It does not amend B0 or certify a capability.

## Setup

- Runtime code: `049da800cf5469f6b8cc073738d88051b7f90607` (the audited main revision). The capture used a docs-only portfolio branch with the same runtime code.
- UI: Nova's shipped dashboard HTML and JavaScript, served by the local FastAPI backend and operated through its live WebSocket path in a desktop browser.
- Runtime: a fresh, separate `NOVA_RUNTIME_DIR` on Windows; loopback host only. The existing desktop shortcut and its saved user state were left untouched.
- Inputs: explicit supported commands and one fictional memory. The local model route was blocked, and no external provider was activated.

## Observed results

1. `system status` returned a degraded diagnosis with CPU 22%, memory 91%, disk 96%, local inference blocked, and 27 registered capabilities.
2. `memory save Portfolio Demo: The fictional test team prefers blue notebooks.` returned a saved memory ID in the isolated runtime.
3. `memory list` returned one item with the same ID and title.
4. Activity & Receipts showed completed governed actions for capabilities 32 and 61. Its operating state read **Local-only**, **Last external call: None**, and **Data egress: No external call in this step**. The isolated ledger contained matching `ACTION_ATTEMPTED`, `ACTION_COMPLETED`, `MEMORY_ITEM_SAVED`, and `MEMORY_ITEM_LISTED` events.

![Nova chat showing the local diagnostic and fictional memory result](../../product/assets/nova-local-memory-proof-2026-12-17.jpg)

![Nova Activity and Receipts showing the local-only state and governed completion records](../../product/assets/nova-local-receipts-proof-2026-12-17.jpg)

| Capture | SHA-256 |
| --- | --- |
| `nova-local-memory-proof-2026-12-17.jpg` | `D50FB01130B54ED4D8E8B1C5908AE4228ACEAA17B099BBFB8BCA42A6980F1AD6` |
| `nova-local-receipts-proof-2026-12-17.jpg` | `E74433F1AE90D6402A4B059A06A22EE944C2E056191F25BA89D52598164B1E5B` |

## Limits

The UI was served from source with the same dashboard assets as the installed desktop build. This is not a clean-machine or installed-shortcut acceptance test. Memory was saved and listed in one process; restart persistence was not tested. The model and external providers were blocked, physical desktop effects were not tested, and the machine was resource constrained. The B0 status remains **0/27 fully operationally verified**.
