---
name: db-pool-exhaustion
description: Requests fail or hang waiting for a database connection; pool checkout timeouts, pool at max in-use.
applies_to: [db_pool_exhaustion]
actions: [restart_service, resize_db_pool]
---
## Diagnosis checks
- Log signatures like `QueuePool limit of size N overflow M reached, connection timed out`.
- `db_pool_in_use` pinned at the pool size while request rate is normal (not a traffic spike).
- Database itself healthy (no slow-query storm) — the pool is held, not the DB overloaded.

## Remediation steps
1. `restart_service` releases connections held by stuck transactions (fastest mitigation).
2. If traffic genuinely grew, `resize_db_pool` with size 20–30 (never above the DB's max_connections budget).
3. Follow up: find the leaking code path (missing `session.close()` / long transaction).

## Rollback
- Restart has no rollback. Resize back to 10 with `resize_db_pool` size=10.

## Risk
- Low for restart (brief 5xx during worker recycle). Medium for resize (more DB connections).
