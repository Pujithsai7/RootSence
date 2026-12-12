"""Read-only Streamlit view of finished incident reports. No LLM, AWS or secrets.

Run: streamlit run dashboard/app.py
"""

from __future__ import annotations

import re
from pathlib import Path

import streamlit as st

INCIDENTS = Path(__file__).parent / "incidents"

# What a report does not record about itself (source: docs/AWS.md, "On a real AWS account").
RUNS = {
    "inc-76cb6eba": {
        "label": "DB pool exhaustion (Groq)",
        "model": "Groq openai/gpt-oss-120b",
        "where": "inside the copilot Lambda",
        "injected": "db_pool_exhaustion",
    },
    "inc-ab74ed7a": {
        "label": "Slow dependency + deploy (Ollama)",
        "model": "Ollama qwen2.5-coder:7b",
        "where": "on a laptop, with logs, metrics and state in AWS",
        "injected": "slow_dependency",
    },
}


def parse(md: str) -> dict:
    """Split a report written by rootsense/nodes/report.py into its sections and key fields."""
    head, *rest = re.split(r"^#{2,3} (.+)\n", md, flags=re.M)
    sections = {title: body.strip() for title, body in zip(rest[::2], rest[1::2], strict=True)}
    category, confidence, passes = re.search(
        r"\*\*(\w+)\*\* \(confidence ([\d.]+), (\d+) analysis", sections["Root cause"]
    ).groups()
    return {
        "alert": re.search(r"^# Incident \S+: (.+)$", head, re.M)[1],
        "facts": dict(re.findall(r"\*\*(.+?):\*\* (.+?)\s*$", head, re.M)),
        "category": category,
        "confidence": float(confidence),
        "passes": int(passes),
        "summary": sections["Root cause"].split("\n\n", 1)[1],
        "metrics": re.findall(r"^- (\w+): ([\d.]+) → ([\d.]+)", sections["Metric anomalies"], re.M),
        "healthy": "healthy afterwards: **yes**" in sections["Outcome"],
        "timeline": [
            {"time (UTC)": t, "step": node, "what happened": text, "seconds": int(ms) / 1000}
            for t, node, text, ms in re.findall(
                r"^- ([\d:]{8}) \*\*(\w+)\*\* (.+) \((\d+) ms\)$", sections["Timeline"], re.M
            )
        ],
        "sections": sections,
    }


def main() -> None:
    st.set_page_config(page_title="RootSense", page_icon=":material/troubleshoot:", layout="wide")
    st.title("RootSense")
    st.markdown(
        "Incident response copilot: it investigates an alert, proposes a fix, and waits for a human to approve it."
    )

    incident_id = st.segmented_control(
        "Recorded incident", list(RUNS), format_func=lambda i: RUNS[i]["label"], default=next(iter(RUNS)), required=True
    )
    run = RUNS[incident_id]
    md = (INCIDENTS / f"{incident_id}.md").read_text(encoding="utf-8")
    r = parse(md)
    sections = r["sections"]
    steps = {e["step"]: e for e in r["timeline"]}
    decision = steps["approval"]["what happened"].replace("approved", "Approved", 1)

    st.header(r["alert"])
    fired = r["facts"]["Fired at"][:16].replace("T", " ")
    st.caption(f"{incident_id} · {r['facts']['Service']} service · fired {fired} UTC")
    st.caption(f"Recorded run. Model: {run['model']}, {run['where']}.")

    cols = st.columns([3, 2, 3, 2])
    cols[0].metric("Root cause", r["category"], border=True)
    cols[1].metric("Model confidence", f"{r['confidence']:.0%}", border=True)
    cols[2].metric("Decision", decision, border=True)
    cols[3].metric("Health after the fix", "Healthy" if r["healthy"] else "Not healthy", border=True)

    left, right = st.columns(2)
    with left.container(border=True, height="stretch"):
        st.subheader("1. Root cause")
        if r["category"] == run["injected"]:
            st.success(f"Matches the fault we injected: `{run['injected']}`", icon=":material/check_circle:")
        else:
            st.warning(
                f"The model answered `{r['category']}`. The fault we injected was `{run['injected']}`.",
                icon=":material/warning:",
            )
        st.markdown(r["summary"])
        st.markdown("**Evidence**")
        st.markdown(sections["Evidence"])
    with right.container(border=True, height="stretch"):
        st.subheader("2. Metrics that moved")
        st.dataframe(
            [{"metric": m, "before": float(b), "during": float(d)} for m, b, d in r["metrics"]],
            hide_index=True,
        )
        st.markdown("**What the logs showed**")
        st.markdown(sections["Log summary"])
        st.caption(
            "The alert itself recorded 0 and severity low: the scenario runner cannot read metrics from a remote "
            "service yet. The values above come from CloudWatch."
        )

    left, right = st.columns(2)
    with left.container(border=True, height="stretch"):
        st.subheader("3. Proposed fix and approval")
        st.markdown(sections["Remediation"])
        st.info(
            f"{decision} at {steps['approval']['time (UTC)']} UTC. The fix could not run before this.",
            icon=":material/how_to_reg:",
        )
    with right.container(border=True, height="stretch"):
        st.subheader("4. Recovery")
        st.markdown(sections["Execution"])
        if r["healthy"]:
            st.success("The service's health check passed after the fix.", icon=":material/check_circle:")
        else:
            st.error("The service was still unhealthy after the fix.", icon=":material/error:")

    st.subheader("Time spent in each step")
    st.caption("Log, metric and history steps run in parallel. Waiting for approval is not counted.")
    st.bar_chart(
        [{"step": f"{i:02d} {e['step']}", "seconds": e["seconds"]} for i, e in enumerate(r["timeline"], 1)],
        x="step",
        y="seconds",
        x_label="",
        horizontal=True,
    )
    with st.expander("Timeline table"):
        st.dataframe(r["timeline"], hide_index=True)
    with st.expander("Full report"):
        st.markdown(md)
    st.download_button("Download report", md, file_name=f"{incident_id}.md", icon=":material/download:")

    st.divider()
    st.caption(
        "These are the two runs that finished on AWS, one scenario each: demonstrations, not accuracy numbers. "
        "Earlier attempts stopped on model errors, and the accuracy evaluation has no valid results yet."
    )


main()
