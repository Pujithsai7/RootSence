"""Checkpointer factory: MemorySaver locally, DynamoDB on AWS (so an approval can arrive hours later, from
another process)."""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from rootsense.config import Settings
from rootsense.state import state_models

# Explicit allowlist for checkpoint deserialisation: only our own state models may be revived from a checkpoint.
SERDE = JsonPlusSerializer(allowed_msgpack_modules=[("rootsense.state", n) for n in state_models()])


def make_checkpointer(settings: Settings) -> BaseCheckpointSaver:
    if settings.checkpointer == "memory":
        return InMemorySaver(serde=SERDE)
    # untested against real AWS: table schema (PK/SK strings, `ttl`) comes from infra/stack.py
    from langgraph_checkpoint_aws import DynamoDBSaver
    from langgraph_checkpoint_aws.checkpoint.dynamodb.serialization import CheckpointSerializer

    saver = DynamoDBSaver(table_name=settings.dynamodb_table, region_name=settings.aws_region, ttl_seconds=7 * 86400)
    saver.serde = SERDE
    saver.serializer = CheckpointSerializer(SERDE, False)  # the saver captures serde at init; re-wire ours
    return saver
