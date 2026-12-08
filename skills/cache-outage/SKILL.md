---
name: cache-outage
description: Cache (Redis) unreachable; requests fall back to the database, raising latency and DB load.
applies_to: [cache_outage]
actions: [failover_cache]
---
## Diagnosis checks
- `redis.exceptions.ConnectionError ... Connection refused` and "falling back to database" warnings.
- `cache_hit_rate` drops to ~0; latency up; DB load up (a symptom, not the cause).

## Remediation steps
1. `failover_cache` to the replica.
2. Investigate the primary cache node (OOM, eviction, network).

## Rollback
- Fail back to the primary once healthy.

## Risk
- Low–medium: replica may be slightly stale; cold keys repopulate from DB.
