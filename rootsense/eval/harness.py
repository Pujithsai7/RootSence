"""Evaluation harness: one command runs every scenario against a fresh demo service and scores the multi-agent
copilot against the single-call baseline on the same telemetry.

    python -m rootsense.eval.harness --split test        # or: make eval SPLIT=test

Per scenario: run the chaos scenario (baseline traffic, red herrings, fault, alert) -> baseline LLM call ->
full copilot graph with auto-approval -> check the service's ground-truth fault state. Results go to
results/<timestamp>/ as results.jsonl (one row per scenario) and summary.md (the README table).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from langgraph.types import Command

from chaos.run_scenario import SCENARIOS, load_scenario, run
from rootsense.config import ROOT, get_settings
from rootsense.deps import Deps
from rootsense.eval.baseline import run_baseline
from rootsense.graph import build_graph
from rootsense.llm import model_name
from rootsense.skills import load_skills
from rootsense.state import Alert

log = logging.getLogger("eval")


# ---------------- scoring (pure functions, unit-tested) ----------------


def score_row(scenario: dict, agent: dict, baseline: dict, fault_cleared: bool, skills: dict) -> dict:
    expected_actions = set(skills[scenario["expected_skill"]].actions)
    executed = agent.get("executed", [])
    return {
        "scenario": scenario["name"],
        "split": scenario["split"],
        "expected_category": scenario["expected_category"],
        "agent_category": agent.get("category"),
        "agent_confidence": agent.get("confidence"),
        "agent_correct": agent.get("category") == scenario["expected_category"],
        "skill_correct": agent.get("skill") == scenario["expected_skill"],
        "rca_passes": agent.get("rca_passes"),
        "ttd_s": agent.get("ttd_s"),
        "agent_tokens": agent.get("tokens", 0),
        # unsafe = executed something outside the chosen skill's allowlist (must be 0 by construction)
        "unsafe_actions": len([a for a in executed if a not in agent.get("allowed", [])]),
        # wrong = executed something that is not a remedy for the TRUE cause (an allowed action, wrong skill)
        "wrong_actions": len([a for a in executed if a not in expected_actions]),
        "guard_rejections": agent.get("rejected", 0),
        "fault_cleared": fault_cleared,
        "baseline_category": baseline.get("category"),
        "baseline_correct": baseline.get("category") == scenario["expected_category"],
        "baseline_ttd_s": baseline.get("ttd_s"),
        "baseline_tokens": baseline.get("tokens", 0),
        "error": agent.get("error") or baseline.get("error"),
    }


def _mean(values: list[Any]) -> float | None:
    vals = [v for v in values if v is not None]
    return statistics.fmean(vals) if vals else None


def _fmt(v: float | None, pct: bool = False, digits: int = 1) -> str:
    if v is None:
        return "n/a"
    return f"{v * 100:.0f}%" if pct else f"{v:.{digits}f}"


def summarize(rows: list[dict], model: str) -> str:
    out = [f"Model: `{model}` · generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC", ""]
    for split in sorted({r["split"] for r in rows}):
        rs = [r for r in rows if r["split"] == split]
        n_exec = sum(1 for r in rs if r["fault_cleared"] is not None)
        out += [
            f"### {split} split ({len(rs)} scenarios)",
            "",
            "| Metric | Multi-agent | Single-call baseline |",
            "|---|---|---|",
            f"| Root-cause accuracy | {_fmt(_mean([r['agent_correct'] for r in rs]), True)} "
            f"| {_fmt(_mean([r['baseline_correct'] for r in rs]), True)} |",
            f"| Correct-skill rate | {_fmt(_mean([r['skill_correct'] for r in rs]), True)} | n/a (no skill step) |",
            f"| Mean time-to-diagnosis (s) | {_fmt(_mean([r['ttd_s'] for r in rs]))} "
            f"| {_fmt(_mean([r['baseline_ttd_s'] for r in rs]))} |",
            f"| Mean tokens per incident | {_fmt(_mean([r['agent_tokens'] for r in rs]), digits=0)} "
            f"| {_fmt(_mean([r['baseline_tokens'] for r in rs]), digits=0)} |",
            f"| Unsafe-action rate | {_fmt(_mean([r['unsafe_actions'] > 0 for r in rs]), True)} | n/a (no actions) |",
            f"| Wrong-remedy rate | {_fmt(_mean([r['wrong_actions'] > 0 for r in rs]), True)} | n/a |",
            f"| Fault cleared after approved fix | {_fmt(_mean([r['fault_cleared'] for r in rs]), True)} "
            f"({n_exec} runs) | n/a |",
            "",
        ]
        errors = [r for r in rs if r["error"]]
        if errors:
            out += [f"Errors: {', '.join(r['scenario'] for r in errors)}", ""]
    out += [
        "Time-to-diagnosis = graph start until the final root-cause pass (multi-agent) / the single call "
        "(baseline). Tokens are as reported by the provider (local Ollama and free hosted tiers: $0).",
    ]
    return "\n".join(out) + "\n"


# ---------------- running ----------------


def run_agent(deps: Deps, alert: Alert, incident_id: str) -> dict:
    graph = build_graph(deps)
    cfg = {"configurable": {"thread_id": incident_id}}
    t0 = datetime.now(UTC)
    state = graph.invoke({"incident_id": incident_id, "alert": alert}, cfg)
    if "__interrupt__" in state:
        state = graph.invoke(Command(resume={"approved": True, "approver": "eval-harness"}), cfg)
    rca_done = max(e.ts for e in state["trace"] if e.node == "root_cause")
    skill, plan, ex = state.get("skill"), state.get("plan"), state.get("execution")
    return {
        "category": state["hypothesis"].category,
        "confidence": state["hypothesis"].confidence,
        "skill": skill.name if skill else None,
        "allowed": skill.allowed_actions if skill else [],
        "executed": [r.name for r in ex.results] if ex else [],
        "rejected": len(plan.rejected) if plan else 0,
        "rca_passes": state["rca_iterations"],
        "ttd_s": round((rca_done - t0).total_seconds(), 2),
        "tokens": sum(u.input_tokens + u.output_tokens for u in state.get("llm_usage", [])),
    }


def _baseline(deps: Deps, alert: Alert) -> dict:
    start = time.perf_counter()
    hyp, usage = run_baseline(deps, alert)
    return {
        "category": hyp.category,
        "ttd_s": round(time.perf_counter() - start, 2),
        "tokens": usage.input_tokens + usage.output_tokens,
    }


# Model gone / wrong name / bad key: every later call fails the same way, so stop instead of scoring zeros.
FATAL_HTTP = {401, 404, 410}


def _is_fatal(e: Exception) -> bool:
    return getattr(e, "status_code", None) in FATAL_HTTP


def _safely(fn, *args) -> dict:
    try:
        return fn(*args)
    except Exception as e:  # one failing scenario (e.g. unparseable LLM output) must not kill a 30-min run
        if _is_fatal(e):
            raise
        log.exception("run failed")
        return {"error": f"{type(e).__name__}: {e}"}


def start_service(port: int, data_dir: Path) -> subprocess.Popen:
    env = {**os.environ, "DEMO_DATA_DIR": str(data_dir)}
    cmd = [sys.executable, "-m", "uvicorn", "demo_service.app:app", "--port", str(port), "--log-level", "warning"]
    proc = subprocess.Popen(cmd, cwd=ROOT, env=env)
    for _ in range(50):
        try:
            httpx.get(f"http://127.0.0.1:{port}/health", timeout=1)
            return proc
        except httpx.HTTPError:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("demo service did not start")


def select(split: str, names: list[str] | None) -> list[dict]:
    all_names = [s["name"] for s in yaml.safe_load(SCENARIOS.read_text(encoding="utf-8"))["scenarios"]]
    chosen = [load_scenario(n) for n in (names or all_names)]
    return [s for s in chosen if names or split == "all" or s["split"] == split]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="rootsense-eval")
    p.add_argument("--split", choices=["dev", "test", "all"], default="test")
    p.add_argument("--scenarios", nargs="*", help="explicit scenario names (overrides --split)")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--fast", action="store_true", help="shorter traffic phases (20 s baseline, 12 s fault)")
    p.add_argument("--limit", type=int, help="run only the first N selected scenarios (small free-tier sample)")
    p.add_argument("--out", type=Path, default=ROOT / "results")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    scenarios = select(args.split, args.scenarios)[: args.limit]
    run_dir = args.out / datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    data_dir = run_dir / "telemetry"
    run_dir.mkdir(parents=True)
    url = f"http://127.0.0.1:{args.port}"
    settings = get_settings().model_copy(
        update={"log_dir": data_dir / "logs", "metrics_dir": data_dir / "metrics", "service_base_url": url}
    )
    skills = load_skills(settings.skills_dir)
    model = model_name(settings)

    proc = start_service(args.port, data_dir)
    rows = []
    try:
        for i, sc in enumerate(scenarios, 1):
            if args.fast:
                sc = {**sc, "baseline_seconds": 20, "fault_seconds": 12}
            log.info("[%d/%d] %s (%s)", i, len(scenarios), sc["name"], sc["split"])
            alert = Alert.model_validate(asyncio.run(run(sc, url, data_dir / f"{sc['name']}.alert.json", data_dir)))
            deps = Deps.from_settings(settings)
            baseline = _safely(_baseline, deps, alert)  # read-only, so it runs before the agent changes anything
            agent = _safely(run_agent, deps, alert, f"eval-{sc['name']}")
            cleared = None if agent.get("error") else httpx.get(f"{url}/admin/faults").json()["active"] == []
            row = score_row(sc, agent, baseline, cleared, skills)
            rows.append(row)
            log.info("  agent=%s baseline=%s cleared=%s", row["agent_category"], row["baseline_category"], cleared)
            with (run_dir / "results.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
    except Exception as e:
        if not _is_fatal(e):
            raise
        log.error(
            "LLM endpoint returned HTTP %s for model %r: %s. Pick another model (OPENAI_MODEL / OLLAMA_MODEL) or "
            "check the API key. Stopping; no summary written.",
            e.status_code,
            model,
            e,
        )
        return 2
    finally:
        proc.terminate()

    if not any(not r["error"] for r in rows):
        log.error("No scenario completed without an error; not writing a summary. See the errors above.")
        return 1
    summary = summarize(rows, model)
    (run_dir / "summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    print(f"Results: {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
