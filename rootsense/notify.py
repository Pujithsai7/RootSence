"""Out-of-band approval: publish the plan to SNS (email, or Slack via AWS Chatbot). The approver later runs
`rootsense resume <incident_id> --approve`, which continues the graph from the DynamoDB checkpoint."""

from __future__ import annotations

from typing import Any


def format_approval(payload: dict) -> str:
    h = payload["hypothesis"]
    actions = "\n".join(f"  - {a['name']} {a['params'] or ''}: {a['rationale']}" for a in payload["actions"])
    iid = payload["incident_id"]
    return (
        f"RootSense needs approval for {iid}\n\n"
        f"Root cause: {h['category']} (confidence {h['confidence']:.2f})\n{h['summary']}\n\n"
        f"Skill: {payload['skill']}\nActions:\n{actions}\nRisk: {payload['risk']}\nRollback: {payload['rollback']}\n\n"
        f"Approve:  rootsense resume {iid} --approve --approver <you>\n"
        f"Reject:   rootsense resume {iid} --reject --approver <you>\n"
    )


def publish_approval(topic_arn: str, payload: dict, region: str, client: Any = None) -> None:
    if client is None:
        import boto3

        client = boto3.client("sns", region_name=region)
    client.publish(
        TopicArn=topic_arn,
        Subject=f"[RootSense] approval needed: {payload['incident_id']}"[:100],
        Message=format_approval(payload),
        MessageAttributes={"incident_id": {"DataType": "String", "StringValue": payload["incident_id"]}},
    )
