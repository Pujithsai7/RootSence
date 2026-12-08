"""Report: a postmortem-style markdown summary rendered from state.

A template, not an LLM: every line is traceable to evidence, and it cannot hallucinate actions that did not
happen. The narrative parts (summary) already came from the structured RCA output."""

from __future__ import annotations

import time

from rootsense.nodes._common import trace
from rootsense.state import IncidentState


def _outcome(state: IncidentState) -> str:
    if not state.get("skill"):
        return "Escalated: no runbook skill fits this diagnosis. Human investigation required."
    if not state["plan"].actions:
        return "Escalated: no allowlisted action could be proposed."
    if not state["approval"].approved:
        return f"Plan rejected by {state['approval'].approver}. No actions executed."
    ex = state["execution"]
    return f"Actions executed. Service healthy afterwards: **{'yes' if ex.healthy_after else 'NO'}**."


def render(state: IncidentState) -> str:
    a, t, h = state["alert"], state["triage"], state["hypothesis"]
    lines = [
        f"# Incident {state['incident_id']}: {a.name}",
        "",
        f"- **Service:** {t.service}  ",
        f"- **Severity:** {t.severity}  ",
        f"- **Fired at:** {a.fired_at.isoformat()}  ",
        f"- **Symptom:** {t.symptom}",
        "",
        "## Root cause",
        f"**{h.category}** (confidence {h.confidence:.2f}, {state['rca_iterations']} analysis pass(es))",
        "",
        h.summary,
        "",
        "### Evidence",
        *[f"- {e}" for e in h.evidence],
        "",
    ]
    if le := state.get("log_evidence"):
        lines += ["### Log summary", le.summary or "_none_", ""]
        if le.events:
            lines += ["### Change events in window", *[f"- {e}" for e in le.events], ""]
    if me := state.get("metric_evidence"):
        lines += [
            "### Metric anomalies",
            *[f"- {m.metric}: {m.baseline} → {m.current} ({m.change_pct:+}%)" for m in me.anomalies],
            "",
        ]
    if skill := state.get("skill"):
        plan = state["plan"]
        lines += ["## Remediation", f"Skill: `{skill.name}` — {skill.reason}", ""]
        lines += [f"- `{x.name}` {x.params or ''} — {x.rationale}" for x in plan.actions]
        if plan.rejected:
            lines += ["", "Rejected (not allowlisted / invalid):", *[f"- `{x.name}`" for x in plan.rejected]]
        lines += ["", f"**Risk:** {plan.risk}", "", f"**Rollback:** {plan.rollback}", ""]
    if ex := state.get("execution"):
        lines += [
            "### Execution",
            *[f"- `{r.name}`: {'ok' if r.ok else 'FAILED'} ({r.detail})" for r in ex.results],
            "",
        ]
    usage = state.get("llm_usage", [])
    lines += [
        "## Outcome",
        _outcome(state),
        "",
        "## Timeline",
        *[
            f"- {e.ts.strftime('%H:%M:%S')} **{e.node}** {e.message} ({e.duration_ms:.0f} ms)"
            for e in state.get("trace", [])
        ],
        "",
        f"_LLM calls: {len(usage)}, tokens in/out: {sum(u.input_tokens for u in usage)}/"
        f"{sum(u.output_tokens for u in usage)}_",
    ]
    return "\n".join(lines) + "\n"


def report(state: IncidentState) -> dict:
    started = time.perf_counter()
    md = render(state)
    return {"report_markdown": md, "trace": trace("report", f"{len(md)} chars", started)}
