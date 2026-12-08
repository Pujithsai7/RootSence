# RootSense — Multi-Agent Incident Response Copilot

When a production alert fires, RootSense investigates it: agents gather evidence from logs, metrics and past
postmortems, form a root-cause hypothesis with a confidence score, pick a runbook skill, propose a fix from
that skill's allowlist only, and **wait for human approval** before executing anything.

> Status: **Phase 2** (local, Ollama). Accuracy numbers are not published yet: they come in Phase 3 from a
> held-out test split, compared against a single-LLM-call baseline. See [docs/PLAN.md](docs/PLAN.md).

## Graph

```mermaid
flowchart LR
  A[alert.json] --> T[triage]
  T --> L[log agent] & M[metrics agent] & H[history RAG]
  L & M & H --> R[root cause]
  R -- "confidence < 0.6 and passes < 2" --> F[refine query] --> L & M & H
  R --> S[skill selector] --> P[remediation + allowlist guard]
  P --> AP{{human approval<br/>interrupt}}
  AP -- approved --> X[executor + health check] --> RP[report]
  AP -- rejected --> RP
```

## Quick start

```bash
make install                       # venv + deps
ollama pull qwen2.5:7b             # local LLM (default provider)
ollama pull nomic-embed-text       # embeddings for history retrieval (optional; BM25 fallback)
make service                       # terminal 1: demo orders service on :8080
make scenario S=slow_dependency_with_deploy   # terminal 2: baseline traffic, red-herring deploy, fault, alert
make run                           # investigate var/alert.json, approve the plan, fault gets fixed
make test                          # unit tests (no LLM, no network)
make e2e                           # real service + scenarios + graph with a scripted LLM
```

Scenarios: `db_pool_exhaustion`, `slow_dependency_with_deploy`, `memory_leak`, `bad_config_deploy`, `disk_full`,
`cache_outage_with_disk_warning` (see `chaos/scenarios.yaml`). Reports are written to `reports/` with a
`<id>.trace.json` (per-node timings, token usage). The CLI streams the root-cause and remediation LLM output live
(`--no-stream` to hide). For LangSmith tracing, set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` (see `.env.example`).

## Key design decisions

| Decision | Why |
|---|---|
| Deterministic analysis, LLM for reasoning | Log signatures, metric anomalies (median/MAD z-score) and BM25 retrieval are plain Python: reproducible, testable, free. The LLM only summarises, diagnoses, selects and plans. Triage and metrics agents use no LLM at all. |
| TypedDict state with Pydantic values | Nodes return partial updates; parallel agents write separate keys; `trace` and `llm_usage` use an append reducer so the fan-out never clobbers. |
| Structured outputs everywhere | `structured_call()` wraps `with_structured_output(include_raw=True)`: validated objects, one retry on bad JSON, token usage captured for cost-per-incident. Category is a `Literal`, so the model cannot invent one. |
| Progressive disclosure for skills | The selector sees only names + descriptions; the full SKILL.md is loaded for the chosen skill. Prompt cost stays flat as skills grow. |
| "LLM proposes, code disposes" | Remediation output is filtered against the skill's allowlist and Pydantic param schemas (e.g. pool size 10–50). The executor re-checks approval and allowlist (defence in depth). |
| `interrupt()` + checkpointer for approval | The graph pauses with state persisted; resume with `Command(resume=...)`. MemorySaver locally, DynamoDB in Phase 4, so approval can come from Slack hours later. |
| Hybrid retrieval with RRF | BM25 catches exact error tokens (`Errno 28`), embeddings (`nomic-embed-text` via Ollama) catch paraphrases. Reciprocal Rank Fusion merges ranks without calibrating score scales. If the embedding model is missing, retrieval falls back to BM25 instead of failing the incident. |
| Source interfaces | Agents depend on `LogSource` / `MetricSource` / `HistorySource` protocols, so CloudWatch replaces local files without touching nodes. |
| Honest demo data | Faults log real library error text (`QueuePool limit ... reached`, `Errno 28`), never the ground-truth label (a test enforces it), plus noise and red herrings. |

## Layout

See [CLAUDE.md](CLAUDE.md).
