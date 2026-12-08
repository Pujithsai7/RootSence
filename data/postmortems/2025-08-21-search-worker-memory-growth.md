# Search worker memory growth and OOM restarts

Date: 2025-08-21 · Service: search · Duration: 3h (intermittent) · Severity: medium

## Summary
Latency rose slowly over hours, followed by MemoryError and container OOM kills.

## Root cause
An in-process cache of serialized responses had no eviction, so RSS grew with every request. GC generation 2
pauses grew to hundreds of milliseconds before workers crashed.

## Resolution
Restarted workers as mitigation; replaced the dict with an LRU of bounded size.

## Lessons
Monotonic RSS growth plus long GC pauses is a leak. Restart buys time; it does not fix it.
