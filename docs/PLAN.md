# RootSense — Plan

## Phases

### Phase 1 — Local end-to-end copilot
- Repo scaffold, CLAUDE.md, Makefile, `.env.example`
- Demo `orders` FastAPI service writing JSON logs + metrics to files; admin endpoints to inject/clear faults
  and simulate deploys; realistic error text, noise logs, red herrings
- Local log / metric sources behind interfaces
- All graph nodes: triage, log/metrics/history fan-out, root cause, refinement loop, skill selector,
  remediation, human approval (`interrupt()`), executor + health verification, report
- 6 skills: db pool exhaustion, slow downstream dependency, memory leak, bad config deploy, disk full,
  cache outage
- Simple keyword (BM25) RAG over 6 sample postmortems
- CLI with interactive approval; `MemorySaver` checkpointer
- Unit tests with a fake LLM; runs fully local with Ollama

### Phase 2 — Retrieval and observability
- Embedding retrieval + reranking for history RAG (compare against BM25 on the dev split)
- LangSmith or OpenTelemetry tracing
- Streaming CLI output

### Phase 3 — Evaluation
- `chaos/scenarios.yaml` grown to ~20 scenarios with ground truth, split dev / test
- Metrics: root-cause accuracy, correct-skill rate, mean time-to-diagnosis, tokens / cost per incident,
  unsafe-action rate (must be 0)
- Baseline: a single LLM call with raw logs. Results table in README, reported honestly

### Phase 4 — AWS
- CDK (Python): service on ECS Fargate, CloudWatch Logs/Metrics sources, Bedrock, DynamoDB checkpointer,
  Slack/SNS approval, budget alert, teardown instructions
- Vector store cost comparison: OpenSearch Serverless vs S3 Vectors vs FAISS-on-S3

### Phase 5 — Polish
- GitHub Actions CI, mermaid architecture diagram, README with results, demo GIF

## Status

| Phase | State | Notes |
|---|---|---|
| 1 | In review | Built and unit-tested. The end-to-end flow (service → fault → copilot → approve → fault cleared) is verified with a scripted fake LLM; a real Ollama run must be done on a machine with Ollama. |
| 2 | Not started | |
| 3 | Not started | 6 scenarios exist (one per skill, two with red herrings); no accuracy numbers yet. |
| 4 | Not started | |
| 5 | Not started | |

### Known limitations (Phase 1)
- History retrieval is BM25 keyword search — fine for 6 documents, will be compared against embeddings in Phase 2.
- LLM self-reported confidence is not calibrated; Phase 3 will measure calibration against ground truth.
- Demo-service faults are simulated in-process (e.g. disk full raises `Errno 28` without filling a disk).
