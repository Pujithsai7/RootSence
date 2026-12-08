"""Log agent: deterministic signature extraction; the LLM only writes a short summary."""

from __future__ import annotations

import time

from pydantic import BaseModel

from rootsense.analysis.logs import extract_events, extract_signatures, filter_by_terms
from rootsense.deps import Deps
from rootsense.llm import structured_call
from rootsense.nodes._common import trace, windows
from rootsense.prompts import LOG_SUMMARY_SYSTEM
from rootsense.state import IncidentState, LogEvidence


class LogSummary(BaseModel):
    summary: str


def log_agent(state: IncidentState, deps: Deps) -> dict:
    started = time.perf_counter()
    service = state["triage"].service
    base_start, start, end = windows(state)
    records = deps.logs.query(service, start, end)
    baseline = deps.logs.query(service, base_start, start)

    focused = filter_by_terms(records, state.get("search_query")) or records
    sigs = extract_signatures(focused, baseline)
    evidence = LogEvidence(
        total_lines=len(records),
        error_lines=sum(r.get("level") in ("ERROR", "CRITICAL") for r in records),
        signatures=sigs,
        events=extract_events(records),
    )
    if not sigs:
        return {"log_evidence": evidence, "trace": trace("logs", "no warning/error signatures", started)}

    digest = "\n".join(f"[{s.level}] x{s.count} {'NEW ' if s.is_new else ''}{s.logger}: {s.signature}" for s in sigs)
    events = "\n".join(evidence.events) or "none"
    out, usage = structured_call(
        deps.llm, LogSummary, LOG_SUMMARY_SYSTEM, f"Signatures:\n{digest}\n\nChange events:\n{events}", "logs"
    )
    evidence = evidence.model_copy(update={"summary": out.summary})
    msg = f"{len(records)} lines, {len(sigs)} signatures, {sum(s.is_new for s in sigs)} new"
    return {"log_evidence": evidence, "llm_usage": [usage], "trace": trace("logs", msg, started)}
