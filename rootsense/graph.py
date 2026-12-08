"""Graph wiring only — all logic lives in nodes/.

START -> triage -> (logs | metrics | history) -> root_cause --low confidence--> refine -> (fan-out again)
                                                          \\-> select_skill -> remediate -> approval
                                                                   -> execute -> report -> END
"""

from __future__ import annotations

from functools import partial

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph

from rootsense.deps import Deps
from rootsense.nodes.approval import approval, route_after_approval
from rootsense.nodes.executor import execute
from rootsense.nodes.history_agent import history_agent
from rootsense.nodes.log_agent import log_agent
from rootsense.nodes.metrics_agent import metrics_agent
from rootsense.nodes.remediation import remediate, route_after_plan
from rootsense.nodes.report import report
from rootsense.nodes.root_cause import refine, root_cause, route_after_rca
from rootsense.nodes.skill_selector import route_after_skill, select_skill
from rootsense.nodes.triage import triage
from rootsense.state import IncidentState, state_models

EVIDENCE_AGENTS = ["logs", "metrics", "history"]
# Explicit allowlist for checkpoint deserialisation: only our own state models may be revived from a checkpoint.
SERDE = JsonPlusSerializer(allowed_msgpack_modules=[("rootsense.state", n) for n in state_models()])


def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver | None = None):
    g = StateGraph(IncidentState)
    g.add_node("triage", partial(triage, deps=deps))
    g.add_node("logs", partial(log_agent, deps=deps))
    g.add_node("metrics", partial(metrics_agent, deps=deps))
    g.add_node("history", partial(history_agent, deps=deps))
    g.add_node("root_cause", partial(root_cause, deps=deps))
    g.add_node("refine", partial(refine, deps=deps))
    g.add_node("select_skill", partial(select_skill, deps=deps))
    g.add_node("remediate", partial(remediate, deps=deps))
    g.add_node("approval", approval)
    g.add_node("execute", partial(execute, deps=deps))
    g.add_node("report", report)

    g.add_edge(START, "triage")
    for src in ("triage", "refine"):
        for agent in EVIDENCE_AGENTS:
            g.add_edge(src, agent)  # fan-out: the three agents run in the same superstep, concurrently
    g.add_edge(EVIDENCE_AGENTS, "root_cause")  # fan-in: waits for all three
    g.add_conditional_edges("root_cause", partial(route_after_rca, deps=deps), ["refine", "select_skill"])
    g.add_conditional_edges("select_skill", route_after_skill, ["remediate", "report"])
    g.add_conditional_edges("remediate", route_after_plan, ["approval", "report"])
    g.add_conditional_edges("approval", route_after_approval, ["execute", "report"])
    g.add_edge("execute", "report")
    g.add_edge("report", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver(serde=SERDE))
