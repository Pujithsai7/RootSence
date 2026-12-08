# Running RootSense on AWS (Phase 4)

> **Untested against a real AWS account.** The CDK stack synthesizes, and the AWS code paths are unit-tested
> against fake boto3 clients. Nothing has been deployed. Expect to fix small issues on the first deploy.

## What gets created

| Resource | Purpose | Cost notes |
|---|---|---|
| VPC, 2 public subnets, **no NAT gateway** | networking | free (a NAT gateway would cost ~$32/month) |
| ECS cluster + Fargate service `orders` (0.25 vCPU, 512 MB) | demo service, always on | ~$9/month while running |
| Fargate task definition `copilot` (0.25 vCPU, 1 GB) | runs `rootsense run` / `resume` on demand | cents per run |
| Cloud Map `orders.rootsense.local` | copilot -> service admin API inside the VPC (no load balancer) | ~free |
| Log group `/rootsense/orders` (1-week retention) | logs plus EMF metrics from the service | small |
| DynamoDB table (on demand, TTL 7 days) | LangGraph checkpoints, so an approval can come later | ~free at this volume |
| SNS topic (+ email subscription) | approval requests | ~free |
| AWS Budget (monthly, email at 50% / 80% / 100% forecast) | cost guard rail | free (the first 2 budgets) |
| Bedrock | LLM calls | pay per token; the main variable cost |

## Prerequisites

- An AWS account you can afford to experiment in, AWS CLI credentials, Node.js (for the CDK CLI) and Docker.
- Bedrock model access enabled for the model you choose, in your region.
- `pip install -e ".[infra,aws,bedrock]"` and `npm i -g aws-cdk`.

## Deploy

```bash
cd infra
cdk synth -c alertEmail=you@example.com -c budgetUsd=10   # check the template first
cdk bootstrap                                              # once per account/region
cdk deploy -c alertEmail=you@example.com -c budgetUsd=10
```

Confirm the SNS subscription email. Note the stack outputs: `ClusterName`, `CopilotTaskDef`, `Subnets`,
`SecurityGroup`.

## Run an investigation

1. Break the service. It has no public endpoint, so run the scenario as a task, or temporarily open port 8080
   to your IP and run `python -m chaos.run_scenario <name> --url http://<task-public-ip>:8080`.
2. Start the copilot with the alert JSON:

```bash
aws ecs run-task --cluster <ClusterName> --launch-type FARGATE --task-definition <CopilotTaskDef> \
  --network-configuration "awsvpcConfiguration={subnets=[<subnet>],securityGroups=[<sg>],assignPublicIp=ENABLED}" \
  --overrides '{"containerOverrides":[{"name":"copilot","environment":[{"name":"BEDROCK_MODEL_ID","value":"<model-id>"}],
               "command":["python","-m","rootsense.cli","run","--no-stream","--alert-json","<alert JSON>"]}]}'
```

3. The task investigates, publishes the plan to SNS, saves state to DynamoDB, and exits.
4. To approve, run the same task with the command
   `["python","-m","rootsense.cli","resume","<incident_id>","--approve","--approver","<you>"]`.
   It must run inside the VPC, because the executor calls the service's admin API.

Slack: subscribe AWS Chatbot to the SNS topic (console setup, not in CDK, untested).

## Teardown (do this when you're done)

```bash
cd infra && cdk destroy
```

Every stateful resource has `RemovalPolicy.DESTROY`. Then check in the console that nothing is left:
- ECR assets repository `cdk-*-container-assets-*` (created by bootstrap; delete the images to stop storage charges)
- CloudWatch log groups for the copilot task
- the budget, if you want to keep it, stays harmless (budgets are free)

## Not done / known gaps

- No CloudWatch alarm -> EventBridge -> `run-task` wiring yet; investigations are started by hand.
- History retrieval on Bedrock uses BM25 only (no Bedrock embeddings model wired in yet).
- The IAM `bedrock:*` actions use `resources=["*"]`; scope them to the chosen model ARN.
