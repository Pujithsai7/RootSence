"""Triage: deterministic. Parsing an alert into service/severity/window needs rules, not an LLM."""

from __future__ import annotations

import time
from datetime import timedelta

from rootsense.deps import Deps
from rootsense.nodes._common import trace
from rootsense.state import IncidentState, Severity, Triage


def severity_for(observed: float, threshold: float) -> Severity:
    ratio = observed / threshold if threshold > 0 else float("inf")
    if ratio >= 3:
        return "critical"
    if ratio >= 1.5:
        return "high"
    return "medium" if ratio >= 1 else "low"


def triage(state: IncidentState, deps: Deps) -> dict:
    started = time.perf_counter()
    a = state["alert"]
    result = Triage(
        service=a.service,
        severity=severity_for(a.observed, a.threshold),
        window_start=a.fired_at - timedelta(seconds=a.period_seconds),
        window_end=a.fired_at,
        symptom=f"{a.metric}={a.observed:g} (threshold {a.threshold:g})",
    )
    msg = f"{result.severity} on {result.service}: {result.symptom}"
    return {"triage": result, "rca_iterations": 0, "trace": trace("triage", msg, started)}
