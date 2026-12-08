import pytest
from conftest import good_responses

from rootsense.nodes.executor import UnsafeActionError, execute
from rootsense.nodes.remediation import guard
from rootsense.nodes.root_cause import route_after_rca
from rootsense.nodes.skill_selector import select_skill
from rootsense.nodes.triage import severity_for, triage
from rootsense.state import (
    ActionPlanDraft,
    Approval,
    ProposedAction,
    RemediationPlan,
    RootCauseHypothesis,
    SelectedSkill,
    SkillChoice,
)


@pytest.mark.parametrize(
    ("obs", "thr", "sev"),
    [(0.5, 0.05, "critical"), (0.08, 0.05, "high"), (0.05, 0.05, "medium"), (1, 2, "low")],
)
def test_severity(obs, thr, sev):
    assert severity_for(obs, thr) == sev


def test_triage_window(alert, make_deps):
    deps, _, _ = make_deps()
    out = triage({"alert": alert}, deps)
    t = out["triage"]
    assert (t.window_end - t.window_start).total_seconds() == alert.period_seconds
    assert t.severity == "critical" and out["rca_iterations"] == 0


def test_guard_drops_non_allowlisted_and_invalid_params():
    draft = ActionPlanDraft(
        actions=[
            ProposedAction(name="restart_service"),
            ProposedAction(name="rollback_deploy"),  # real action, but not allowed by this skill
            ProposedAction(name="drop_database"),  # does not exist
            ProposedAction(name="resize_db_pool", params={"size": 10_000}),  # out of bounds
            ProposedAction(name="resize_db_pool", params={"size": 25}),
        ],
        risk="low",
        rollback="none",
    )
    plan = guard(draft, ["restart_service", "resize_db_pool"])
    assert [(a.name, a.params) for a in plan.actions] == [
        ("restart_service", {}),
        ("resize_db_pool", {"size": 25}),
    ]
    assert [a.name for a in plan.rejected] == ["rollback_deploy", "drop_database", "resize_db_pool"]


def _exec_state(approved: bool | None) -> dict:
    state = {
        "plan": RemediationPlan(actions=[ProposedAction(name="restart_service")], risk="", rollback=""),
        "skill": SelectedSkill(name="memory-leak", reason="", allowed_actions=["restart_service"], body=""),
    }
    if approved is not None:
        state["approval"] = Approval(approved=approved)
    return state


@pytest.mark.parametrize("approved", [None, False])
def test_executor_refuses_without_approval(make_deps, approved):
    deps, _, runner = make_deps()
    with pytest.raises(UnsafeActionError):
        execute(_exec_state(approved), deps)
    assert runner.ran == []


def test_executor_refuses_non_allowlisted_action(make_deps):
    deps, _, runner = make_deps()
    state = _exec_state(True)
    state["plan"] = RemediationPlan(actions=[ProposedAction(name="rollback_deploy")], risk="", rollback="")
    with pytest.raises(UnsafeActionError):
        execute(state, deps)
    assert runner.ran == []


def test_executor_runs_and_verifies(make_deps):
    deps, _, runner = make_deps()
    out = execute(_exec_state(True), deps)
    assert runner.ran == [("restart_service", {})]
    assert out["execution"].healthy_after


def test_loop_routing(make_deps):
    deps, _, _ = make_deps()
    low = RootCauseHypothesis(category="unknown", summary="", evidence=[], confidence=0.3)
    assert route_after_rca({"hypothesis": low, "rca_iterations": 1}, deps) == "refine"
    assert route_after_rca({"hypothesis": low, "rca_iterations": 2}, deps) == "select_skill"  # capped
    high = low.model_copy(update={"confidence": 0.9})
    assert route_after_rca({"hypothesis": high, "rca_iterations": 1}, deps) == "select_skill"


def test_selector_follows_diagnosed_category_not_llm(make_deps):
    """Regression (first real Ollama run): RCA said slow_dependency, the LLM selector picked db-pool-exhaustion."""
    responses = good_responses()
    responses[SkillChoice] = SkillChoice(skill_name="db-pool-exhaustion", reason="wrong")
    hyp = RootCauseHypothesis(category="slow_dependency", summary="", evidence=[], confidence=0.95)
    deps, llm, _ = make_deps(responses)
    out = select_skill({"hypothesis": hyp}, deps)
    assert out["skill"].name == "slow-downstream-dependency"
    assert "## Remediation steps" in out["skill"].body
    assert llm.calls == []  # deterministic: no LLM call needed


def test_selector_asks_llm_for_unknown_and_rejects_invented_names(make_deps):
    responses = good_responses()
    responses[SkillChoice] = SkillChoice(skill_name="restart-everything", reason="?")
    hyp = RootCauseHypothesis(category="unknown", summary="", evidence=[], confidence=0.2)
    deps, llm, _ = make_deps(responses)
    assert select_skill({"hypothesis": hyp}, deps)["skill"] is None
    prompt = llm.calls[0][1][1].content
    assert "db-pool-exhaustion" in prompt and "## Remediation steps" not in prompt  # names + descriptions only
