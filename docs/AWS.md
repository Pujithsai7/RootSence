# Running RootSense on AWS (free-tier services only)

> **Status: deployed to a real AWS account (us-east-1) in December 2026, and tested on LocalStack before that.**
> What was actually run is listed under [What has been tested](#what-has-been-tested).

## What gets created

| Resource | Purpose | Free-tier fit |
|---|---|---|
| Lambda `orders` + Function URL (256 MB) | demo service we break on purpose | Always Free: 1M requests and 400,000 GB-seconds a month |
| Lambda `copilot` (1 GB, 10 min timeout) | investigates an alert, then resumes on approval | same allowance; a run is seconds to a few minutes |
| DynamoDB `Checkpoints` (5 RCU / 5 WCU, TTL 7 days) | LangGraph checkpoints, so approval can come hours later | Always Free covers 25 RCU + 25 WCU provisioned |
| DynamoDB `ServiceState` (5 / 5) | the demo service's fault state, shared by every Lambda instance | (11 of the 25 used in total) |
| DynamoDB `Incidents` (1 / 1) | one summary row per finished incident (root cause, skill, approver, outcome, S3 key) | |
| S3 bucket (private, SSE-S3, objects expire after 30 days) | incident reports and traces | a few KB per incident |
| SNS topic (+ email subscription) | approval requests | Always Free: 1,000 email deliveries a month |
| Log groups `/rootsense/orders` and the copilot's (1-week retention) | logs plus EMF metrics | 5 GB ingestion free; 8 custom metrics (10 free) |
| AWS Budget (monthly, default $1; email when actual spend passes 1% and 50%, or forecast passes 100%) | cost guard rail | the first two budgets are free |

**Not used:** VPC, NAT gateway, load balancer, ECS, Bedrock, OpenSearch, Secrets Manager, KMS customer keys.
The LLM is the existing `openai_compat` provider (OpenRouter or NVIDIA free endpoints), so model calls are
not billed by AWS.

**What can still cost money:** `GetMetricData` is not in the free tier ($0.01 per 1,000 metrics requested;
one investigation requests 16). CDK bootstrap leaves an S3 bucket holding the ~40 MB zipped Lambda bundle (well inside 5 GB).
Accounts created after 15 July 2025 run on AWS credits rather than the old 12-month free tier; the
Always Free allowances above still apply. Check your own account's Free Tier page before deploying.

## Secrets

Nothing secret goes in the repo, the template or `cdk.out`. Two NoEcho CloudFormation parameters are passed
at deploy time:

- `LlmApiKey`: your OpenRouter or NVIDIA key.
- `AdminToken`: any random string of 16+ characters. The demo service's Function URL is public (the load
  generator runs on your machine), so its `/admin/*` routes require this value in an `x-admin-token` header.

Both end up as Lambda environment variables, visible to anyone with Lambda read access in your account.
That is acceptable for a personal account; use Secrets Manager (not free) for anything shared.

## Deploy (on your own machine)

Prerequisites: an AWS account, the AWS CLI signed in (`aws sts get-caller-identity` works), Node.js 20+,
Python 3.11+. Docker is **not** needed.

```bash
pip install -e ".[dev,aws,lambda,infra]"
npm install -g aws-cdk
python scripts/build_lambda.py            # Linux wheels into infra/build/lambda (~100 MB unzipped)

cd infra
cdk bootstrap                              # once per account/region
cdk deploy -c alertEmail=you@example.com \
  -c llmBaseUrl=https://openrouter.ai/api/v1 -c llmModel=google/gemma-4-26b-a4b-it:free \
  --parameters LlmApiKey=$OPENAI_API_KEY --parameters AdminToken=$ADMIN_TOKEN
```

For NVIDIA use `-c llmBaseUrl=https://integrate.api.nvidia.com/v1 -c llmModel=<model id>`. Confirm the two
emails AWS sends (SNS subscription, and budget notifications go to the same address). Note the outputs:
`OrdersUrl`, `CopilotFunction`, `ReportsBucket`, `IncidentsTable`.

## Run an investigation

```bash
# 1. Break the service and write the alert (runs the load generator from your machine)
ADMIN_TOKEN=... python -m chaos.run_scenario slow_dependency_with_deploy --url <OrdersUrl> --out var/alert.json

# 2. Start the copilot (async, so the CLI doesn't time out while the LLM thinks)
aws lambda invoke --function-name <CopilotFunction> --invocation-type Event \
  --cli-binary-format raw-in-base64-out \
  --payload "{\"action\":\"run\",\"alert\":$(cat var/alert.json)}" /dev/stdout

# 3. Read the approval email (or the log group), then approve or reject
aws lambda invoke --function-name <CopilotFunction> --invocation-type Event \
  --cli-binary-format raw-in-base64-out \
  --payload '{"action":"resume","incident_id":"inc-xxxxxxxx","approve":true,"approver":"you"}' /dev/stdout

# 4. The report
aws s3 cp s3://<ReportsBucket>/reports/inc-xxxxxxxx.md -
aws dynamodb scan --table-name <IncidentsTable>
```

Nothing executes on step 2: the graph pauses at `interrupt()` and the state is in DynamoDB. Step 3 runs the
executor, which re-checks the approval and the skill's allowlist before calling the service's admin API.

## Teardown (do this when you're done)

```bash
cd infra && cdk destroy
```

Every resource is `RemovalPolicy.DESTROY`, and the reports bucket empties itself first. What stays behind:

- the CDK bootstrap stack `CDKToolkit` and its assets bucket. Delete them with
  `aws cloudformation delete-stack --stack-name CDKToolkit` after emptying the `cdk-*-assets-*` bucket.
- the budget, if you deployed with `alertEmail`: it goes with the stack.

## What has been tested

On LocalStack 4.14 (community image, run in Docker, no AWS account), December 2026:

1. `cdk deploy` of this stack: every resource created.
2. `chaos.run_scenario slow_dependency_with_deploy` against the `orders` Function URL: the fault was
   injected through the token-protected admin API, `/health` turned `degraded`, logs reached CloudWatch Logs.
   A request without the token got 403.
3. The copilot, run on the host against LocalStack's CloudWatch Logs, DynamoDB, SNS and S3 with the
   **scripted LLM** (`scripts/demo_scripted.py`): it diagnosed, published the approval to SNS and stopped;
   a separate `resume --approve` process loaded the checkpoint from DynamoDB, called the admin API on the
   Lambda, saw `/health` back to `ok`, wrote the report to S3 and the summary row to DynamoDB.
4. The copilot **Lambda** itself, invoked with the alert: it loaded, read the logs and failed at the first
   LLM call (no internet or API key inside LocalStack), which shows packaging and wiring, not diagnosis.
5. `cdk destroy` with an object in the reports bucket: nothing left but the bootstrap bucket.

This run found one real bug, now fixed: the DynamoDB checkpointer was not using the project's restricted
serializer for reads and writes (`rootsense/checkpoint.py`).

LocalStack gaps, so these parts are **not** verified:

- LocalStack ignores a Lambda's custom log group, so for the test the copilot read `/aws/lambda/<fn>`.
- LocalStack does not turn EMF log lines into CloudWatch metrics, and rejects the `p95` statistic, so the
  metrics agent saw no data. On AWS, EMF metrics take about a minute to become queryable.
- A second `cdk deploy` (an in-place update) failed on LocalStack while replacing the function URL;
  destroy + deploy worked. Unverified whether this happens on AWS.
- Budgets is not in the LocalStack community image; the budget was not deployed there.
- No real LLM ran inside Lambda.

### On a real AWS account (December 2026)

1. `cdk bootstrap` and `cdk deploy` (88 s). In-place updates (`cdk deploy` again with new LLM settings) worked,
   so the LocalStack function-URL failure did not happen on AWS.
2. `slow_dependency_with_deploy` against the `orders` Function URL: fault injected, `/health` degraded.
   The copilot read CloudWatch Logs and EMF metrics (so the metrics agent does see data on AWS).
3. With a local Ollama model (`qwen2.5-coder:7b`, copilot on the laptop via `scripts/copilot_on_aws.ps1`, all
   data in AWS): right skill and action, root cause `unknown` at 0.50, about 19 minutes. Approved: executor
   ran `enable_circuit_breaker`, `/health` back to `ok`, report in S3, row in DynamoDB.
4. With Groq (`openai/gpt-oss-120b`) **inside the copilot Lambda**: `db_pool_exhaustion` scenario diagnosed as
   `db_pool_exhaustion` at 0.85, skill `db-pool-exhaustion`, action `restart_service`, approval published to
   SNS; about 6 s of LLM time. A second Lambda invocation with the approval ran the action, `/health` back to
   `ok`, report in S3, row in DynamoDB. One scenario each, so these are demonstrations, not accuracy numbers.

What this run found and fixed:

- Groq's server-side checks rejected tool-calling replies three ways (a lower-cased tool name, no tool call,
  and strict `json_schema` refusing the free-form `params` dict). `OPENAI_STRUCTURED_METHOD=auto` (CDK context
  `llmStructuredMethod=auto`) uses strict JSON where the schema allows it and tool calling otherwise, and
  malformed tool replies are retried once.
- `infra/cdk.json` set the budget to $10, not the documented $1.
- Async invocations of the copilot were retried twice by Lambda after a failure; set the function's async retry
  attempts to 0 (`aws lambda put-function-event-invoke-config --maximum-retry-attempts 0`) so a failed run
  doesn't repeat. Not yet in the CDK stack.

## Known gaps

- The scenario runner can't read the service's metrics when the service is remote, so `alert.observed` is
  0.0 and triage rates the severity low. Reading the value back from CloudWatch would fix it.
- Investigations are started by hand: no CloudWatch alarm -> EventBridge -> Lambda wiring yet.
- History retrieval uses BM25 only on Lambda (no embedding model); past incidents in the `Incidents` table
  are not fed back into retrieval yet.
- The demo service's shared state is last-write-wins: fine while load and remediation don't overlap.
