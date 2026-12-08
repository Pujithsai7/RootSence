"""AWS Lambda entry point for the copilot. Same code path as the CLI; the event picks run or resume.

    {"action": "run", "alert": {...alert.json contents...}}
    {"action": "resume", "incident_id": "inc-1234abcd", "approve": true, "approver": "alice", "comment": ""}

A run investigates, publishes the plan to SNS, checkpoints to DynamoDB and returns. Nothing executes until a
resume with approve=true arrives (the executor re-checks the approval and the skill allowlist).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from rootsense import cli

logging.getLogger().setLevel(logging.INFO)
cli.quiet_noisy_loggers()


def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    action = event.get("action", "run")
    if action == "resume":
        approver = event.get("approver") or "unknown"
        iid = event["incident_id"]
        code = cli.resume(iid, bool(event.get("approve")), approver, event.get("comment", ""))
        return {"incident_id": iid, "exit_code": code}
    if action != "run":
        raise ValueError(f"unknown action {action!r}; use 'run' or 'resume'")
    iid = cli.new_incident_id()
    code = cli.run(Path(), "lambda", False, stream_tokens=False, alert_json=json.dumps(event["alert"]), incident_id=iid)
    return {"incident_id": iid, "exit_code": code}
