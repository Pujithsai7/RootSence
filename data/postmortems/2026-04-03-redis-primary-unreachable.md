# Latency spike when Redis primary became unreachable

Date: 2026-04-03 · Service: catalog · Duration: 25 min · Severity: medium

## Summary
Latency tripled and database CPU doubled. The database was first suspected.

## Root cause
The Redis primary lost its network interface after a host maintenance event. Clients logged
"ConnectionError: Error 111 connecting ... Connection refused" and fell back to the database for every read,
which drove the DB load. Cache hit rate dropped to zero.

## Resolution
Failed over to the replica; latency and DB load returned to baseline immediately.

## Lessons
DB load rising together with cache hit rate collapsing: fix the cache, not the database.
