"""History RAG agent: retrieve similar past postmortems."""

from __future__ import annotations

import time

from rootsense.analysis.logs import extract_signatures
from rootsense.deps import Deps
from rootsense.nodes._common import trace, windows
from rootsense.state import HistoryEvidence, IncidentState, PastIncident


def build_query(state: IncidentState, deps: Deps) -> str:
    """Query from the current error text. Runs in parallel with the log agent, so it cannot read
    log_evidence from this pass; it re-derives the top signatures cheaply (pure Python)."""
    if state.get("search_query"):
        return state["search_query"]
    service = state["triage"].service
    base_start, start, end = windows(state)
    sigs = extract_signatures(deps.logs.query(service, start, end), deps.logs.query(service, base_start, start))
    return " ".join(s.signature for s in sigs[:5] if s.is_new) or state["alert"].description


def history_agent(state: IncidentState, deps: Deps) -> dict:
    started = time.perf_counter()
    query = build_query(state, deps)
    matches = [PastIncident(doc_id=d, title=t, score=s, snippet=snip) for d, t, s, snip in deps.history.search(query)]
    msg = ", ".join(f"{m.doc_id} ({m.score})" for m in matches) or "no matches"
    return {
        "history_evidence": HistoryEvidence(query=query, matches=matches),
        "trace": trace("history", msg, started),
    }
