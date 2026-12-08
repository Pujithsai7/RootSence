"""Remediation agent: drafts a plan from the chosen skill, then a deterministic guard drops anything that
is not on the skill's allowlist or has invalid parameters. The LLM proposes; code disposes."""

from __future__ import annotations

import time
from typing import Literal

from pydantic import ValidationError

from rootsense.actions import ACTIONS, validate_params
from rootsense.deps import Deps
from rootsense.llm import structured_call
from rootsense.nodes._common import trace
from rootsense.prompts import REMEDIATION_SYSTEM
from rootsense.state import ActionPlanDraft, IncidentState, RemediationPlan


def guard(draft: ActionPlanDraft, allowed: list[str]) -> RemediationPlan:
    ok, rejected = [], []
    for action in draft.actions:
        if action.name not in allowed or action.name not in ACTIONS:
            rejected.append(action)
            continue
        try:
            ok.append(action.model_copy(update={"params": validate_params(action.name, action.params)}))
        except ValidationError:
            rejected.append(action)
    return RemediationPlan(actions=ok, rejected=rejected, risk=draft.risk, rollback=draft.rollback)


def remediate(state: IncidentState, deps: Deps) -> dict:
    started = time.perf_counter()
    skill, hyp = state["skill"], state["hypothesis"]
    allowed = "\n".join(
        f"- {n}: {ACTIONS[n].description}; params schema: {ACTIONS[n].params.model_json_schema().get('properties', {})}"
        for n in skill.allowed_actions
        if n in ACTIONS
    )
    user = f"Diagnosis: {hyp.summary}\n\nRunbook:\n{skill.body}\n\nAllowed actions:\n{allowed}"
    draft, usage = structured_call(deps.llm, ActionPlanDraft, REMEDIATION_SYSTEM, user, "remediation")
    plan = guard(draft, skill.allowed_actions)
    msg = f"{[a.name for a in plan.actions]}; rejected {[a.name for a in plan.rejected]}"
    return {"plan": plan, "llm_usage": [usage], "trace": trace("remediation", msg, started)}


def route_after_plan(state: IncidentState) -> Literal["approval", "report"]:
    return "approval" if state["plan"].actions else "report"
