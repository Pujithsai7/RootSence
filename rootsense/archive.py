"""Incident archive on AWS: the report and trace go to S3, and a one-row summary to a DynamoDB table, so past
incidents can be listed after the Lambda that handled them is gone."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from rootsense.config import Settings


def incident_record(state: dict, report_key: str) -> dict[str, Any]:
    """Flat summary row. Only strings and numbers-as-strings, so it maps straight to DynamoDB attributes."""
    hyp, skill, ex = state.get("hypothesis"), state.get("skill"), state.get("execution")
    approval = state.get("approval")
    return {
        "incident_id": state["incident_id"],
        "alert": state["alert"].name,
        "service": state["alert"].service,
        "root_cause": hyp.category if hyp else "",
        "confidence": f"{hyp.confidence:.2f}" if hyp else "",
        "skill": skill.name if skill else "",
        "approved_by": approval.approver if approval and approval.approved else "",
        "healthy_after": "" if ex is None else str(ex.healthy_after).lower(),
        "archived_at": datetime.now(UTC).isoformat(),
        "report_key": report_key,
    }


def archive_incident(settings: Settings, state: dict, trace: dict, s3: Any = None, ddb: Any = None) -> str:
    """Upload report + trace to S3 and put the summary row. Returns the report's S3 key."""
    if s3 is None or ddb is None:
        import boto3

        s3 = s3 or boto3.client("s3", region_name=settings.aws_region)
        ddb = ddb or boto3.client("dynamodb", region_name=settings.aws_region)
    iid = state["incident_id"]
    key = f"reports/{iid}.md"
    s3.put_object(
        Bucket=settings.reports_bucket, Key=key, Body=state["report_markdown"].encode(), ContentType="text/markdown"
    )
    s3.put_object(
        Bucket=settings.reports_bucket,
        Key=f"reports/{iid}.trace.json",
        Body=json.dumps(trace, indent=2).encode(),
        ContentType="application/json",
    )
    if settings.incidents_table:
        item = {k: {"S": v} for k, v in incident_record(state, key).items()}
        ddb.put_item(TableName=settings.incidents_table, Item=item)
    return key
