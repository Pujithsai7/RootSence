"""Scenario runner: reset -> baseline traffic -> red herrings -> inject fault -> fault traffic -> alert.json.

python -m chaos.run_scenario slow_dependency_with_deploy [--url ...] [--out var/alert.json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
import yaml

from chaos.loadgen import generate

log = logging.getLogger("chaos")
SCENARIOS = Path(__file__).with_name("scenarios.yaml")


def load_scenario(name: str, path: Path = SCENARIOS) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for s in data["scenarios"]:
        if s["name"] == name:
            return {**data["defaults"], **s}
    raise KeyError(f"unknown scenario {name}; choose from {[s['name'] for s in data['scenarios']]}")


def observed_value(metrics_file: Path, metric: str, since: datetime) -> float:
    """Peak value of the alert metric during the fault phase, read from the service's metric stream.

    Against a remote service (Lambda) there is no local metrics file: return 0.0 and let the caller warn.
    shortcut: read CloudWatch instead if the alert's `observed` value starts to matter to the diagnosis.
    """
    if not metrics_file.exists():
        return 0.0
    values = []
    for line in metrics_file.read_text(encoding="utf-8").splitlines():
        p = json.loads(line)
        if metric in p and datetime.fromisoformat(p["ts"]) >= since:
            values.append(p[metric])
    return max(values, default=0.0)


async def run(scenario: dict, url: str, out: Path, data_dir: Path) -> dict:
    # The copilot compares the alert window with the equally long period before it, so that period must be
    # covered by healthy baseline traffic from this scenario.
    if scenario["baseline_seconds"] < scenario["fault_seconds"] + 5:
        raise ValueError("baseline_seconds must be at least fault_seconds + 5")
    token = os.environ.get("ADMIN_TOKEN", "")  # the Lambda-hosted service requires it on /admin/*
    headers = {"x-admin-token": token} if token else {}
    async with httpx.AsyncClient(base_url=url, timeout=10, headers=headers) as admin:
        (await admin.delete("/admin/faults")).raise_for_status()
        log.info("baseline traffic for %ss", scenario["baseline_seconds"])
        await generate(url, scenario["rps"], scenario["baseline_seconds"])

        fault_start = datetime.now(UTC)
        for herring in scenario.get("red_herrings", []):
            if herring == "deploy":
                (await admin.post("/admin/deploy", json={"version": "2.7.4"})).raise_for_status()
            else:
                (await admin.post(f"/admin/faults/{herring}")).raise_for_status()
            await asyncio.sleep(1)
        log.info("injecting %s", scenario["fault"])
        (await admin.post(f"/admin/faults/{scenario['fault']}")).raise_for_status()
        await generate(url, scenario["rps"], scenario["fault_seconds"])
        await asyncio.sleep(1.2)  # let the last metric snapshot flush

    a = scenario["alert"]
    fired_at = datetime.now(UTC)
    metrics_file = data_dir / "metrics" / "orders.jsonl"
    observed = observed_value(metrics_file, a["metric"], fault_start)
    if not metrics_file.exists():
        log.warning("no local metrics file (remote service): alert.observed is 0.0, not a measured value")
    elif observed < a["threshold"]:
        log.warning(
            "%s peaked at %s, below threshold %s — alert would not have fired",
            a["metric"],
            observed,
            a["threshold"],
        )
    alert = {
        "alert_id": f"alrt-{uuid.uuid4().hex[:8]}",
        "name": a["name"],
        "service": "orders",
        "metric": a["metric"],
        "threshold": a["threshold"],
        "observed": observed,
        "fired_at": fired_at.isoformat(),
        "period_seconds": int((fired_at - fault_start).total_seconds()) + 1,
        "description": f"{a['metric']} above {a['threshold']} on orders",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(alert, indent=2), encoding="utf-8")
    return alert


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("scenario")
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--out", type=Path, default=Path("var/alert.json"))
    p.add_argument("--data-dir", type=Path, default=Path("var"))
    p.add_argument("--baseline-seconds", type=float)
    p.add_argument("--fault-seconds", type=float)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    scenario = load_scenario(args.scenario)
    if args.baseline_seconds:
        scenario["baseline_seconds"] = args.baseline_seconds
    if args.fault_seconds:
        scenario["fault_seconds"] = args.fault_seconds
    alert = asyncio.run(run(scenario, args.url, args.out, args.data_dir))
    print(json.dumps(alert, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
