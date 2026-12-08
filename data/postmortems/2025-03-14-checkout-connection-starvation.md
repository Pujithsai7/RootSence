# Checkout API connection starvation after retry storm

Date: 2025-03-14 · Service: checkout · Duration: 47 min · Severity: high

## Summary
Checkout returned 500s for 47 minutes. Requests waited for database connections and timed out.

## Root cause
A code path opened a SQLAlchemy session inside a retry loop and never closed it on exception. Each failed
retry kept a connection checked out until the pool hit its limit: "QueuePool limit of size 20 overflow 10
reached, connection timed out". Postgres itself was idle.

## Resolution
Rolling restart released the held connections. Fix: context-managed sessions; pool checkout metric alarm.

## Lessons
db_pool_in_use pinned at max with normal traffic means connections are leaked, not that the DB is slow.
