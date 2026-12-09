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
- CDK (Python): free-tier only. Service and copilot on Lambda, CloudWatch Logs/Metrics sources, DynamoDB
  checkpointer + incident history, S3 reports, SNS approval, budget alert, teardown instructions
  (first version used ECS Fargate + Bedrock; replaced to keep the idle cost at zero)
- Vector store cost comparison: OpenSearch Serverless vs S3 Vectors vs FAISS-on-S3

### Phase 5 — Polish
- GitHub Actions CI, mermaid architecture diagram, README with results, demo GIF

## Status

| Phase | State | Notes |
|---|---|---|
| 1 | Done | First real Ollama run (Windows) exposed a wrong skill choice, a Windows encoding crash and a misleading metric; fixed in PR #4. |
| 2 | Done | Hybrid retrieval (BM25 + Ollama embeddings, RRF, BM25 fallback), LangSmith tracing via env + local `reports/<id>.trace.json`, live token streaming in the CLI. BM25 vs hybrid is compared on the dev split in Phase 3. |
| 3 | Done (awaiting first real numbers) | 20 scenarios (8 dev / 12 test), single-call baseline, `make eval` harness (starts its own service, writes results.jsonl + summary.md). No numbers yet: the first real Ollama run fills the README table. |
| 4 | Done (tested on LocalStack, not on real AWS) | Moved from ECS Fargate + Bedrock to free-tier services: two Lambdas, DynamoDB (provisioned, within Always Free), S3, SNS, budget. Deployed and exercised end to end on LocalStack 4.14 with a scripted LLM; found and fixed a checkpoint serializer bug. **Not yet deployed to a real AWS account.** See `docs/AWS.md` for exactly what ran and the LocalStack gaps. |
| 5 | In review | GitHub Actions CI (lint, unit, e2e, cdk synth), architecture diagram, recorded demo run in `docs/demo/` (scripted LLM). No GIF: a text transcript is easier to review and diff. |

### Known limitations
- "Reranking" is Reciprocal Rank Fusion of BM25 and embedding ranks, not a cross-encoder: Ollama has no rerank API and a 6-doc corpus doesn't justify one. Revisit with the vector-store work in Phase 4.
- LLM self-reported confidence is not calibrated; Phase 3 will measure calibration against ground truth.
- Demo-service faults are simulated in-process (e.g. disk full raises `Errno 28` without filling a disk).
