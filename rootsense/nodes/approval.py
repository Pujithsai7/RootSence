"""Human approval via LangGraph interrupt().

interrupt() pauses the graph and persists state in the checkpointer; the CLI (or Slack in Phase 4) resumes
with Command(resume={...}). On resume LangGraph re-runs this node from the top, so it must have no side
effects before interrupt() — it only builds the payload.
"""

from __future__ import annotations

import time
from typing import Literal

from langgraph.types import interrupt

from rootsense.nodes._common import trace
from rootsense.state import Approval, IncidentState


def approval(state: IncidentState) -> dict:
    plan, hyp = state["plan"], state["hypothesis"]
    decision = interrupt(
        {
            "incident_id": state["incident_id"],
            "hypothesis": hyp.model_dump(),
            "skill": state["skill"].name,
            "actions": [a.model_dump() for a in plan.actions],
            "risk": plan.risk,
            "rollback": plan.rollback,
        }
    )
    started = time.perf_counter()
    result = Approval.model_validate(decision)
    msg = f"{'approved' if result.approved else 'rejected'} by {result.approver}"
    return {"approval": result, "trace": trace("approval", msg, started)}


def route_after_approval(state: IncidentState) -> Literal["execute", "report"]:
    return "execute" if state["approval"].approved else "report"
