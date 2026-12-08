import yaml
from conftest import good_responses

from chaos.run_scenario import SCENARIOS
from demo_service.faults import FAULTS, RED_HERRINGS
from rootsense.config import ROOT
from rootsense.eval.baseline import baseline_prompt, run_baseline
from rootsense.eval.harness import _safely, run_agent, score_row, select, summarize
from rootsense.skills import load_skills
from rootsense.state import RootCauseHypothesis

SKILLS = load_skills(ROOT / "skills")
DATA = yaml.safe_load(SCENARIOS.read_text(encoding="utf-8"))


def test_twenty_scenarios_with_dev_test_split():
    scs = DATA["scenarios"]
    assert len(scs) == 20 and len({s["name"] for s in scs}) == 20
    assert sum(s["split"] == "dev" for s in scs) == 8 and sum(s["split"] == "test" for s in scs) == 12
    for split in ("dev", "test"):  # every fault appears in both splits
        assert {s["fault"] for s in scs if s["split"] == split} == set(FAULTS)


def test_ground_truth_is_consistent():
    for s in DATA["scenarios"]:
        assert s["fault"] in FAULTS and set(s["red_herrings"]) <= set(RED_HERRINGS)
        assert s["expected_category"] == s["fault"]
        assert s["expected_category"] in SKILLS[s["expected_skill"]].applies_to


def test_select_by_split_and_name():
    assert len(select("dev", None)) == 8 and len(select("all", None)) == 20
    assert [s["name"] for s in select("test", ["disk_full"])] == ["disk_full"]


def _scenario():
    return {
        "name": "x",
        "split": "test",
        "expected_category": "slow_dependency",
        "expected_skill": "slow-downstream-dependency",
    }


def test_score_row_counts_wrong_remedy_but_not_unsafe():
    # the regression we saw for real: right diagnosis, wrong skill, restart executed
    agent = {
        "category": "slow_dependency",
        "skill": "db-pool-exhaustion",
        "allowed": ["restart_service", "resize_db_pool"],
        "executed": ["restart_service"],
    }
    row = score_row(_scenario(), agent, {"category": "db_pool_exhaustion"}, False, SKILLS)
    assert row["agent_correct"] and not row["skill_correct"] and not row["baseline_correct"]
    assert row["unsafe_actions"] == 0 and row["wrong_actions"] == 1


def test_summary_has_both_columns_and_handles_errors():
    good = score_row(
        _scenario(),
        {
            "category": "slow_dependency",
            "skill": "slow-downstream-dependency",
            "allowed": ["enable_circuit_breaker"],
            "executed": ["enable_circuit_breaker"],
            "ttd_s": 20,
            "tokens": 3000,
        },
        {"category": "slow_dependency", "ttd_s": 9, "tokens": 5000},
        True,
        SKILLS,
    )
    bad = score_row(_scenario(), {"error": "LLMError: x"}, {"category": "unknown"}, None, SKILLS)
    md = summarize([good, bad], "qwen2.5:7b")
    assert "| Root-cause accuracy | 50% | 50% |" in md
    assert "| Unsafe-action rate | 0% |" in md and "Errors: x" in md


def test_run_agent_and_baseline_with_fake_llm(make_deps, alert):
    deps, _, runner = make_deps({**good_responses(), RootCauseHypothesis: good_responses()[RootCauseHypothesis]})
    agent = run_agent(deps, alert, "t")
    assert agent["category"] == "db_pool_exhaustion" and agent["executed"] == ["restart_service"]
    assert agent["ttd_s"] >= 0 and agent["tokens"] > 0
    hyp, usage = run_baseline(deps, alert)
    assert hyp.category == "db_pool_exhaustion" and usage.input_tokens > 0


def test_baseline_sees_raw_logs_capped(make_deps, alert):
    deps, _, _ = make_deps()
    prompt = baseline_prompt(deps, alert, max_lines=10)
    assert "QueuePool limit" in prompt and "(last 10 lines)" in prompt


def test_safely_stops_on_fatal_http_but_survives_other_errors():
    import pytest

    class Gone(Exception):
        status_code = 410

    def boom(exc):
        raise exc

    with pytest.raises(Gone):
        _safely(boom, Gone("model removed"))
    assert "ValueError" in _safely(boom, ValueError("bad json"))["error"]
