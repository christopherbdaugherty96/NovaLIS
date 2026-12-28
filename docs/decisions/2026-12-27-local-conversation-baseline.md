# Local conversation baseline | 2026-12-27

The owner froze the desktop conversation release after [PR #584](https://github.com/christopherbdaugherty96/NovaLIS/pull/584). Other work may proceed independently. This record grants no authority to enable features, migrate data or run inference.

## Preserve

- Release `e2cd23a3b2ef6a11a7dddef129f79dea2a361c92`, tree `7be519fc2b44eefd417f493a968211492de33cb9`. Keep the dedicated environment, dependency manifest, launcher pins and original shortcut backup.
- Keep `NOVA_DAILY_QWEN=1` with the restricted trial profile, all six optional permissions off and a separate daily store. The only enabled capability is governed memory (61). Preserve the original profile and ledgers in place.
- Require the attested loopback Ollama listener and [pinned Qwen identity and options](../../nova_backend/src/llm/daily_qwen.py). Use qwen2.5:1.5b, 2,048 context tokens, 128 output tokens, one active request, no retry or hosted fallback.
- Admit only with at least 2,048 MiB available RAM, 3,072 MiB free commit and 3 GiB disk. Preserve the 120-second deadline, cancellation below 512 MiB available or above 95% RAM use, zero metered usage and confirmed unload. Hold on uncertain ownership, accounting or cleanup.

## Acceptance boundary

All seven post-merge workflows passed. One isolated native dashboard send produced one visible reply and one local chat call in 9.453 seconds. Peak physical memory use was 76.5%. Browser closure, graceful backend stop, port release, model nonresidency and zero metered usage were verified. That one-use test is consumed.

The desktop link was changed and its target passed a configuration-only check. Ordinary launch and shutdown through the final shortcut remain unverified. The small model gave weak advice. Factual accuracy and cross-restart recall are unproven. Original memory was preserved without migration. Weather and news remain disabled.

## Change and recovery

Reopen this baseline only for a reproduced reliability or safety regression, such as lost delivery, duplicate inference, off-device routing, a broken resource guard or failed shutdown. Capture minimal redacted evidence and reproduce offline first. Do not repeat the consumed test or tune for isolated answer quality.

For an authorized rollback, close the dedicated dashboard, verify the owned backend stopped, port 8000 is free and the model is unloaded. Match the current link and backup to the local cutover record. Restore only the original shortcut bytes, then verify its digest, target and working directory. Preserve both profiles, installations, ledgers and receipts. Stop on any mismatch. Restoration was rehearsed on a separate link.
