"""Baseline for the evaluation: ONE LLM call given the alert and raw log lines. No agents, no metrics, no history.

This is the "just paste the logs into an LLM" approach the multi-agent design has to beat. It uses the same
model, the same output schema (so the same category list) and the same incident window, to keep it fair.
"""

from __future__ import annotations

from datetime import timedelta

from rootsense.deps import Deps
from rootsense.llm import structured_call
from rootsense.state import Alert, LLMUsage, RootCauseHypothesis

BASELINE_SYSTEM = (
    "You are a senior SRE. Given a production alert and raw service logs from the alert window, identify the "
    "single most likely root-cause category, explain it briefly, list supporting log evidence, and give a "
    "calibrated confidence between 0 and 1."
)


def baseline_prompt(deps: Deps, alert: Alert, max_lines: int) -> str:
    start = alert.fired_at - timedelta(seconds=alert.period_seconds)
    records = deps.logs.query(alert.service, start, alert.fired_at)[-max_lines:]
    lines = "\n".join(f"{r['ts']} {r['level']} {r.get('logger', '')} {r['message']}" for r in records)
    header = f"ALERT: {alert.name} — {alert.description} (observed {alert.observed})"
    return f"{header}\n\nLOGS (last {len(records)} lines):\n{lines}"


def run_baseline(deps: Deps, alert: Alert, max_lines: int = 150) -> tuple[RootCauseHypothesis, LLMUsage]:
    """`max_lines` keeps the prompt inside a 7B model's context window; the multi-agent path compresses the
    same window into signatures instead, which is exactly the difference being measured."""
    return structured_call(
        deps.llm, RootCauseHypothesis, BASELINE_SYSTEM, baseline_prompt(deps, alert, max_lines), "baseline"
    )
