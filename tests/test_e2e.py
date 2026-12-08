"""End-to-end smoke: real service + scenario runner + full graph + HTTP executor, with a SCRIPTED LLM.

This proves the plumbing (service -> fault -> telemetry -> agents -> approval -> fix -> healthy), not the
model's diagnostic quality, which is measured with a real LLM in Phase 3. Run with `make e2e`.
"""

import asyncio
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from conftest import FakeLLM
from langgraph.types import Command

from chaos.run_scenario import load_scenario, run
from rootsense.config import ROOT, Settings
from rootsense.deps import Deps
from rootsense.graph import build_graph
from rootsense.state import ActionPlanDraft, Alert, ProposedAction, RootCauseHypothesis, SkillChoice

pytestmark = pytest.mark.e2e
PORT = 8765
URL = f"http://127.0.0.1:{PORT}"

SCRIPT = {
    "db_pool_exhaustion": ("db_pool_exhaustion", "db-pool-exhaustion", "restart_service"),
    "slow_dependency_with_deploy": ("slow_dependency", "slow-downstream-dependency", "enable_circuit_breaker"),
}


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    data = tmp_path_factory.mktemp("var")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "demo_service.app:app", "--port", str(PORT), "--log-level", "warning"],
        cwd=ROOT,
        env={"DEMO_DATA_DIR": str(data), "PATH": ""},
    )
    for _ in range(50):
        try:
            httpx.get(f"{URL}/health")
            break
        except httpx.HTTPError:
            time.sleep(0.2)
    yield data
    proc.terminate()


@pytest.mark.parametrize("name", list(SCRIPT))
def test_fault_to_fix(service: Path, name: str):
    scenario = {**load_scenario(name), "baseline_seconds": 14, "fault_seconds": 8}
    alert = Alert.model_validate(asyncio.run(run(scenario, URL, service / "alert.json", service)))
    assert httpx.get(f"{URL}/admin/faults").json()["active"] == [scenario["fault"]]

    category, skill, action = SCRIPT[name]
    llm = FakeLLM(
        {
            RootCauseHypothesis: RootCauseHypothesis(category=category, summary="s", evidence=["e"], confidence=0.9),
            SkillChoice: SkillChoice(skill_name=skill, reason="r"),
            ActionPlanDraft: ActionPlanDraft(actions=[ProposedAction(name=action)], risk="low", rollback="none"),
        }
    )
    settings = Settings(_env_file=None, log_dir=service / "logs", metrics_dir=service / "metrics", service_base_url=URL)
    deps = Deps.from_settings(settings)
    deps.llm = llm
    graph = build_graph(deps)
    cfg = {"configurable": {"thread_id": name}}
    paused = graph.invoke({"incident_id": name, "alert": alert}, cfg)
    assert "__interrupt__" in paused
    final = graph.invoke(Command(resume={"approved": True, "approver": "e2e"}), cfg)

    assert final["execution"].healthy_after
    assert httpx.get(f"{URL}/admin/faults").json()["active"] == []
    # the real telemetry reached the RCA prompt
    rca_prompt = next(m for n, m in llm.calls if n == "RootCauseHypothesis")[1].content
    assert "NEW" in rca_prompt and "METRIC ANOMALIES" in rca_prompt
