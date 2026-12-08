"""Whole-graph tests with a scripted LLM: fan-out, loop, interrupt/resume, approve and reject paths."""

from conftest import good_responses
from langgraph.types import Command

from rootsense.graph import build_graph
from rootsense.state import ActionPlanDraft, ProposedAction, RootCauseHypothesis

CONFIG = {"configurable": {"thread_id": "t1"}}


def _start(deps, alert):
    graph = build_graph(deps)
    result = graph.invoke({"incident_id": "inc-1", "alert": alert}, CONFIG)
    return graph, result


def test_pauses_for_approval_before_any_action(make_deps, alert):
    deps, _, runner = make_deps()
    graph, result = _start(deps, alert)
    [intr] = result["__interrupt__"]
    assert intr.value["actions"][0]["name"] == "restart_service"
    assert runner.ran == []  # nothing executed while waiting
    assert graph.get_state(CONFIG).next == ("approval",)


def test_approve_executes_and_reports(make_deps, alert, caplog):
    deps, llm, runner = make_deps()
    graph, _ = _start(deps, alert)
    final = graph.invoke(Command(resume={"approved": True, "approver": "alice"}), CONFIG)
    assert "unregistered type" not in caplog.text  # state models are allowlisted for checkpoint serde
    assert runner.ran == [("restart_service", {})]
    assert final["execution"].healthy_after
    assert (
        "db_pool_exhaustion" in final["report_markdown"] and "healthy afterwards: **yes**" in final["report_markdown"]
    )
    # evidence agents all ran and fed the root-cause prompt
    rca_prompt = next(m for name, m in llm.calls if name == "RootCauseHypothesis")[1].content
    assert "QueuePool limit" in rca_prompt and "db_pool_in_use" in rca_prompt and "SIMILAR PAST INCIDENTS" in rca_prompt
    assert {e.node for e in final["trace"]} >= {
        "triage",
        "logs",
        "metrics",
        "history",
        "root_cause",
        "executor",
        "report",
    }
    assert len(final["llm_usage"]) == 3  # log summary, rca, remediation (triage, metrics, skill routing are LLM-free)


def test_reject_executes_nothing(make_deps, alert):
    deps, _, runner = make_deps()
    graph, _ = _start(deps, alert)
    final = graph.invoke(Command(resume={"approved": False, "approver": "bob"}), CONFIG)
    assert runner.ran == [] and "execution" not in final
    assert "rejected by bob" in final["report_markdown"]


def test_low_confidence_refines_once_then_proceeds(make_deps, alert):
    responses = good_responses()
    low = responses[RootCauseHypothesis].model_copy(update={"confidence": 0.4})
    responses[RootCauseHypothesis] = [low, low]
    deps, llm, _ = make_deps(responses)
    _, result = _start(deps, alert)
    assert sum(name == "RootCauseHypothesis" for name, _ in llm.calls) == 2  # MAX_RCA_ITERATIONS=2
    assert "__interrupt__" in result


def test_unsafe_llm_plan_is_filtered_and_never_offered(make_deps, alert):
    responses = good_responses()
    responses[ActionPlanDraft] = ActionPlanDraft(actions=[ProposedAction(name="drop_database")], risk="", rollback="")
    deps, _, runner = make_deps(responses)
    _, result = _start(deps, alert)
    assert "__interrupt__" not in result  # nothing allowlisted left -> escalate, no approval prompt
    assert "drop_database" in result["report_markdown"] and runner.ran == []
