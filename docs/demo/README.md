# Demo run (recorded 2026-12-08)

> **The LLM is scripted in this run** (`scripts/demo_scripted.py`): Ollama isn't reachable from the machine that
> recorded it. Everything else is real: the demo service, the injected fault, the red-herring deploy, the log
> and metric analysis, retrieval, the graph, the approval prompt, the admin-API fix and the health check.
> Diagnostic quality is measured separately with `make eval` (results pending the first local run).

Scenario `slow_dependency_with_deploy`: 30 s of healthy traffic, a harmless deploy of 2.7.4, then payments-api
slows down.

## 1. Before: the service is broken

```
$ curl localhost:8080/admin/faults        # ground truth, never shown to the copilot
{"active":["slow_dependency"],"version":"2.7.4"}
$ curl localhost:8080/health
{"status":"degraded","version":"2.7.4"}
```

## 2. Scenario runner output (`make scenario S=slow_dependency_with_deploy`)

```
2026-12-08 11:47:17,323 chaos: baseline traffic for 30s
2026-12-08 11:47:48,861 chaos: injecting slow_dependency
{
  "alert_id": "alrt-40036613",
  "name": "OrdersHighLatency",
  "service": "orders",
  "metric": "latency_p95_ms",
  "threshold": 800,
  "observed": 2130.4,
  "fired_at": "2026-12-08T11:48:17.439077+00:00",
  "period_seconds": 30,
  "description": "latency_p95_ms above 800 on orders"
}
```

## 3. What the deterministic agents extracted (no LLM involved)

```
log signatures (window vs baseline):
  NEW  ERROR   x98  orders.api       httpx.ReadTimeout: timed out (POST https://payments-api.internal:<n>/v1/charges)
  NEW  WARNING x116 orders.payments  payments-api POST /v1/charges took <n>ms
  seen WARNING x5   py.warnings      DeprecationWarning: datetime.datetime.utcnow() is deprecated
  seen WARNING x4   orders.db        slow query <n>ms: SELECT * FROM orders WHERE customer_id = $<n>
change events: deploy started version=2.7.4 ... / deploy finished version=2.7.4   <- the red herring
metric anomalies: dependency_latency_ms 49 -> 1778 (z=307), latency_p95_ms 85 -> 1807, error_rate 0 -> 0.19
history (BM25): 2025-06-02-payments-provider-latency, 2025-03-14-checkout-connection-starvation
```

## 4. Copilot run with approval (`python scripts/demo_scripted.py --alert var/alert.json --approver pujith`)

```
*** DEMO MODE: scripted LLM answers (Ollama not used) ***
RootSense investigating OrdersHighLatency on orders (inc-4f8adf11) with ollama
  [        triage] high on orders: latency_p95_ms=2130.4 (threshold 800)  (0 ms)
  [       history] 2025-06-02-payments-provider-latency (0.0164), 2025-03-14-checkout-connection-starvation (0.0161)  (13 ms)
  [          logs] 761 lines, 4 signatures, 2 new  (23 ms)
  [       metrics] dependency_latency_ms +3507%, latency_p95_ms +2036%, error_rate +18598%  (20 ms)
  [    root_cause] pass 1: slow_dependency (confidence 0.90)  (0 ms)
  [skill_selector] slow-downstream-dependency  (1 ms)
  [   remediation] ['enable_circuit_breaker']; rejected []  (1 ms)

=== APPROVAL REQUIRED ===
Root cause : slow_dependency (confidence 0.90)
Summary    : payments-api is slow and timing out; the 2.7.4 deploy is a red herring (no config/code errors).
Skill      : slow-downstream-dependency
Action     : enable_circuit_breaker {'dependency': 'payments-api'} — fail fast and queue charges until payments-api recovers
Risk       : medium: charges are captured asynchronously
Rollback   : disable the circuit breaker once payments-api latency is back to baseline
Approve? [y/N] Comment (optional):   [      approval] approved by pujith  (0 ms)
  [      executor] 1/1 actions ok, healthy_after=True  (4 ms)
  [        report] 2260 chars  (0 ms)

Report written to /home/user/rootsense/reports/inc-4f8adf11.md (trace: inc-4f8adf11.trace.json)
```

(The `Approve? [y/N]` answer `y` and the comment were piped in on stdin, so they don't show in the transcript.
"with ollama" is the configured provider; the scripted LLM replaced it for this run.)

## 5. After: the fault is cleared

```
$ curl localhost:8080/admin/faults
{"active":[],"version":"2.7.4"}
$ curl localhost:8080/health
{"status":"ok","version":"2.7.4"}
```

Generated files: [report.md](report.md) (postmortem-style report) and [trace.json](trace.json) (per-node timings
and token usage; tokens are 0 because the LLM was scripted).
