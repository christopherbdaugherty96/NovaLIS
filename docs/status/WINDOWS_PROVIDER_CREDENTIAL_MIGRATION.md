# Windows provider credential migration and rollback

Connections schema 2.0 stores API keys and the bridge token as current-user
DPAPI ciphertext. The calendar path remains configuration. The existing
machine-secret classification excludes this file from portable and ordinary
recovery snapshots.

On startup, Nova reads the existing file under the mutation and store locks.
For schema 1.0, it protects every saved secret and verifies each round trip
before using the existing atomic replacement. Only after replacement does it
inject stored values missing from the environment. An interrupted replacement
leaves the source file intact and can be retried at the next startup. A broken,
mixed-format, or unreadable store reports secure storage unavailable and is
preserved for diagnosis. A platform without DPAPI can still save a calendar
path in an otherwise readable store, but cannot save provider secrets.

For rollback, stop Nova, retain the current protected file and its generation
metadata, and start the prior build without restoring a pre-migration plaintext
credential snapshot. The prior plaintext reader cannot recover the protected
keys. Saved credentials will be unavailable on that build. Keep credential
setup paused during rollback. Restoring an older runtime directory also
requires preserving the latest credential file, even when it contains only
removal metadata. Never recover a replaced or removed key from an older backup.

Existing desktop backups, copied runtime roots and legacy environment files
remain sensitive. This migration only protects the active Connections store
at rest. It does not transform historical copies or environment-supplied
credentials. Inventory and retention of those copies require a separate
owner decision.
