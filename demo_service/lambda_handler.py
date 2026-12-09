"""AWS Lambda entry point for the demo orders service (behind a Lambda Function URL).

Differences from running under uvicorn, all switched on by environment variables the CDK stack sets:
- DEMO_STATE_TABLE: fault state lives in one DynamoDB item, because concurrent Lambda instances don't share
  memory. Without it, a fault injected on one instance would be invisible to the others.
- DEMO_PER_REQUEST_METRICS=1: one EMF snapshot per request (Lambda freezes between requests, so the 1 s
  background flush loop can't run). CloudWatch aggregates across instances.
- DEMO_STDOUT=1: logs and EMF go to stdout, which Lambda ships to the CloudWatch log group.
"""

from __future__ import annotations

import dataclasses
import json
import os
from typing import Any

from mangum import Mangum

from demo_service import app as service
from demo_service.faults import ServiceState
from demo_service.telemetry import emit

KEY = {"service": {"S": "orders"}}


class DynamoStateStore:
    def __init__(self, table: str, client: Any = None) -> None:
        if client is None:
            import boto3

            client = boto3.client("dynamodb")
        self.table, self.client = table, client

    def load(self) -> ServiceState:
        item = self.client.get_item(TableName=self.table, Key=KEY, ConsistentRead=True).get("Item")
        if not item:
            return ServiceState()
        fields = json.loads(item["state"]["S"])
        fields["in_flight_db"] = 0  # per-process counter, never shared
        return ServiceState(**fields)

    def save(self, state: ServiceState) -> None:
        item = {**KEY, "state": {"S": json.dumps(dataclasses.asdict(state))}}
        self.client.put_item(TableName=self.table, Item=item)


if table := os.environ.get("DEMO_STATE_TABLE"):
    service.store = DynamoStateStore(table)
emit("INFO", "orders.lifecycle", f"orders service starting version={service.state.version}")

handler = Mangum(service.app, lifespan="off")
