"""Phase 4 AWS code, with fake boto3 clients (no network, no AWS account)."""

import json
import sys
from datetime import UTC, datetime, timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from demo_service.telemetry import emf
from rootsense import cli
from rootsense.checkpoint import SERDE, make_checkpointer
from rootsense.config import ROOT, Settings
from rootsense.notify import format_approval, publish_approval
from rootsense.sources.cloudwatch import CloudWatchLogSource, CloudWatchMetricSource

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FakeLogs:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def filter_log_events(self, **kw):
        self.calls.append(kw)
        return self.pages[len(self.calls) - 1]


def test_cloudwatch_logs_paginates_and_skips_emf_and_other_services():
    line = {"ts": T0.isoformat(), "service": "orders", "level": "ERROR", "logger": "x", "message": "boom"}
    pages = [
        {"events": [{"message": json.dumps(line)}, {"message": '{"_aws": {}, "rps": 3}'}], "nextToken": "t"},
        {"events": [{"message": json.dumps({**line, "service": "other"})}, {"message": "not json"}]},
    ]
    client = FakeLogs(pages)
    out = CloudWatchLogSource("/rootsense/orders", client=client).query("orders", T0, T0 + timedelta(minutes=1))
    assert out == [line]
    assert client.calls[0]["startTime"] == int(T0.timestamp() * 1000) and client.calls[1]["nextToken"] == "t"


class FakeCW:
    def get_metric_data(self, **kw):
        self.kw = kw
        return {
            "MetricDataResults": [
                {"Label": "error_rate", "Timestamps": [T0 + timedelta(seconds=5), T0], "Values": [0.5, 0.0]},
                {"Label": "rps", "Timestamps": [T0], "Values": [20.0]},
            ]
        }


def test_cloudwatch_metrics_pivot_to_points():
    cw = FakeCW()
    pts = CloudWatchMetricSource("RootSense", client=cw).query("orders", T0, T0 + timedelta(minutes=1))
    assert pts == [
        {"ts": T0.isoformat(), "service": "orders", "error_rate": 0.0, "rps": 20.0},
        {"ts": (T0 + timedelta(seconds=5)).isoformat(), "service": "orders", "error_rate": 0.5},
    ]
    dims = cw.kw["MetricDataQueries"][0]["MetricStat"]["Metric"]["Dimensions"]
    assert dims == [{"Name": "Service", "Value": "orders"}]


def test_emf_line_matches_what_the_metric_source_queries():
    doc = json.loads(emf({"ts": T0.isoformat(), "service": "orders", "error_rate": 0.1, "rps": 4}))
    cwm = doc["_aws"]["CloudWatchMetrics"][0]
    assert cwm["Namespace"] == "RootSense" and cwm["Dimensions"] == [["Service"]]
    assert {m["Name"] for m in cwm["Metrics"]} == {"error_rate", "rps"} and doc["Service"] == "orders"
    assert all(m["StorageResolution"] == 1 for m in cwm["Metrics"])


def _payload():
    return {
        "incident_id": "inc-1",
        "hypothesis": {"category": "disk_full", "confidence": 0.9, "summary": "disk"},
        "skill": "disk-full",
        "actions": [{"name": "cleanup_disk", "params": {}, "rationale": "free space"}],
        "risk": "low",
        "rollback": "none",
    }


def test_sns_message_has_resume_commands():
    class FakeSNS:
        def publish(self, **kw):
            self.kw = kw

    sns = FakeSNS()
    publish_approval("arn:aws:sns:us-east-1:1:t", _payload(), "us-east-1", client=sns)
    assert "rootsense resume inc-1 --approve" in sns.kw["Message"] and "inc-1" in sns.kw["Subject"]
    assert "cleanup_disk" in format_approval(_payload())


def test_memory_checkpointer_is_default():
    assert isinstance(make_checkpointer(Settings(_env_file=None)), InMemorySaver)


def test_dynamodb_checkpointer_uses_our_serde():
    pytest.importorskip("langgraph_checkpoint_aws")
    saver = make_checkpointer(Settings(_env_file=None, checkpointer="dynamodb", dynamodb_table="t"))
    assert saver.serde is SERDE and saver.table_name == "t"


def test_sns_approval_then_resume_across_invocations(make_deps, alert, tmp_path, monkeypatch, capsys):
    """run() pauses and publishes; a later resume() continues from the shared checkpointer and executes."""
    deps, _, runner = make_deps()
    settings = deps.settings.model_copy(update={"approval": "sns", "checkpointer": "dynamodb"})
    saver = InMemorySaver(serde=SERDE)  # stands in for DynamoDB: shared between the two calls
    sent = []
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli.Deps, "from_settings", classmethod(lambda cls, s: deps))
    monkeypatch.setattr(cli, "make_checkpointer", lambda s: saver)
    monkeypatch.setattr(cli, "publish_approval", lambda topic, payload, region: sent.append(payload))
    path = tmp_path / "alert.json"
    path.write_text(alert.model_dump_json())

    assert cli.run(path, "ops", auto_yes=False, stream_tokens=False) == 0
    assert len(sent) == 1 and runner.ran == []  # paused, nothing executed
    assert cli.resume(sent[0]["incident_id"], approved=True, approver="alice") == 0
    assert runner.ran == [("restart_service", {})]
    assert cli.resume(sent[0]["incident_id"], approved=True, approver="alice") == 2  # already finished


def test_sns_with_memory_checkpointer_is_refused(monkeypatch):
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(_env_file=None, approval="sns"))
    with pytest.raises(SystemExit, match="CHECKPOINTER=dynamodb"):
        cli._graph()


def test_cdk_stack_synthesizes():
    pytest.importorskip("aws_cdk")
    from aws_cdk import App
    from aws_cdk.assertions import Match, Template

    sys.path.insert(0, str(ROOT / "infra"))
    from rootsense_stack import RootSenseStack

    t = Template.from_stack(RootSenseStack(App(), "Test", alert_email="a@example.com", budget_usd=10))
    t.resource_count_is("AWS::EC2::NatGateway", 0)
    t.resource_count_is("AWS::ElasticLoadBalancingV2::LoadBalancer", 0)
    t.resource_count_is("AWS::Budgets::Budget", 1)
    t.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "KeySchema": [{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
            "BillingMode": "PAY_PER_REQUEST",
        },
    )
    t.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [Match.object_like({"Action": Match.array_with(["bedrock:InvokeModel"])})]
                )
            }
        },
    )
    t.has_resource("AWS::DynamoDB::Table", {"DeletionPolicy": "Delete"})
