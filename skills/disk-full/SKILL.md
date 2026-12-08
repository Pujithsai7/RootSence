---
name: disk-full
description: Writes fail because the volume is out of space (Errno 28, No space left on device).
applies_to: [disk_full]
actions: [cleanup_disk]
---
## Diagnosis checks
- `OSError: [Errno 28] No space left on device` on write paths.
- `disk_used_pct` at or near 100.
- Note: disk at 80–90% with warnings but no write errors is NOT this incident.

## Remediation steps
1. `cleanup_disk` removes rotated logs and temp files.
2. Follow up: fix log rotation / retention, add a disk alarm at 85%.

## Rollback
- None (deleted files are rotated logs and temp files only).

## Risk
- Low.
