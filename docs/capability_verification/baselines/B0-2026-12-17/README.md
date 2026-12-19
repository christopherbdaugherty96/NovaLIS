# B0 controlled operational baseline — 2026-12-17

This is a public summary of Nova's frozen B0 measurement. The [capability matrix](B0_STATUS_MATRIX.csv) preserves the frozen CSV's data, but Git normalized its line endings when it was committed. The full evidence packet, including test logs and local environment details, is retained separately by the project owner and is not published here.

| Identity | Value |
| --- | --- |
| Baseline ID | `B0-2026-12-17-049da800` |
| Audited `main` revision | `049da800cf5469f6b8cc073738d88051b7f90607` |
| Frozen matrix SHA-256 (original CRLF, 5,507 bytes) | `9802EE3C516764D27FEE8E2680F4D28FE0409BBBAAA06A35322700B8414319B7` |
| Public Git CSV SHA-256 (LF, 5,479 bytes) | `9B5119F62AC8F4EEA473BF55188B2B702AD371F9622CAB8F96C88A50D87D0334` |
| Frozen report SHA-256 | `2BC1D15E4B770C5FA70E2BFB917DF10801F56EFB386E4E6EA059689994D72C18` |
| Freeze manifest SHA-256 | `5F676C1128036498FDBA4F496A9C092211FDC601FD45AAA69BF64F62C8799280` |

The repository's `.gitattributes` uses `* text=auto`. Git stores this CSV with 28 LF line endings; converting those endings to CRLF reproduces the original frozen matrix hash. Use the public Git CSV hash to check bytes downloaded from GitHub, and the frozen matrix hash to check the original Windows CRLF copy. The status rows and B0 results were not changed by this line-ending conversion.

The 31 files listed in the private freeze manifest were checked against their recorded hashes during the December 17 review; no mismatch was found. The unpublished logs cannot be independently inspected from this public summary, so these figures should be read as a bounded project report rather than a public reproduction of the tests.

## Results

| Primary B0 classification | Capabilities |
| --- | ---: |
| Fully operationally verified | 0 |
| Blocked by security or authorization requirements | 17 |
| Blocked by configuration or dependencies | 3 |
| Unverified | 7 |
| **Total registered capabilities** | **27** |

Selected tests produced **519 executions: 518 passes and one initial Windows temporary-path failure**. The unchanged recovery case passed when repeated from a shorter isolated path. This supports an environment/path-length explanation for that failure; it does not prove the recovery product path on a supported installation. Test executions are not independent end-to-end capability proofs.

B0 observed governed local portions of OS diagnostics, fictional topic mapping, local `.ics` calendar, and explicit memory, including a fresh-process memory recall and an unauthorized-delete refusal. It did not run full-service desktop startup, physical device effects, model inference, or live outbound providers. All 27 therefore remain short of full operational acceptance on this revision. The four historical P1–P5 certification locks remain bounded historical evidence, not current-main operational signoff.

The CSV records the original B0 classification for each capability. Later investigation may identify narrower reasons for a block or a safe local path to test; it must not rewrite this frozen baseline. External access and existing HOLD decisions require separate authorization. No repair or authority expansion was part of B0.
