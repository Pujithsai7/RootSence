"""Metrics agent: fully deterministic anomaly detection vs baseline (no LLM call needed)."""

from __future__ import annotations

import time

from rootsense.analysis.metrics import METRICS, detect_anomalies
from rootsense.deps import Deps
from rootsense.nodes._common import trace, windows
from rootsense.state import IncidentState, MetricEvidence


def metrics_agent(state: IncidentState, deps: Deps) -> dict:
    started = time.perf_counter()
    service = state["triage"].service
    base_start, start, end = windows(state)
    anomalies = detect_anomalies(
        deps.metrics.query(service, start, end), deps.metrics.query(service, base_start, start)
    )
    msg = ", ".join(f"{a.metric} {a.change_pct:+.0f}%" for a in anomalies) or "no anomalies"
    return {
        "metric_evidence": MetricEvidence(anomalies=anomalies, checked=METRICS),
        "trace": trace("metrics", msg, started),
    }
