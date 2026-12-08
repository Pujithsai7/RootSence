"""Run the real CLI with a SCRIPTED LLM, for demos/CI where Ollama isn't available.

Everything except the LLM is real: telemetry from the running demo service, log/metric analysis, retrieval,
the graph, the approval prompt, the admin-API fix and the health check. The LLM's answers are hardcoded here
for the slow-dependency scenario, so this shows the plumbing, NOT diagnostic quality (that is `make eval`).

    python scripts/demo_scripted.py --alert var/alert.json
    python scripts/demo_scripted.py resume <incident_id> --approve   # with CHECKPOINTER=dynamodb
"""

from __future__ import annotations

import sys

from langchain_core.messages import AIMessage

from rootsense import cli, deps
from rootsense.nodes.log_agent import LogSummary
from rootsense.state import ActionPlanDraft, ProposedAction, RootCauseHypothesis

ANSWERS = {
    LogSummary: LogSummary(
        summary="New httpx.ReadTimeout errors on POST /v1/charges to payments-api and slow-call warnings started "
        "in the window; a deploy of 2.7.4 also happened just before."
    ),
    RootCauseHypothesis: RootCauseHypothesis(
        category="slow_dependency",
        summary="payments-api is slow and timing out; the 2.7.4 deploy is a red herring (no config/code errors).",
        evidence=["NEW httpx.ReadTimeout on payments-api /v1/charges", "dependency_latency_ms up ~30x vs baseline"],
        confidence=0.9,
    ),
    ActionPlanDraft: ActionPlanDraft(
        actions=[
            ProposedAction(
                name="enable_circuit_breaker",
                params={"dependency": "payments-api"},
                rationale="fail fast and queue charges until payments-api recovers",
            )
        ],
        risk="medium: charges are captured asynchronously",
        rollback="disable the circuit breaker once payments-api latency is back to baseline",
    ),
}


class ScriptedLLM:
    def with_structured_output(self, schema, include_raw=False):
        return self._Bound(schema)

    class _Bound:
        def __init__(self, schema):
            self.schema = schema

        def invoke(self, messages):
            raw = AIMessage(content="", usage_metadata={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0})
            return {"raw": raw, "parsed": ANSWERS[self.schema], "parsing_error": None}


if __name__ == "__main__":
    deps.get_llm = lambda settings: ScriptedLLM()  # type: ignore[assignment]
    deps.get_embeddings = lambda settings: None  # BM25 only
    print("*** DEMO MODE: scripted LLM answers (Ollama not used) ***")
    args = sys.argv[1:]
    sys.exit(cli.main(args if args[:1] == ["resume"] else ["run", *args, "--no-stream"]))
