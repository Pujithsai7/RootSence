---
name: memory-leak
description: Process memory (RSS) grows steadily until GC pauses, latency rises and MemoryError appears.
applies_to: [memory_leak]
actions: [restart_service]
---
## Diagnosis checks
- `memory_rss_mb` rising monotonically versus baseline; worker RSS soft-limit warnings.
- Long generation-2 GC pauses; latency creeping up with memory; eventually `MemoryError`.

## Remediation steps
1. `restart_service` to reclaim memory (mitigation only — buys time).
2. Capture a heap profile before the next restart; bisect recent changes.

## Rollback
- None needed for a restart.

## Risk
- Low: brief worker recycle. The leak will return until the code is fixed.
