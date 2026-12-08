PY ?= .venv/bin/python
S ?= db_pool_exhaustion
ALERT ?= var/alert.json
SPLIT ?= test

.PHONY: install service scenario run eval test e2e lint fmt lambda

install:
	@command -v uv >/dev/null && (uv venv -p 3.11 .venv && uv pip install -p .venv -e ".[dev]") \
	  || (python3 -m venv .venv && .venv/bin/pip install -e ".[dev]")

lambda:  ## build the Lambda bundle for the CDK stack (infra/build/lambda); see docs/AWS.md
	$(PY) scripts/build_lambda.py

service:  ## run the demo orders service on :8080
	$(PY) -m uvicorn demo_service.app:app --port 8080 --log-level warning

scenario:  ## inject a fault, generate load, write var/alert.json  (make scenario S=<name>)
	$(PY) -m chaos.run_scenario $(S)

run:  ## run the copilot on the alert with interactive approval
	$(PY) -m rootsense.cli run --alert $(ALERT)

eval:  ## score copilot vs single-call baseline (make eval SPLIT=dev|test|all); needs Ollama, ~2 min/scenario
	$(PY) -m rootsense.eval.harness --split $(SPLIT)

test:
	$(PY) -m pytest

e2e:  ## real service + scenarios + full graph with a scripted LLM (~1 min)
	$(PY) -m pytest -m e2e

lint:
	$(PY) -m ruff check . && $(PY) -m ruff format --check .

fmt:
	$(PY) -m ruff check --fix . && $(PY) -m ruff format .
