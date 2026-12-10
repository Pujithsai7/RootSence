# Incident inc-ab74ed7a: OrdersHighLatency

- **Service:** orders  
- **Severity:** low  
- **Fired at:** 2026-12-09T16:52:56.429595+00:00  
- **Symptom:** latency_p95_ms=0 (threshold 800)

## Root cause
**unknown** (confidence 0.50, 2 analysis pass(es))

The high latency and timeout errors in the POST request to the payments-api are likely caused by a degradation in the third-party payment provider, similar to a past incident where the payment provider degraded in one region. The rolling deployment at 2026-12-09T16:52:24.019402+00:00 could have triggered a temporary spike in latency as the system adapted to the new version.

### Evidence
- dependency_latency_ms: 51.081 -> 1691.412 (+3211.3%, z=812.6)
- latency_p95_ms: 83.693 -> 1712.787 (+1946.5%, z=460.4)
- error_rate: 0.0 -> 0.154 (+15372.8%, z=153.7)
- rps: 17.8 -> 11.514 (-35.3%, z=-10.6)

### Log summary
The logs indicate a timeout error in the POST request to the payments-api at /v1/charges, with a warning about the request taking an unusually long time. A rolling deployment was initiated at 2026-12-09T16:52:24.019402+00:00, updating from version 2.7.3 to 2.7.4 with commit ed72835.

### Change events in window
- 2026-12-09T16:52:24.019402+00:00 deploy started version=2.7.4 previous=2.7.3 strategy=rolling
- 2026-12-09T16:52:24.019668+00:00 deploy finished version=2.7.4 commit=ed72835

### Metric anomalies
- dependency_latency_ms: 51.081 → 1691.412 (+3211.3%)
- latency_p95_ms: 83.693 → 1712.787 (+1946.5%)
- error_rate: 0.0 → 0.154 (+15372.8%)
- rps: 17.8 → 11.514 (-35.3%)

## Remediation
Skill: `slow-downstream-dependency` — The high latency and timeout errors in the POST request to the payments-api are likely caused by a degradation in the third-party payment provider, similar to a past incident where the payment provider degraded in one region.

- `enable_circuit_breaker` {'dependency': 'payments-api'} — 

**Risk:** Medium: queued charges are captured later; customers see 'pending payment'.

**Rollback:** Disable the breaker once dependency latency is back to baseline.

### Execution
- `enable_circuit_breaker`: ok (200 {"circuit_breaker":true})

## Outcome
Actions executed. Service healthy afterwards: **yes**.

## Timeline
- 16:53:37 **triage** low on orders: latency_p95_ms=0 (threshold 800) (0 ms)
- 16:53:41 **history** 2025-06-02-payments-provider-latency (0.0164), 2025-03-14-checkout-connection-starvation (0.0161) (4457 ms)
- 16:54:22 **logs** 488 lines, 4 signatures, 2 new (45044 ms)
- 16:53:38 **metrics** dependency_latency_ms +3211%, latency_p95_ms +1946%, error_rate +15373%, rps -35% (1110 ms)
- 17:00:19 **root_cause** pass 1: unknown (confidence 0.50) (356838 ms)
- 17:00:19 **refine** query='payment provider status, recent changes in payment provider integration' (0 ms)
- 17:00:19 **history** 2025-06-02-payments-provider-latency (0.0164), 2025-10-09-pricing-release-config-error (0.0161) (5 ms)
- 17:02:53 **logs** 488 lines, 2 signatures, 2 new (154546 ms)
- 17:00:20 **metrics** dependency_latency_ms +3211%, latency_p95_ms +1946%, error_rate +15373%, rps -35% (1193 ms)
- 17:07:23 **root_cause** pass 2: unknown (confidence 0.50) (269548 ms)
- 17:09:13 **skill_selector** slow-downstream-dependency (110268 ms)
- 17:12:34 **remediation** ['enable_circuit_breaker']; rejected [] (201233 ms)
- 17:17:29 **approval** approved by Pujith (0 ms)
- 17:17:34 **executor** 1/1 actions ok, healthy_after=True (4619 ms)

_LLM calls: 6, tokens in/out: 3190/910_
