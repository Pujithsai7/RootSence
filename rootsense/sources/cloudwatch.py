"""CloudWatch implementations of LogSource / MetricSource.

The demo service on Lambda prints the same JSON log lines to stdout (shipped to the log group) and one
Embedded Metric Format snapshot per request, so records here have the same shape as the local files and no
node changes. boto3 is imported lazily so the local path never needs it.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from rootsense.analysis.metrics import METRICS
from rootsense.sources.base import LogRecord, MetricPoint


def _client(service: str, region: str, client: Any) -> Any:
    if client is not None:
        return client
    import boto3

    return boto3.client(service, region_name=region)


# Per-request EMF snapshots: p95 of request latencies, and rps (1 per request) summed per period. Others: mean.
STATS = {"latency_p95_ms": "p95", "rps": "Sum"}


def _ms(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


class CloudWatchLogSource:
    def __init__(self, log_group: str, region: str = "us-east-1", client: Any = None) -> None:
        self.log_group = log_group
        self.client = _client("logs", region, client)

    def query(self, service: str, start: datetime, end: datetime) -> list[LogRecord]:
        out: list[LogRecord] = []
        kwargs = {"logGroupName": self.log_group, "startTime": _ms(start), "endTime": _ms(end)}
        while True:
            page = self.client.filter_log_events(**kwargs)
            for event in page.get("events", []):
                try:
                    rec = json.loads(event["message"])
                except json.JSONDecodeError:
                    continue  # EMF metric blobs and non-JSON lines share the stream
                if rec.get("service") == service and "message" in rec:
                    out.append(rec)
            if not page.get("nextToken"):
                return out
            kwargs["nextToken"] = page["nextToken"]


class CloudWatchMetricSource:
    def __init__(self, namespace: str, region: str = "us-east-1", client: Any = None, period_s: int = 5) -> None:
        self.namespace, self.period_s = namespace, period_s
        self.client = _client("cloudwatch", region, client)

    def query(self, service: str, start: datetime, end: datetime) -> list[MetricPoint]:
        queries = [
            {
                "Id": f"m{i}",
                "Label": name,
                "MetricStat": {
                    "Metric": {
                        "Namespace": self.namespace,
                        "MetricName": name,
                        "Dimensions": [{"Name": "Service", "Value": service}],
                    },
                    "Period": self.period_s,  # high-resolution (1 s) EMF metrics allow sub-minute periods
                    "Stat": STATS.get(name, "Average"),
                },
            }
            for i, name in enumerate(METRICS)
        ]
        points: dict[datetime, MetricPoint] = {}
        kwargs = {"MetricDataQueries": queries, "StartTime": start, "EndTime": end}
        while True:
            page = self.client.get_metric_data(**kwargs)
            for result in page.get("MetricDataResults", []):
                for ts, value in zip(result["Timestamps"], result["Values"], strict=True):
                    if result["Label"] == "rps":
                        value /= self.period_s
                    points.setdefault(ts, {"ts": ts.isoformat(), "service": service})[result["Label"]] = value
            if not page.get("NextToken"):
                return [points[t] for t in sorted(points)]
            kwargs["NextToken"] = page["NextToken"]
