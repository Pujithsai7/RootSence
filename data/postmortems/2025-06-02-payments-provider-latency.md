# Order placement timeouts during payment provider degradation

Date: 2025-06-02 · Service: orders · Duration: 1h 10m · Severity: high

## Summary
p95 latency for order creation rose from 90 ms to 4 s; many requests ended with 504.

## Root cause
The third-party payment provider degraded in one region. Our client waited on read timeouts
(httpx.ReadTimeout on /v1/charges) while holding worker slots. A release went out 10 minutes earlier and was
initially blamed; rolling it back changed nothing.

## Resolution
Enabled the circuit breaker with async charge capture; latency recovered within 2 minutes.

## Lessons
Check dependency latency before blaming the latest deploy. Errors naming an upstream host point upstream.
