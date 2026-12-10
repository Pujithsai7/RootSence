# CLAUDE.md — RootSense

RootSense is a **multi-agent incident response copilot**. When a production alert fires, agents gather
evidence (logs, metrics, past postmortems), form a root-cause hypothesis with a confidence score, pick a
runbook skill, propose a fix **from that skill's allowlist only**, and **wait for human approval** before
anything is executed.

It is a portfolio project. Engineering quality, clean architecture and **honest, measured results** matter
more than feature count. Never inflate or invent numbers in docs or the README.

See `docs/PLAN.md` for phases and current status.

## Stack

- Python 3.11+, LangGraph (orchestration), langchain-core, Pydantic v2, pydantic-settings
- LLM provider switch via `LLM_PROVIDER`: `ollama` (default, `qwen2.5:7b`), `openai_compat` (Groq/OpenRouter free tiers) or `bedrock` (in code, not deployed)
- FastAPI demo `orders` service that we break on purpose (`demo_service/`)
- pytest, ruff; GitHub Actions; AWS CDK (Python): free-tier only (Lambda, DynamoDB, S3, SNS), see `docs/AWS.md`

## Layout

```
rootsense/            the copilot package
  config.py           Settings (env / .env)
  llm.py              get_llm() provider switch + structured_call() (usage tracking)
  state.py            IncidentState + all Pydantic models passed between nodes
  graph.py            build_graph(deps) — wiring only, no logic
  deps.py             Deps container (sources, llm, skills, action runner) injected into nodes
  cli.py              `python -m rootsense.cli run` with interactive approval
  nodes/              one module per graph node; each returns a PARTIAL state update
  sources/            data interfaces (LogSource, MetricSource, HistorySource) + local impls
  analysis/           deterministic analysis: log signatures, metric anomalies, BM25
  skills.py           SKILL.md loader / registry (progressive disclosure)
  actions.py          action registry (allowlisted actions -> admin endpoints) + runner
  archive.py          S3 report + DynamoDB incident row (AWS only)
  lambda_handler.py   copilot Lambda entry point (run / resume)
skills/<name>/SKILL.md   runbook skills (YAML frontmatter + body)
data/postmortems/        past incident write-ups for the history RAG agent
demo_service/            FastAPI orders service, fault injection, JSON logs + metrics to files
chaos/                   scenarios.yaml, load generator, scenario runner (writes var/alert.json)
dashboard/                read-only Streamlit view of recorded incident reports (own requirements.txt)
tests/                   unit tests — never call an LLM or the network
```

## Engineering rules (non-negotiable)

1. **Deterministic tools for data, LLM for reasoning.** Parsing, counting, anomaly detection and retrieval
   are plain Python. The LLM summarises, hypothesises, selects and plans.
2. **Structured outputs only.** Every LLM call goes through `llm.structured_call()` with a Pydantic schema.
3. **Every node returns a partial state update** (a dict of only the keys it owns). Nodes never mutate state.
4. **Agents never touch cloud SDKs or files directly** — they use source interfaces (`LogSource`,
   `MetricSource`, `HistorySource`). Local impls now, CloudWatch impls in Phase 4. No `boto3` in `nodes/`.
5. **No action ever executes without approval.** The remediation plan is filtered against the chosen
   skill's `actions` allowlist, and the executor re-checks both the allowlist and the approval.
6. **Never put ground-truth category names in demo-service logs.** Logs must look like real library errors.
   Include noise and red herrings.
7. **Tests never call an LLM or the network.** Inject a fake LLM through `Deps`; use fixture files.
8. Type hints everywhere, small functions, `logging` module (no prints outside the CLI), config via env.
9. **Evaluation honesty**: tune prompts on the `dev` split only; report `test` split numbers; compare against
   the single-call baseline even if it wins.

## Commands

```
make install     # create venv + install (uses uv if present)
make service     # run demo orders service on :8080
make scenario S=slow_dependency_with_deploy   # inject fault, generate load, write var/alert.json
make run         # run the copilot on var/alert.json (interactive approval)
make test        # pytest
make lint        # ruff check + format check
make eval SPLIT=test   # copilot vs single-call baseline over chaos scenarios -> results/<ts>/summary.md
make e2e         # real service + scenarios + graph with a scripted LLM
make lambda      # build infra/build/lambda for `cdk deploy` (docs/AWS.md)
```

## Conventions

- New skill: add `skills/<name>/SKILL.md`; every action it lists must exist in `rootsense/actions.py`
  (a test enforces this).
- New fault: add to `demo_service/faults.py` with realistic log text, add a scenario in `chaos/scenarios.yaml`.
- Keep `docs/PLAN.md` Status section up to date at the end of each phase.
