"""Shared fixtures. No test calls an LLM or the network: the LLM is a scripted fake injected via Deps."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rootsense.config import ROOT, Settings
from rootsense.deps import Deps
from rootsense.skills import load_skills
from rootsense.sources.history import LocalHistorySource
from rootsense.sources.local import LocalLogSource, LocalMetricSource
from rootsense.state import ActionPlanDraft, Alert, ProposedAction, RootCauseHypothesis, SkillChoice

FIRED_AT = datetime(2026, 1, 1, 12, 0, 30, tzinfo=UTC)
PERIOD = 30


class FakeLLM:
    """Mimics `llm.with_structured_output(schema, include_raw=True).invoke(messages)`.

    `responses` maps a schema class to an instance, or to a list (consumed in order), or a callable.
    """

    def __init__(self, responses: dict[type, Any]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, list]] = []

    def with_structured_output(self, schema: type, include_raw: bool = False) -> FakeLLM._Bound:
        return FakeLLM._Bound(self, schema)

    class _Bound:
        def __init__(self, parent: FakeLLM, schema: type) -> None:
            self.parent, self.schema = parent, schema

        def invoke(self, messages: list) -> dict:
            self.parent.calls.append((self.schema.__name__, messages))
            r = self.parent.responses.get(self.schema)
            if isinstance(r, list):
                r = r.pop(0)
            elif callable(r) and not isinstance(r, type):
                r = r(messages)
            if r is None:
                r = self.schema.model_validate({"summary": "fake summary"})
            raw = AIMessage(content="", usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120})
            return {"raw": raw, "parsed": r, "parsing_error": None}


class FakeRunner:
    def __init__(self, healthy_after: bool = True) -> None:
        self.ran: list[tuple[str, dict]] = []
        self._healthy = healthy_after

    def run(self, name: str, params: dict) -> tuple[bool, str]:
        self.ran.append((name, params))
        return True, "200 ok"

    def healthy(self) -> bool:
        return bool(self.ran) and self._healthy


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def make_incident_files(tmp: Path) -> None:
    """60 s of telemetry: 30 s healthy baseline, then 30 s of DB pool timeouts."""
    start = FIRED_AT - timedelta(seconds=2 * PERIOD)
    logs, metrics = [], []
    for i in range(2 * PERIOD):
        ts = (start + timedelta(seconds=i)).isoformat()
        broken = i >= PERIOD
        logs.append(
            {
                "ts": ts,
                "service": "orders",
                "level": "INFO",
                "logger": "uvicorn.access",
                "message": f"GET /orders/ord_a{i} 200 {12 + i % 5}ms",
            }
        )
        if i % 10 == 0:
            logs.append(
                {
                    "ts": ts,
                    "service": "orders",
                    "level": "WARNING",
                    "logger": "py.warnings",
                    "message": "DeprecationWarning: datetime.datetime.utcnow() is deprecated",
                }
            )
        if broken:
            logs.append(
                {
                    "ts": ts,
                    "service": "orders",
                    "level": "ERROR",
                    "logger": "orders.api",
                    "message": "sqlalchemy.exc.TimeoutError: QueuePool limit of size 10 overflow 5 reached, "
                    "connection timed out, timeout 30.00",
                }
            )
        metrics.append(
            {
                "ts": ts,
                "service": "orders",
                "rps": 20 + i % 3,
                "error_rate": 0.5 if broken else 0.0,
                "latency_p95_ms": 800 + i % 7 if broken else 80 + i % 7,
                "db_pool_in_use": 10 if broken else 2 + i % 2,
                "memory_rss_mb": 180 + i % 4,
            }
        )
    _write_jsonl(tmp / "logs" / "orders.jsonl", logs)
    _write_jsonl(tmp / "metrics" / "orders.jsonl", metrics)


@pytest.fixture
def alert() -> Alert:
    return Alert(
        alert_id="a1",
        name="OrdersHighErrorRate",
        service="orders",
        metric="error_rate",
        threshold=0.05,
        observed=0.5,
        fired_at=FIRED_AT,
        period_seconds=PERIOD,
        description="error_rate above 0.05",
    )


def good_responses(confidence: float = 0.9) -> dict:
    return {
        RootCauseHypothesis: RootCauseHypothesis(
            category="db_pool_exhaustion",
            summary="Pool exhausted by held connections.",
            evidence=["QueuePool limit reached x30", "db_pool_in_use 2->10"],
            confidence=confidence,
            follow_up_query="QueuePool connection",
        ),
        SkillChoice: SkillChoice(skill_name="db-pool-exhaustion", reason="pool timeouts"),
        ActionPlanDraft: ActionPlanDraft(
            actions=[ProposedAction(name="restart_service", rationale="release held connections")],
            risk="low",
            rollback="none",
        ),
    }


@pytest.fixture
def make_deps(tmp_path: Path) -> Callable[..., tuple[Deps, FakeLLM, FakeRunner]]:
    make_incident_files(tmp_path)

    def factory(responses: dict | None = None, runner: FakeRunner | None = None) -> tuple[Deps, FakeLLM, FakeRunner]:
        llm = FakeLLM(responses if responses is not None else good_responses())
        runner = runner or FakeRunner()
        deps = Deps(
            settings=Settings(_env_file=None, verify_attempts=2, verify_interval_s=0, reports_dir=tmp_path / "reports"),
            llm=llm,  # type: ignore[arg-type]
            logs=LocalLogSource(tmp_path / "logs"),
            metrics=LocalMetricSource(tmp_path / "metrics"),
            history=LocalHistorySource(ROOT / "data" / "postmortems"),
            skills=load_skills(ROOT / "skills"),
            actions=runner,
        )
        return deps, llm, runner

    return factory
