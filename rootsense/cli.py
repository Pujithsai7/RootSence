"""CLI: run the copilot on an alert file with interactive human approval.

python -m rootsense.cli run --alert var/alert.json [--approver alice] [--yes]
"""

from __future__ import annotations

import argparse
import getpass
import logging
import sys
import uuid
from pathlib import Path

from langgraph.types import Command

from rootsense.config import get_settings
from rootsense.deps import Deps
from rootsense.graph import build_graph
from rootsense.state import Alert


def _print_updates(chunk: dict) -> dict | None:
    """Print each node's trace line; return the interrupt payload if the graph paused."""
    for node, update in chunk.items():
        if node == "__interrupt__":
            return update[0].value
        for event in (update or {}).get("trace", []):
            print(f"  [{event.node:>14}] {event.message}  ({event.duration_ms:.0f} ms)")
    return None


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


def run(alert_path: Path, approver: str, auto_yes: bool) -> int:
    settings = get_settings()
    alert = Alert.model_validate_json(alert_path.read_text(encoding="utf-8"))
    incident_id = f"inc-{uuid.uuid4().hex[:8]}"
    graph = build_graph(Deps.from_settings(settings))
    config = {"configurable": {"thread_id": incident_id}}

    print(f"RootSense investigating {alert.name} on {alert.service} ({incident_id}) with {settings.llm_provider}")
    stream_input: dict | Command = {"incident_id": incident_id, "alert": alert}
    while True:
        payload = None
        for chunk in graph.stream(stream_input, config, stream_mode="updates"):
            payload = _print_updates(chunk) or payload
        if payload is None:
            break
        stream_input = Command(resume=_ask(payload, approver, auto_yes))

    state = graph.get_state(config).values
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    out = settings.reports_dir / f"{incident_id}.md"
    out.write_text(state["report_markdown"], encoding="utf-8")
    print(f"\nReport written to {out}")
    ex = state.get("execution")
    return 0 if ex is None or ex.healthy_after else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rootsense")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="investigate an alert")
    r.add_argument("--alert", type=Path, default=Path("var/alert.json"))
    r.add_argument("--approver", default=getpass.getuser())
    r.add_argument("--yes", action="store_true", help="auto-approve (demos only)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one INFO line per Ollama / health call is noise
    if not args.alert.exists():
        print(f"alert file {args.alert} not found — run `make scenario` first", file=sys.stderr)
        return 2
    return run(args.alert, args.approver, args.yes)


if __name__ == "__main__":
    sys.exit(main())
