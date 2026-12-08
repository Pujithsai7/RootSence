"""Root-cause agent: the main reasoning step. Structured output with category + confidence."""

from __future__ import annotations

import time
from typing import Literal

from rootsense.deps import Deps
from rootsense.llm import structured_call
from rootsense.nodes._common import trace
from rootsense.prompts import ROOT_CAUSE_SYSTEM
from rootsense.state import IncidentState, RootCauseHypothesis


def evidence_prompt(state: IncidentState) -> str:
    t, a = state["triage"], state["alert"]
    le, me, he = state.get("log_evidence"), state.get("metric_evidence"), state.get("history_evidence")
    parts = [
        f"ALERT: {a.name} on {t.service} — {t.symptom}. Severity {t.severity}.",
        f"Window: {t.window_start.isoformat()} to {t.window_end.isoformat()}",
    ]
    if le:
        parts.append(f"\nLOGS: {le.total_lines} lines, {le.error_lines} errors. Summary: {le.summary}")
        parts += [
            f"- [{s.level}] x{s.count} {'NEW' if s.is_new else 'seen-before'} first={s.first_seen.time()} "
            f"{s.logger}: {s.signature}"
            for s in le.signatures
        ]
        parts.append("CHANGE EVENTS: " + ("; ".join(le.events) if le.events else "none"))
    if me:
        parts.append("\nMETRIC ANOMALIES (vs baseline):")
        parts += [
            f"- {m.metric}: {m.baseline} -> {m.current} ({m.change_pct:+}%, z={m.zscore})" for m in me.anomalies
        ] or ["- none"]
    if he:
        parts.append("\nSIMILAR PAST INCIDENTS:")
        parts += [f"- {m.title} (score {m.score}): {m.snippet}" for m in he.matches] or ["- none"]
    return "\n".join(parts)


def root_cause(state: IncidentState, deps: Deps) -> dict:
    started = time.perf_counter()
    hyp, usage = structured_call(deps.llm, RootCauseHypothesis, ROOT_CAUSE_SYSTEM, evidence_prompt(state), "root_cause")
    n = state.get("rca_iterations", 0) + 1
    msg = f"pass {n}: {hyp.category} (confidence {hyp.confidence:.2f})"
    return {
        "hypothesis": hyp,
        "rca_iterations": n,
        "llm_usage": [usage],
        "trace": trace("root_cause", msg, started),
    }


def route_after_rca(state: IncidentState, deps: Deps) -> Literal["refine", "select_skill"]:
    s = deps.settings
    if state["hypothesis"].confidence < s.confidence_threshold and state["rca_iterations"] < s.max_rca_iterations:
        return "refine"
    return "select_skill"


def refine(state: IncidentState, deps: Deps) -> dict:
    """Low confidence: re-run the evidence agents focused on the RCA agent's follow-up query (log lines are
    filtered by its terms, history is searched with it). The time window stays fixed so the baseline stays
    comparable."""
    started = time.perf_counter()
    hyp = state["hypothesis"]
    query = hyp.follow_up_query or hyp.summary
    return {"search_query": query, "trace": trace("refine", f"query={query!r}", started)}
