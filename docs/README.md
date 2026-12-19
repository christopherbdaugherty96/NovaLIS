# NovaLIS Docs

This folder is the documentation home for NovaLIS.

For the latest controlled exact-revision operational measurement, start with the
[frozen 2026-12-17 B0 baseline](capability_verification/baselines/B0-2026-12-17/README.md).
It records 0/27 capabilities fully verified; historical live proof and generated
runtime registration answer different questions.

Start with [docs/INDEX.md](INDEX.md). It routes readers by goal:

- product overview and first use
- runtime truth
- current work continuity
- architecture and governance
- development and testing
- roadmap and planning
- archive context

## Authority Rule

If explanatory, historical, or design docs conflict with generated runtime truth, the generated runtime docs win.

The primary runtime truth source is [current_runtime/CURRENT_RUNTIME_STATE.md](current_runtime/CURRENT_RUNTIME_STATE.md).

For human-readable current work continuity, including what is committed versus local or in-progress, use [status/CURRENT_WORK_STATUS.md](status/CURRENT_WORK_STATUS.md).

## Main Doc Layers

- [product](product/) - product-facing explanations and positioning.
- [architecture](architecture/) - stable architecture entry points and diagrams.
- [current_runtime](current_runtime/) - generated runtime truth.
- [status](status/) - human-maintained current work continuity notes.
- [dev](dev/) - contributor setup, testing, and implementation guidance.
- [reference/HUMAN_GUIDES](reference/HUMAN_GUIDES/) - plain-language guide set.
- [PROOFS](PROOFS/) - implementation evidence and proof packets.
- [design](design/) - future direction and non-authorizing plans.
- [future](future/) - draft action plans and forward-looking proposals.
- [archive](archive/) - historical or superseded material.

## Obsidian Overlay

Nova also supports an Obsidian overlay at the repository root.

Use:

- the repository root (wherever you cloned NovaLIS) as the Obsidian vault root
- `_MOCs/` as the generated entry point
- `scripts/generate_runtime_docs.py` to refresh runtime docs and the overlay together

Source docs and source code stay as the canonical files. The overlay is generated on top for navigation, graph colors, and map-of-content notes.
