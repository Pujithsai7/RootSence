"""Lambda entry points and the S3/DynamoDB archive, with fake boto3 clients (no network, no AWS account)."""

import json

import pytest
from fastapi.testclient import TestClient

from demo_service import app as app_module
from demo_service import faults, telemetry
from rootsense import cli
from rootsense import lambda_handler as copilot_lambda
from rootsense.archive import archive_incident
from rootsense.config import Settings
from rootsense.state import Approval, Execution, RootCauseHypothesis, SelectedSkill

pytest.importorskip("mangum")
from demo_service.lambda_handler import DynamoStateStore  # noqa: E402

TOKEN = "t" * 20


class FakeDynamo:
    def __init__(self):
        self.items, self.puts = {}, []

    def get_item(self, TableName, Key, ConsistentRead):
        item = self.items.get(Key["service"]["S"])
        return {"Item": item} if item else {}

    def put_item(self, TableName, Item):
        self.puts.append((TableName, Item))
        if "service" in Item:
            self.items[Item["service"]["S"]] = Item


@pytest.fixture
def lambda_client(tmp_path, monkeypatch):
    """The orders app as the Lambda runs it: shared state in (fake) DynamoDB, admin token, per-request EMF."""
    monkeypatch.setattr(telemetry, "DATA_DIR", tmp_path)
    monkeypatch.setattr(faults, "TIME_SCALE", 0)
    monkeypatch.setattr(app_module, "ADMIN_TOKEN", TOKEN)
    monkeypatch.setattr(app_module, "PER_REQUEST_METRICS", True)
    monkeypatch.setattr(app_module, "metrics", telemetry.Metrics())
    db = FakeDynamo()
    monkeypatch.setattr(app_module, "store", DynamoStateStore("state", client=db))
    yield TestClient(app_module.app), db, tmp_path  # no `with`: Lambda runs without the lifespan flush loop


def test_admin_api_needs_the_token(lambda_client):
    client, _, _ = lambda_client
    assert client.post("/admin/faults/disk_full").status_code == 403
    assert client.post("/admin/faults/disk_full", headers={"x-admin-token": "wrong"}).status_code == 403
    assert client.post("/admin/faults/disk_full", headers={"x-admin-token": TOKEN}).status_code == 200
    assert client.get("/health").status_code == 200  # non-admin routes stay public


def test_fault_state_is_shared_through_dynamodb(lambda_client, monkeypatch):
    client, db, _ = lambda_client
    client.post("/admin/faults/cache_outage", headers={"x-admin-token": TOKEN})
    # another Lambda instance: fresh process memory, same table
    monkeypatch.setattr(app_module, "state", faults.ServiceState())
    assert client.get("/health").json()["status"] == "degraded"
    client.post("/admin/cache/failover", headers={"x-admin-token": TOKEN})
    monkeypatch.setattr(app_module, "state", faults.ServiceState(cache_ok=False))
    assert client.get("/health").json()["status"] == "ok"
    assert json.loads(db.items["orders"]["state"]["S"])["in_flight_db"] == 0


def test_one_metric_snapshot_per_request(lambda_client):
    client, _, tmp_path = lambda_client
    for _ in range(3):
        client.post("/orders")
    points = [json.loads(line) for line in (tmp_path / "metrics" / "orders.jsonl").read_text().splitlines()]
    assert len(points) == 3 and all(p["rps"] == 1.0 for p in points)  # CloudWatch sums rps per period


def test_copilot_handler_routes_run_and_resume(monkeypatch, alert):
    calls = []
    monkeypatch.setattr(cli, "run", lambda *a, **kw: calls.append(("run", kw)) or 0)
    monkeypatch.setattr(cli, "resume", lambda *a: calls.append(("resume", a)) or 0)
    out = copilot_lambda.handler({"action": "run", "alert": json.loads(alert.model_dump_json())})
    assert out["exit_code"] == 0 and out["incident_id"] == calls[0][1]["incident_id"]
    copilot_lambda.handler({"action": "resume", "incident_id": "inc-1", "approve": True, "approver": "al"})
    assert calls[1] == ("resume", ("inc-1", True, "al", ""))
    with pytest.raises(ValueError):
        copilot_lambda.handler({"action": "execute"})


def test_copilot_handler_never_auto_approves(monkeypatch, alert):
    seen = {}
    monkeypatch.setattr(cli, "run", lambda path, approver, auto_yes, **kw: seen.update(auto_yes=auto_yes) or 0)
    copilot_lambda.handler({"alert": json.loads(alert.model_dump_json())})
    assert seen["auto_yes"] is False


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = Body


def test_archive_writes_report_trace_and_summary_row(alert):
    s3, ddb = FakeS3(), FakeDynamo()
    state = {
        "incident_id": "inc-9",
        "alert": alert,
        "report_markdown": "# report",
        "hypothesis": RootCauseHypothesis(category="disk_full", summary="s", evidence=[], confidence=0.8),
        "skill": SelectedSkill(name="disk-full", reason="r", allowed_actions=["cleanup_disk"], body=""),
        "approval": Approval(approved=True, approver="alice"),
        "execution": Execution(results=[], healthy_after=True),
    }
    settings = Settings(_env_file=None, reports_bucket="b", incidents_table="inc")
    key = archive_incident(settings, state, {"trace": []}, s3=s3, ddb=ddb)
    assert key == "reports/inc-9.md" and s3.objects[("b", key)] == b"# report"
    assert ("b", "reports/inc-9.trace.json") in s3.objects
    table, item = ddb.puts[0]
    assert table == "inc" and item["incident_id"] == {"S": "inc-9"}
    assert item["root_cause"] == {"S": "disk_full"} and item["approved_by"] == {"S": "alice"}
    assert item["healthy_after"] == {"S": "true"}
