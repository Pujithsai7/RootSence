"""CLI: run the copilot on an alert file with interactive human approval.

python -m rootsense.cli run --alert var/alert.json [--approver alice] [--yes]
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
import uuid
from pathlib import Path

from langgraph.types import Command

from rootsense.checkpoint import make_checkpointer
from rootsense.config import get_settings
from rootsense.deps import Deps
from rootsense.graph import build_graph
from rootsense.notify import publish_approval
from rootsense.state import Alert


def _print_updates(chunk: dict) -> dict | None:
    """Print each node's trace line; return the interrupt payload if the graph paused."""
    for node, update in chunk.items():
        if node == "__interrupt__":
            return update[0].value
        for event in (update or {}).get("trace", []):
            print(f"  [{event.node:>14}] {event.message}  ({event.duration_ms:.0f} ms)")
    return None


STREAM_NODES = {"root_cause", "remediation"}  # the slow reasoning steps worth watching token by token


def _print_token(chunk, meta: dict) -> bool:
    """Live LLM output (the structured JSON as it is generated), so a 15 s RCA call isn't a silent pause."""
    if meta.get("langgraph_node") in STREAM_NODES and isinstance(chunk.content, str) and chunk.content:
        print(chunk.content, end="", flush=True)
        return True
    return False


def _ask(payload: dict, approver: str, auto_yes: bool) -> dict:
    hyp = payload["hypothesis"]
    print("\n=== APPROVAL REQUIRED ===")
    print(f"Root cause : {hyp['category']} (confidence {hyp['confidence']:.2f})")
    print(f"Summary    : {hyp['summary']}")
    print(f"Skill      : {payload['skill']}")
    for a in payload["actions"]:
        print(f"Action     : {a['name']} {a['params'] or ''} — {a['rationale']}")
    print(f"Risk       : {payload['risk']}\nRollback   : {payload['rollback']}")
    if auto_yes:
        print("Approve? [y/N] y  (--yes)")
        return {"approved": True, "approver": approver, "comment": "auto-approved via --yes"}
    answer = input("Approve? [y/N] ").strip().lower()
    comment = input("Comment (optional): ").strip() if answer else ""
    return {"approved": answer in ("y", "yes"), "approver": approver, "comment": comment}


def _drive(graph, config: dict, stream_input, approver: str, auto_yes: bool, stream_tokens: bool) -> dict | None:
    """Stream the graph to completion. Returns the final state, or None if the plan was sent out for approval."""
    settings = get_settings()
    while True:
        payload, mid_line = None, False
        modes = ["updates", "messages"] if stream_tokens else ["updates"]
        for mode, data in graph.stream(stream_input, config, stream_mode=modes):
            if mode == "messages":
                mid_line = _print_token(*data) or mid_line
                continue
            if mid_line:
                print()  # end the streamed-token line before the node summary
                mid_line = False
            payload = _print_updates(data) or payload
        if payload is None:
            return graph.get_state(config).values
        if settings.approval == "sns" and not auto_yes:
            publish_approval(settings.sns_topic_arn, payload, settings.aws_region)
            print(f"\nApproval request sent to SNS. Waiting for: rootsense resume {payload['incident_id']} --approve")
            return None
        stream_input = Command(resume=_ask(payload, approver, auto_yes))


def _finish(state: dict) -> int:
    settings, incident_id = get_settings(), state["incident_id"]
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    out = settings.reports_dir / f"{incident_id}.md"
    out.write_text(state["report_markdown"], encoding="utf-8")
    trace = {
        "incident_id": incident_id,
        "trace": [e.model_dump(mode="json") for e in state.get("trace", [])],
        "llm_usage": [u.model_dump() for u in state.get("llm_usage", [])],
    }
    (settings.reports_dir / f"{incident_id}.trace.json").write_text(json.dumps(trace, indent=2), encoding="utf-8")
    print(f"\nReport written to {out} (trace: {incident_id}.trace.json)")
    if settings.reports_bucket:
        from rootsense.archive import archive_incident

        key = archive_incident(settings, state, trace)
        print(f"Archived to s3://{settings.reports_bucket}/{key}")
    ex = state.get("execution")
    return 0 if ex is None or ex.healthy_after else 1


def _graph():
    settings = get_settings()
    if settings.approval == "sns" and settings.checkpointer == "memory":
        raise SystemExit("APPROVAL=sns needs CHECKPOINTER=dynamodb: an in-memory pause dies with this process")
    return build_graph(Deps.from_settings(settings), make_checkpointer(settings))


def new_incident_id() -> str:
    return f"inc-{uuid.uuid4().hex[:8]}"


def run(
    alert_path: Path,
    approver: str,
    auto_yes: bool,
    stream_tokens: bool = True,
    alert_json: str = "",
    incident_id: str = "",
) -> int:
    settings = get_settings()
    alert = Alert.model_validate_json(alert_json or alert_path.read_text(encoding="utf-8"))
    incident_id = incident_id or new_incident_id()
    graph = _graph()
    config = {"configurable": {"thread_id": incident_id}}
    print(f"RootSense investigating {alert.name} on {alert.service} ({incident_id}) with {settings.llm_provider}")
    state = _drive(graph, config, {"incident_id": incident_id, "alert": alert}, approver, auto_yes, stream_tokens)
    return 0 if state is None else _finish(state)


def resume(incident_id: str, approved: bool, approver: str, comment: str = "", stream_tokens: bool = False) -> int:
    """Continue a paused incident from the checkpointer (DynamoDB on AWS) with the approver's decision."""
    graph = _graph()
    config = {"configurable": {"thread_id": incident_id}}
    if graph.get_state(config).next != ("approval",):
        print(f"{incident_id} is not waiting for approval", file=sys.stderr)
        return 2
    decision = Command(resume={"approved": approved, "approver": approver, "comment": comment})
    state = _drive(graph, config, decision, approver, False, stream_tokens)
    return _finish(state)


def quiet_noisy_loggers() -> None:
    # one INFO line per HTTP call / per checkpoint chunk write is noise (and CloudWatch ingestion on Lambda)
    for name in ("httpx", "botocore", "langgraph_checkpoint_aws"):
        logging.getLogger(name).setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rootsense")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="investigate an alert")
    r.add_argument("--alert", type=Path, default=Path("var/alert.json"))
    r.add_argument("--approver", default=getpass.getuser())
    r.add_argument("--yes", action="store_true", help="auto-approve (demos only)")
    r.add_argument("--no-stream", action="store_true", help="hide live LLM tokens")
    r.add_argument("--alert-json", default="", help="alert as a JSON string instead of a file")
    rs = sub.add_parser("resume", help="approve or reject a paused incident")
    rs.add_argument("incident_id")
    decision = rs.add_mutually_exclusive_group(required=True)
    decision.add_argument("--approve", action="store_true")
    decision.add_argument("--reject", action="store_true")
    rs.add_argument("--approver", default=getpass.getuser())
    rs.add_argument("--comment", default="")
    args = parser.parse_args(argv)
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(name)s: %(message)s")
    quiet_noisy_loggers()
    if args.cmd == "resume":
        return resume(args.incident_id, args.approve, args.approver, args.comment)
    if not args.alert_json and not args.alert.exists():
        print(f"alert file {args.alert} not found — run `make scenario` first", file=sys.stderr)
        return 2
    return run(args.alert, args.approver, args.yes, stream_tokens=not args.no_stream, alert_json=args.alert_json)


if __name__ == "__main__":
    sys.exit(main())
