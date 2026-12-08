# Receipt writes failing on full volume

Date: 2026-01-17 · Service: orders · Duration: 35 min · Severity: high

## Summary
Order creation failed while order lookups kept working.

## Root cause
Log rotation had silently stopped; rotated logs filled the data volume. Writes to the receipts directory
failed with "OSError: [Errno 28] No space left on device".

## Resolution
Removed rotated logs and temp files; fixed logrotate; added a disk alarm at 85%.

## Lessons
Read paths working while write paths fail is a strong hint for storage exhaustion.
