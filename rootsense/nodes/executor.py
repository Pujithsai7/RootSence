"""Executor: runs approved, allowlisted actions, then verifies service health."""

from __future__ import annotations

import time

from rootsense.deps import Deps
from rootsense.nodes._common import trace
from rootsense.state import ActionResult, Execution, IncidentState


class UnsafeActionError(RuntimeError):
    pass


def execute(state: IncidentState, deps: Deps) -> dict:
    started = time.perf_counter()
    approval, plan, skill = state.get("approval"), state["plan"], state["skill"]
    # Defence in depth: the graph routing already guarantees this, but the executor must never trust that.
    if approval is None or not approval.approved:
        raise UnsafeActionError("execute reached without human approval")
    results = []
    for action in plan.actions:
        if action.name not in skill.allowed_actions:
            raise UnsafeActionError(f"{action.name} is not allowlisted by skill {skill.name}")
        ok, detail = deps.actions.run(action.name, action.params)
        results.append(ActionResult(name=action.name, ok=ok, detail=detail))
        if not ok:
            break  # stop on first failure; don't stack changes on a half-applied plan

    healthy = False
    for _ in range(deps.settings.verify_attempts):
        if deps.actions.healthy():
            healthy = True
            break
        time.sleep(deps.settings.verify_interval_s)
    msg = f"{sum(r.ok for r in results)}/{len(plan.actions)} actions ok, healthy_after={healthy}"
    return {
        "execution": Execution(results=results, healthy_after=healthy),
        "trace": trace("executor", msg, started),
    }
