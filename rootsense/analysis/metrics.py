"""Deterministic metric anomaly detection: incident window vs the preceding baseline window."""

from __future__ import annotations

import statistics

from rootsense.sources.base import MetricPoint
from rootsense.state import MetricAnomaly

METRICS = [
    "error_rate",
    "latency_p95_ms",
    "memory_rss_mb",
    "disk_used_pct",
    "db_pool_in_use",
    "cache_hit_rate",
    "dependency_latency_ms",
    "rps",
]


# Smallest absolute change worth reporting. Relative change alone explodes on near-zero baselines.
MIN_ABS_DELTA = {"error_rate": 0.02, "db_pool_in_use": 2, "cache_hit_rate": 0.1, "rps": 2}


def detect_anomalies(
    window: list[MetricPoint], baseline: list[MetricPoint], z_threshold: float = 3.0, min_change: float = 0.25
) -> list[MetricAnomaly]:
    """Flag a metric when it moved both a lot in relative terms AND far outside baseline noise.

    Two conditions guard against both failure modes: a tiny absolute move on a flat baseline (huge z,
    meaningless) and a big relative move on a noisy metric (big %, but within normal variance).
    """
    anomalies = []
    for name in METRICS:
        base = [p[name] for p in baseline if name in p]
        cur = [p[name] for p in window if name in p]
        if len(base) < 2 or not cur:
            continue
        # Median/MAD instead of mean/std: one warm-up spike in the baseline must not hide a real shift.
        center = statistics.median(base)
        std = 1.4826 * statistics.median(abs(x - center) for x in base)
        current = statistics.fmean(cur)
        floor = max(abs(center) * 0.02, 1e-3)  # avoid division by ~0 on flat baselines
        z = (current - center) / max(std, floor)
        change = (current - center) / max(abs(center), floor)
        big_enough = abs(current - center) >= MIN_ABS_DELTA.get(name, 0)
        if abs(z) >= z_threshold and abs(change) >= min_change and big_enough:
            anomalies.append(
                MetricAnomaly(
                    metric=name,
                    baseline=round(center, 3),
                    current=round(current, 3),
                    change_pct=round(change * 100, 1),
                    zscore=round(z, 1),
                )
            )
    anomalies.sort(key=lambda a: abs(a.zscore), reverse=True)
    return anomalies
