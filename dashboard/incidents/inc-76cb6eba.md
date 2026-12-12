# Incident inc-76cb6eba: OrdersHighErrorRate

- **Service:** orders  
- **Severity:** low  
- **Fired at:** 2026-12-09T17:30:08.516431+00:00  
- **Symptom:** error_rate=0 (threshold 0.05)

## Root cause
**db_pool_exhaustion** (confidence 0.85, 1 analysis pass(es))

A surge of SQLAlchemy TimeoutError messages shows the connection pool was exhausted, causing the error‑rate spike and latency increase; sessions are likely not being released, leading to pool overflow.

### Evidence
- [ERROR] x225 NEW sqlalchemy.exc.TimeoutError: QueuePool limit of size <n> overflow <n> reached, connection timed out
- db_pool_in_use metric jumped from 0.0 to 9.643 (+964285.7%)
- error_rate rose from 0.0 to 0.449 (+44890.5%)
- latency_p95_ms increased from 83.96 ms to 800.025 ms

### Log summary
The logs contain a SQLAlchemy TimeoutError indicating the queue pool limit was reached, a DeprecationWarning for the use of datetime.datetime.utcnow(), and a warning about a slow SELECT query on the orders table. No change events were recorded.

### Metric anomalies
- db_pool_in_use: 0.0 → 9.643 (+964285.7%)
- error_rate: 0.0 → 0.449 (+44890.5%)
- latency_p95_ms: 83.96 → 800.025 (+852.9%)

## Remediation
Skill: `db-pool-exhaustion` — declared for category db_pool_exhaustion

- `restart_service`  — Restarting the orders worker process will immediately release all held DB connections, clearing the exhausted SQLAlchemy pool and stopping the TimeoutError surge. This is the fastest, lowest‑risk mitigation.

**Risk:** Low

**Rollback:** No rollback needed for a service restart; if issues persist, re‑start the service again or proceed to pool resizing.

### Execution
- `restart_service`: ok (200 {"restarted":true})

## Outcome
Actions executed. Service healthy afterwards: **yes**.

## Timeline
- 18:21:04 **triage** low on orders: error_rate=0 (threshold 0.05) (0 ms)
- 18:21:05 **history** 2025-03-14-checkout-connection-starvation (0.0164), 2026-04-03-redis-primary-unreachable (0.0161), 2025-08-21-search-worker-memory-growth (0.0159) (1456 ms)
- 18:21:06 **logs** 739 lines, 3 signatures, 1 new (1961 ms)
- 18:21:04 **metrics** db_pool_in_use +964286%, error_rate +44890%, latency_p95_ms +853% (129 ms)
- 18:21:07 **root_cause** pass 1: db_pool_exhaustion (confidence 0.85) (1512 ms)
- 18:21:07 **skill_selector** db-pool-exhaustion (2 ms)
- 18:21:08 **remediation** ['restart_service']; rejected [] (629 ms)
- 18:25:42 **approval** approved by Pujith (0 ms)
- 18:25:46 **executor** 1/1 actions ok, healthy_after=True (3673 ms)

_LLM calls: 3, tokens in/out: 2055/747_
