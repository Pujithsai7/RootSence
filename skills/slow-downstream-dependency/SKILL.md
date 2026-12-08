---
name: slow-downstream-dependency
description: Latency and timeouts caused by a slow or failing downstream HTTP dependency (e.g. payments API).
applies_to: [slow_dependency]
actions: [enable_circuit_breaker]
---
## Diagnosis checks
- `httpx.ReadTimeout` / upstream timeouts naming a dependency host; 504 responses.
- `dependency_latency_ms` jumps while DB and cache metrics are normal.
- A recent deploy is NOT the cause if errors name the dependency and started independently of it.

## Remediation steps
1. `enable_circuit_breaker` for the dependency (fail fast, queue work for async retry).
2. Contact the dependency owner; track their status page.

## Rollback
- Disable the breaker once dependency latency is back to baseline.

## Risk
- Medium: queued charges are captured later; customers see "pending payment".
