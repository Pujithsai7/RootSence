"""JSON-lines logs and metrics written to files (CloudWatch replaces the files in Phase 4)."""

from __future__ import annotations

import json
import os
import statistics
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

SERVICE = "orders"
DATA_DIR = Path(os.environ.get("DEMO_DATA_DIR", "var"))
# On ECS: also print to stdout. The awslogs driver ships logs to CloudWatch Logs, and the metric lines use
# Embedded Metric Format, which CloudWatch turns into metrics with no agent and no PutMetricData calls.
STDOUT = os.environ.get("DEMO_STDOUT") == "1"
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def emit(level: str, logger: str, message: str, **fields) -> None:
    """Write one structured log line. Logger names mimic the real libraries that would log these errors."""
    record = {"ts": _now(), "service": SERVICE, "level": level, "logger": logger, "message": message, **fields}
    _append(DATA_DIR / "logs" / f"{SERVICE}.jsonl", record)
    if STDOUT:
        print(json.dumps(record), flush=True)


def emf(point: dict, namespace: str = "RootSense") -> str:
    """CloudWatch Embedded Metric Format line for one snapshot (1 s storage resolution)."""
    values = {k: v for k, v in point.items() if k not in ("ts", "service")}
    return json.dumps(
        {
            "_aws": {
                "Timestamp": int(datetime.fromisoformat(point["ts"]).timestamp() * 1000),
                "CloudWatchMetrics": [
                    {
                        "Namespace": namespace,
                        "Dimensions": [["Service"]],
                        "Metrics": [{"Name": k, "StorageResolution": 1} for k in values],
                    }
                ],
            },
            "Service": point["service"],
            **values,
        }
    )


class Metrics:
    """Per-request samples aggregated into a snapshot every second by a background task."""

    def __init__(self) -> None:
        self._samples: list[tuple[float, bool]] = []  # (latency_ms, is_error)
        self._cache: list[bool] = []
        self._dep: list[float] = []
        self._lock = threading.Lock()

    def record_request(self, latency_ms: float, error: bool) -> None:
        with self._lock:
            self._samples.append((latency_ms, error))

    def record_cache(self, hit: bool) -> None:
        with self._lock:
            self._cache.append(hit)

    def record_dependency(self, latency_ms: float) -> None:
        with self._lock:
            self._dep.append(latency_ms)

    def flush(self, gauges: dict[str, float], interval_s: float) -> None:
        with self._lock:
            samples, cache, dep = self._samples, self._cache, self._dep
            self._samples, self._cache, self._dep = [], [], []
        point: dict = {"ts": _now(), "service": SERVICE, "rps": round(len(samples) / interval_s, 2), **gauges}
        if samples:
            lat = sorted(s[0] for s in samples)
            point["error_rate"] = round(sum(s[1] for s in samples) / len(samples), 4)
            point["latency_p50_ms"] = round(statistics.median(lat), 1)
            point["latency_p95_ms"] = round(lat[min(len(lat) - 1, int(len(lat) * 0.95))], 1)
        if cache:
            point["cache_hit_rate"] = round(sum(cache) / len(cache), 3)
        if dep:
            point["dependency_latency_ms"] = round(statistics.fmean(dep), 1)
        _append(DATA_DIR / "metrics" / f"{SERVICE}.jsonl", point)
        if STDOUT:
            print(emf(point), flush=True)


def monotonic_ms() -> float:
    return time.perf_counter() * 1000
