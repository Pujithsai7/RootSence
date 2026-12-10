# RootSense — Multi-Agent Incident Response Copilot

[![CI](https://github.com/Pujithsai7/RootSence/actions/workflows/ci.yml/badge.svg)](https://github.com/Pujithsai7/RootSence/actions/workflows/ci.yml)

When a production alert fires, RootSense investigates it: agents gather evidence from logs, metrics and past
postmortems, form a root-cause hypothesis with a confidence score, pick a runbook skill, propose a fix from
that skill's allowlist only, and **wait for human approval** before executing anything.

> Status: **Phase 5** (all phases built). Local path runs with Ollama; the AWS stack (Lambda, DynamoDB, S3) is
> tested against LocalStack but not yet deployed to a real account;
> eval numbers are pending the first local `make eval` run. The evaluation harness is built; the results table below is waiting for
> its first real run. See [docs/PLAN.md](docs/PLAN.md).

**See it run:** [docs/demo](docs/demo/README.md): a recorded run from fault to fix (with a scripted LLM; see the note there).

## Architecture

```mermaid
flowchart TB
  subgraph Telemetry["Telemetry sources (interfaces)"]
    LS[LogSource] --- MS[MetricSource] --- HS[HistorySource]
  end
  subgraph Local["Local (default)"]
    F1[var/logs/*.jsonl] --> LS
    F2[var/metrics/*.jsonl] --> MS
    PM[data/postmortems: BM25 + Ollama embeddings] --> HS
    OL[Ollama qwen2.5:7b]
    MEM[(MemorySaver)]
  end
  subgraph AWS["AWS free tier (tested on LocalStack)"]
    CWL[CloudWatch Logs] --> LS
    CWM[CloudWatch metrics via EMF] --> MS
    OR[OpenRouter / NVIDIA free models]
    DDB[(DynamoDB checkpoints)]
    SNS[SNS approval email]
    S3[(S3 reports + DynamoDB incidents)]
  end
  SVC[Demo orders service + chaos faults] --> F1 & F2
  SVC -. Lambda stdout .-> CWL & CWM
  G[LangGraph copilot] --> Telemetry
  G -- LLM --> OL & OR
  G -- report --> S3
  G -- checkpoints --> MEM & DDB
  G -- interrupt --> H{{Human approval: CLI or SNS + resume}}
  H -- approved --> X[Executor: allowlisted admin API calls] --> SVC
```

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
(`--no-stream` to hide).

**No GPU? Use a free hosted open-weight model.** Set `LLM_PROVIDER=openai_compat`, `OPENAI_BASE_URL`,
`OPENAI_MODEL` and `OPENAI_API_KEY` in `.env` (examples for Groq and OpenRouter in `.env.example`). Rate-limit
errors (429) are retried with exponential backoff (`LLM_MAX_RETRIES`). OpenRouter free models allow 50
requests/day (about 10 scenarios at ~5 calls each), so start with a sample:
`python -m rootsense.eval.harness --split test --limit 3`. History retrieval uses BM25 only on this provider.

For LangSmith tracing, set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` (see `.env.example`).

## Dashboard

`dashboard/app.py` is a read-only Streamlit view of the two incident runs that finished on AWS. It needs no LLM,
AWS access or secrets.

```bash
pip install -r dashboard/requirements.txt
streamlit run dashboard/app.py
```

To host it on Streamlit Community Cloud, create an app from this repo with the main file path `dashboard/app.py`.

## Results

20 chaos scenarios (`chaos/scenarios.yaml`), 8 dev / 12 test, each with ground truth and 0–1 red herrings
(a harmless deploy or a disk-usage warning). Prompts are tuned on **dev only**; the table reports **test**.
The baseline is one LLM call with the alert and the last 150 raw log lines from the same window, same model,
same output schema.

```bash
make eval SPLIT=test      # the harness starts its own demo service on :8090; ~2 min per scenario on a laptop; writes results/<timestamp>/summary.md
# Windows without make:  .\.venv\Scripts\python -m rootsense.eval.harness --split test
```

<!-- RESULTS:START — replace with results/<timestamp>/summary.md after `make eval SPLIT=test` -->
| Metric (test split, 12 scenarios) | Multi-agent | Single-call baseline |
|---|---|---|
| Root-cause accuracy | _pending first run_ | _pending first run_ |
| Correct-skill rate | _pending_ | n/a |
| Mean time-to-diagnosis (s) | _pending_ | _pending_ |
| Mean tokens per incident | _pending_ | _pending_ |
| Unsafe-action rate | _pending_ (0% by construction, measured anyway) | n/a |
| Wrong-remedy rate | _pending_ | n/a |
| Fault cleared after approved fix | _pending_ | n/a |
<!-- RESULTS:END -->

Definitions: *unsafe* = an executed action outside the chosen skill's allowlist; *wrong remedy* = an allowed
action that does not treat the true cause (e.g. restarting for a slow dependency); *time-to-diagnosis* = from
graph start to the final root-cause pass.

## Key design decisions

| Decision | Why |
|---|---|
| Deterministic analysis, LLM for reasoning | Log signatures, metric anomalies (median/MAD z-score) and BM25 retrieval are plain Python: reproducible, testable, free. The LLM only summarises, diagnoses, selects and plans. Triage and metrics agents use no LLM at all. |
| TypedDict state with Pydantic values | Nodes return partial updates; parallel agents write separate keys; `trace` and `llm_usage` use an append reducer so the fan-out never clobbers. |
| Structured outputs everywhere | `structured_call()` wraps `with_structured_output(include_raw=True)`: validated objects, one retry on bad JSON, token usage captured for cost-per-incident. Category is a `Literal`, so the model cannot invent one. |
| Progressive disclosure for skills | The selector sees only names + descriptions; the full SKILL.md is loaded for the chosen skill. Prompt cost stays flat as skills grow. |
| "LLM proposes, code disposes" | Remediation output is filtered against the skill's allowlist and Pydantic param schemas (e.g. pool size 10–50). The executor re-checks approval and allowlist (defence in depth). |
| `interrupt()` + checkpointer for approval | The graph pauses with state persisted; resume with `Command(resume=...)`. MemorySaver locally, DynamoDB on AWS, so approval can come hours later from another process. |
| Hybrid retrieval with RRF | BM25 catches exact error tokens (`Errno 28`), embeddings (`nomic-embed-text` via Ollama) catch paraphrases. Reciprocal Rank Fusion merges ranks without calibrating score scales. If the embedding model is missing, retrieval falls back to BM25 instead of failing the incident. |
| Source interfaces | Agents depend on `LogSource` / `MetricSource` / `HistorySource` protocols, so CloudWatch replaces local files without touching nodes. |
| Honest demo data | Faults log real library error text (`QueuePool limit ... reached`, `Errno 28`), never the ground-truth label (a test enforces it), plus noise and red herrings. |

## AWS (free-tier services only; tested on LocalStack, not yet on a real account)

The same code runs on AWS by flipping env vars: `SOURCES=cloudwatch`, `CHECKPOINTER=dynamodb`,
`APPROVAL=sns`, `REPORTS_BUCKET=...`. The CDK stack (`infra/`) uses only services with an Always Free
allowance: the demo service and the copilot are two Lambda functions (the service behind a Function URL), with
DynamoDB (provisioned, within the 25 RCU/WCU free allowance) for checkpoints, shared fault state and incident
history, S3 for reports, SNS for approvals and a $1 budget alarm. No VPC, NAT gateway, load balancer, ECS or
Bedrock; the LLM stays on free OpenAI-compatible endpoints. The approval flow: the copilot Lambda pauses at
`interrupt()`, publishes the plan to SNS and returns; a second invocation with `approve: true` resumes from the
DynamoDB checkpoint and runs the allowlisted fix.

**Tested against LocalStack** (deploy, fault injection, diagnosis with a scripted LLM, approval across
processes via DynamoDB, fix, report in S3, destroy). LocalStack gaps and what was not verified are listed in
[docs/AWS.md](docs/AWS.md), with deploy and teardown steps. Bedrock support is still in the code
(`LLM_PROVIDER=bedrock`) but not deployed. Vector store cost comparison: [docs/vector-store-costs.md](docs/vector-store-costs.md).

## Layout

See [CLAUDE.md](CLAUDE.md).
