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
    started = time.perf_counter()
    hyp = state["hypothesis"]
    user = (
        f"Diagnosis: category={hyp.category}, confidence={hyp.confidence:.2f}\n{hyp.summary}\n\n"
        f"Available skills:\n{catalog(deps.skills)}"
    )
    choice, usage = structured_call(deps.llm, SkillChoice, SKILL_SELECTOR_SYSTEM, user, "skill_selector")
    name, reason = choice.skill_name, choice.reason
    if name not in deps.skills:
        # Guardrail: an invented or 'none' name falls back to the skill declared for the category, if any.
        fallback = next((s.name for s in deps.skills.values() if hyp.category in s.applies_to), None)
        log.warning("selector returned %r; falling back to %r", name, fallback)
        name, reason = fallback, f"fallback by category {hyp.category} (LLM chose {choice.skill_name!r})"

    if name is None:
        return {
            "skill": None,
            "llm_usage": [usage],
            "trace": trace("skill_selector", "no skill fits", started),
        }
    skill = deps.skills[name]
    selected = SelectedSkill(name=name, reason=reason, allowed_actions=skill.actions, body=skill.body())
    return {"skill": selected, "llm_usage": [usage], "trace": trace("skill_selector", name, started)}


def route_after_skill(state: IncidentState) -> Literal["remediate", "report"]:
    return "remediate" if state.get("skill") else "report"
