# Incident inc-4f8adf11: OrdersHighLatency

- **Service:** orders  
- **Severity:** high  
- **Fired at:** 2026-12-08T11:48:17.439077+00:00  
- **Symptom:** latency_p95_ms=2130.4 (threshold 800)

## Root cause
**slow_dependency** (confidence 0.90, 1 analysis pass(es))

payments-api is slow and timing out; the 2.7.4 deploy is a red herring (no config/code errors).

### Evidence
- NEW httpx.ReadTimeout on payments-api /v1/charges
- dependency_latency_ms up ~30x vs baseline

### Log summary
New httpx.ReadTimeout errors on POST /v1/charges to payments-api and slow-call warnings started in the window; a deploy of 2.7.4 also happened just before.

### Change events in window
- 2026-12-08T11:47:47.860154+00:00 deploy started version=2.7.4 previous=2.7.3 strategy=rolling
- 2026-12-08T11:47:47.860228+00:00 deploy finished version=2.7.4 commit=829d40f

### Metric anomalies
- dependency_latency_ms: 49.3 → 1778.354 (+3507.2%)
- latency_p95_ms: 84.6 → 1806.667 (+2035.5%)
- error_rate: 0.0 → 0.186 (+18597.7%)

## Remediation
Skill: `slow-downstream-dependency` — declared for category slow_dependency

- `enable_circuit_breaker` {'dependency': 'payments-api'} — fail fast and queue charges until payments-api recovers

**Risk:** medium: charges are captured asynchronously

**Rollback:** disable the circuit breaker once payments-api latency is back to baseline

### Execution
- `enable_circuit_breaker`: ok (200 {"circuit_breaker":true})

## Outcome
Actions executed. Service healthy afterwards: **yes**.

## Timeline
- 11:48:23 **triage** high on orders: latency_p95_ms=2130.4 (threshold 800) (0 ms)
- 11:48:23 **history** 2025-06-02-payments-provider-latency (0.0164), 2025-03-14-checkout-connection-starvation (0.0161) (13 ms)
- 11:48:23 **logs** 761 lines, 4 signatures, 2 new (23 ms)
- 11:48:23 **metrics** dependency_latency_ms +3507%, latency_p95_ms +2036%, error_rate +18598% (20 ms)
- 11:48:23 **root_cause** pass 1: slow_dependency (confidence 0.90) (0 ms)
- 11:48:23 **skill_selector** slow-downstream-dependency (1 ms)
- 11:48:23 **remediation** ['enable_circuit_breaker']; rejected [] (1 ms)
- 11:48:23 **approval** approved by pujith (0 ms)
- 11:48:23 **executor** 1/1 actions ok, healthy_after=True (4 ms)

_LLM calls: 3, tokens in/out: 0/0_
