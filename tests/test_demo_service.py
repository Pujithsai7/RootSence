"""Demo service, in-process via TestClient (no network)."""

import json
import typing

import pytest
from fastapi.testclient import TestClient

from demo_service import app as app_module
from demo_service import faults, telemetry
from demo_service.faults import FAULTS
from rootsense.actions import ACTIONS, HttpActionRunner
from rootsense.config import ROOT
from rootsense.skills import load_skills
from rootsense.state import Category


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(telemetry, "DATA_DIR", tmp_path)
    monkeypatch.setattr(faults, "TIME_SCALE", 0)
    with TestClient(app_module.app) as c:
        c.delete("/admin/faults")
        yield c


def _traffic(client, n=40):
    for i in range(n):
        client.post("/orders")
        client.get(f"/orders/ord_{i:010x}")


def test_fault_names_match_categories():
    assert set(FAULTS) == set(typing.get_args(Category)) - {"unknown"}


@pytest.mark.parametrize("fault", FAULTS)
def test_logs_never_contain_ground_truth(client, tmp_path, fault):
    client.post(f"/admin/faults/{fault}")
    _traffic(client)
    text = (tmp_path / "logs" / "orders.jsonl").read_text().lower()
    for name in FAULTS:
        assert name not in text and name.replace("_", " ") not in text


@pytest.mark.parametrize(
    "skill", sorted(load_skills(ROOT / "skills").values(), key=lambda s: s.name), ids=lambda s: s.name
)
def test_each_skill_action_clears_its_fault(client, skill):
    """The runbook's first allowlisted action really fixes the fault it is written for."""
    [fault] = skill.applies_to
    client.post(f"/admin/faults/{fault}")
    assert client.get("/health").json()["status"] == "degraded"
    action = skill.actions[0]
    spec = ACTIONS[action]
    params = {"size": 30} if action == "resize_db_pool" else spec.params().model_dump()
    assert client.request(spec.method, spec.path, json=params or None).status_code == 200
    assert client.get("/health").json()["status"] == "ok"


def test_wrong_action_does_not_clear_fault(client):
    client.post("/admin/faults/disk_full")
    client.post("/admin/restart")
    assert client.get("/admin/faults").json()["active"] == ["disk_full"]


def test_errors_are_logged_as_json(client, tmp_path):
    client.post("/admin/faults/disk_full")
    _traffic(client, 10)
    lines = [json.loads(x) for x in (tmp_path / "logs" / "orders.jsonl").read_text().splitlines()]
    assert any("Errno 28" in r["message"] and r["level"] == "ERROR" for r in lines)


def test_http_runner_against_service(client):
    runner = HttpActionRunner("http://testserver")
    runner.client = client  # route through the in-process app instead of the network
    client.post("/admin/faults/cache_outage")
    assert not runner.healthy()
    ok, _ = runner.run("failover_cache", {})
    assert ok and runner.healthy()
