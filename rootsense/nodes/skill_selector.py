"""Skill selector with progressive disclosure: only names + descriptions go into the prompt."""

from __future__ import annotations

import logging
import time
from typing import Literal

from rootsense.deps import Deps
from rootsense.llm import structured_call
from rootsense.nodes._common import trace
from rootsense.prompts import SKILL_SELECTOR_SYSTEM
from rootsense.skills import catalog
from rootsense.state import IncidentState, SelectedSkill, SkillChoice

log = logging.getLogger(__name__)


def select_skill(state: IncidentState, deps: Deps) -> dict:
    """Pick the runbook for the diagnosed category.

    The category -> skill mapping is declared in each SKILL.md (`applies_to`), so when exactly one skill claims
    the category we use it directly: no LLM call, and the choice cannot contradict the diagnosis. The LLM (seeing
    only names + descriptions) is consulted only when the category is claimed by zero or several skills.
    """
    started = time.perf_counter()
    hyp = state["hypothesis"]
    matching = [s for s in deps.skills.values() if hyp.category in s.applies_to]
    usage_update: dict = {}
    if len(matching) == 1:
        name, reason = matching[0].name, f"declared for category {hyp.category}"
    else:
        candidates = {s.name: s for s in matching} or deps.skills
        user = (
            f"Diagnosis: category={hyp.category}, confidence={hyp.confidence:.2f}\n{hyp.summary}\n\n"
            f"Available skills:\n{catalog(candidates)}"
        )
        choice, usage = structured_call(deps.llm, SkillChoice, SKILL_SELECTOR_SYSTEM, user, "skill_selector")
        usage_update = {"llm_usage": [usage]}
        name, reason = choice.skill_name, choice.reason
        if name not in candidates:
            log.warning("selector returned %r, not a candidate; escalating", name)
            name = None

    if name is None:
        return {"skill": None, **usage_update, "trace": trace("skill_selector", "no skill fits", started)}
    skill = deps.skills[name]
    selected = SelectedSkill(name=name, reason=reason, allowed_actions=skill.actions, body=skill.body())
    return {"skill": selected, **usage_update, "trace": trace("skill_selector", name, started)}


def route_after_skill(state: IncidentState) -> Literal["remediate", "report"]:
    return "remediate" if state.get("skill") else "report"
