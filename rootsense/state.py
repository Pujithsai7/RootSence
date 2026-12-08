"""IncidentState and the Pydantic models that flow between graph nodes.

Design: the graph state is a TypedDict (so each node can return a *partial* update of just the keys it
owns), while every value is a validated Pydantic model. Two keys are append-only (`trace`, `llm_usage`)
and use an `operator.add` reducer, which is what makes the parallel fan-out safe: the three evidence
agents write to *different* keys and append to the shared lists without clobbering each other.
"""

from __future__ import annotations

import operator
from datetime import datetime
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field

# The root-cause taxonomy. Skills declare which of these they apply to (`applies_to`).
Category = Literal[
    "db_pool_exhaustion",
    "slow_dependency",
    "memory_leak",
    "bad_config_deploy",
    "disk_full",
    "cache_outage",
    "unknown",
]
Severity = Literal["low", "medium", "high", "critical"]


class Alert(BaseModel):
    alert_id: str
    name: str
    service: str
    metric: str
    threshold: float
    observed: float
    fired_at: datetime
    period_seconds: int = Field(gt=0, description="Alarm evaluation period; defines the incident window")
    description: str = ""


class Triage(BaseModel):
    service: str
    severity: Severity
    window_start: datetime
    window_end: datetime
    symptom: str


class LogSignature(BaseModel):
    signature: str  # message normalised (ids/numbers stripped)
    level: str
    logger: str
    count: int
    first_seen: datetime
    last_seen: datetime
    is_new: bool  # absent from the baseline window
    example: str


class LogEvidence(BaseModel):
    total_lines: int
    error_lines: int
    signatures: list[LogSignature]
    events: list[str] = Field(default_factory=list, description="Change events, e.g. deploys")
    summary: str = ""


class MetricAnomaly(BaseModel):
    metric: str
    baseline: float
    current: float
    change_pct: float
    zscore: float


class MetricEvidence(BaseModel):
    anomalies: list[MetricAnomaly]
    checked: list[str]


class PastIncident(BaseModel):
    doc_id: str
    title: str
    score: float
    snippet: str


class HistoryEvidence(BaseModel):
    query: str
    matches: list[PastIncident]


class RootCauseHypothesis(BaseModel):
    """Structured LLM output from the root-cause agent."""

    category: Category
    summary: str = Field(description="One or two sentences explaining the root cause")
    evidence: list[str] = Field(description="Specific observations that support the hypothesis")
    confidence: float = Field(ge=0.0, le=1.0)
    follow_up_query: str | None = Field(
        default=None, description="Keywords to search for if more evidence is needed, else null"
    )


class SkillChoice(BaseModel):
    """Structured LLM output from the skill selector."""

    skill_name: str = Field(description="Exact name of the chosen skill, or 'none'")
    reason: str


class SelectedSkill(BaseModel):
    name: str
    reason: str
    allowed_actions: list[str]
    body: str  # full SKILL.md body, loaded only for the chosen skill


class ProposedAction(BaseModel):
    name: str
    params: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""


class ActionPlanDraft(BaseModel):
    """Structured LLM output from the remediation agent."""

    actions: list[ProposedAction]
    risk: str
    rollback: str


class RemediationPlan(BaseModel):
    actions: list[ProposedAction]
    rejected: list[ProposedAction] = Field(
        default_factory=list, description="Proposed by the LLM but not allowlisted -> never executed"
    )
    risk: str
    rollback: str


class Approval(BaseModel):
    approved: bool
    approver: str = "unknown"
    comment: str = ""


class ActionResult(BaseModel):
    name: str
    ok: bool
    detail: str


class Execution(BaseModel):
    results: list[ActionResult]
    healthy_after: bool


class TraceEvent(BaseModel):
    ts: datetime
    node: str
    message: str
    duration_ms: float = 0.0


class LLMUsage(BaseModel):
    node: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0


def state_models() -> list[str]:
    """Names of the Pydantic models stored in IncidentState (for the checkpoint serde allowlist)."""
    return [n for n, v in globals().items() if isinstance(v, type) and issubclass(v, BaseModel) and v is not BaseModel]


class IncidentState(TypedDict, total=False):
    incident_id: str
    alert: Alert
    triage: Triage
    # evidence (written in parallel, each agent owns one key)
    log_evidence: LogEvidence
    metric_evidence: MetricEvidence
    history_evidence: HistoryEvidence
    # reasoning
    hypothesis: RootCauseHypothesis
    rca_iterations: int
    search_query: str | None  # follow-up query set by the refine step
    skill: SelectedSkill | None
    plan: RemediationPlan
    approval: Approval
    execution: Execution
    report_markdown: str
    # append-only audit trail
    trace: Annotated[list[TraceEvent], operator.add]
    llm_usage: Annotated[list[LLMUsage], operator.add]
