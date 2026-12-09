"""RootSense on AWS, free-tier services only: two Lambda functions, DynamoDB, S3, SNS, CloudWatch, a budget.

- `orders` Lambda + Function URL: the demo service we break on purpose. Logs and EMF metrics go to
  /rootsense/orders; fault state is one DynamoDB item, so every Lambda instance sees the same faults.
- `copilot` Lambda: investigates an alert, publishes the plan to SNS, checkpoints to DynamoDB, and stops.
  A second invocation with an approval resumes it; reports go to S3 and a summary row to DynamoDB.

Deliberately absent: VPC, NAT gateway, load balancer, ECS, Bedrock, OpenSearch, Secrets Manager. DynamoDB uses
provisioned capacity (11 of the 25 RCU/WCU the Always Free tier covers). Everything is RemovalPolicy.DESTROY,
so `cdk destroy` leaves nothing behind. Secrets come in as NoEcho CloudFormation parameters, never in the
template or the repo.
"""

from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from constructs import Construct

BUNDLE = Path(__file__).resolve().parent / "build" / "lambda"
RUNTIME = lambda_.Runtime.PYTHON_3_12  # keep in step with PYTHON_VERSION in scripts/build_lambda.py


class RootSenseStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        cid: str,
        alert_email: str,
        budget_usd: float,
        llm_base_url: str,
        llm_model: str,
        llm_structured_method: str = "function_calling",
        **kw,
    ) -> None:
        super().__init__(scope, cid, **kw)
        if not (BUNDLE / "rootsense").is_dir():
            raise SystemExit(f"{BUNDLE} is missing: run `python scripts/build_lambda.py` first")
        destroy = cdk.RemovalPolicy.DESTROY
        week = logs.RetentionDays.ONE_WEEK

        llm_key = cdk.CfnParameter(self, "LlmApiKey", type="String", no_echo=True, default="",
                                   description="API key for the OpenAI-compatible LLM endpoint")  # fmt: skip
        admin_token = cdk.CfnParameter(self, "AdminToken", type="String", no_echo=True, min_length=16,
                                       description="Shared secret for the demo service's /admin/* API")  # fmt: skip

        def table(name: str, pk: str, sk: str | None, capacity: int, **extra) -> ddb.Table:
            return ddb.Table(
                self,
                name,
                partition_key=ddb.Attribute(name=pk, type=ddb.AttributeType.STRING),
                sort_key=ddb.Attribute(name=sk, type=ddb.AttributeType.STRING) if sk else None,
                billing_mode=ddb.BillingMode.PROVISIONED,
                read_capacity=capacity,
                write_capacity=capacity,
                removal_policy=destroy,
                **extra,
            )

        # LangGraph checkpoints (schema from langgraph-checkpoint-aws), so an approval can come hours later.
        checkpoints = table("Checkpoints", "PK", "SK", 5, time_to_live_attribute="ttl")
        incidents = table("Incidents", "incident_id", None, 1)
        service_state = table("ServiceState", "service", None, 5)

        reports = s3.Bucket(
            self,
            "Reports",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            lifecycle_rules=[s3.LifecycleRule(expiration=cdk.Duration.days(30))],
            removal_policy=destroy,
            auto_delete_objects=True,
        )
        topic = sns.Topic(self, "Approvals", display_name="RootSense approvals")
        if alert_email:
            topic.add_subscription(subs.EmailSubscription(alert_email))

        code = lambda_.Code.from_asset(str(BUNDLE))

        # --- demo orders service ---
        orders_logs = logs.LogGroup(
            self, "OrdersLogs", log_group_name="/rootsense/orders", retention=week, removal_policy=destroy
        )
        orders = lambda_.Function(
            self,
            "Orders",
            runtime=RUNTIME,
            code=code,
            handler="demo_service.lambda_handler.handler",
            memory_size=256,
            timeout=cdk.Duration.seconds(15),
            log_group=orders_logs,
            environment={
                "DEMO_STDOUT": "1",
                "DEMO_PER_REQUEST_METRICS": "1",
                "DEMO_DATA_DIR": "/tmp/orders",
                "DEMO_STATE_TABLE": service_state.table_name,
                "ADMIN_TOKEN": admin_token.value_as_string,
            },
        )
        service_state.grant_read_write_data(orders)
        # Public URL: the load generator runs on your machine. /admin/* requires the AdminToken header.
        orders_url = orders.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        # --- copilot ---
        copilot = lambda_.Function(
            self,
            "Copilot",
            runtime=RUNTIME,
            code=code,
            handler="rootsense.lambda_handler.handler",
            memory_size=1024,
            timeout=cdk.Duration.minutes(10),  # free-tier LLM endpoints can be slow and rate-limited
            log_group=logs.LogGroup(self, "CopilotLogs", retention=week, removal_policy=destroy),
            environment={
                "LLM_PROVIDER": "openai_compat",
                "OPENAI_BASE_URL": llm_base_url,
                "OPENAI_MODEL": llm_model,
                "OPENAI_API_KEY": llm_key.value_as_string,
                "OPENAI_STRUCTURED_METHOD": llm_structured_method,
                "RETRIEVAL": "bm25",  # no embedding model on Lambda
                "SOURCES": "cloudwatch",
                "CW_LOG_GROUP": orders_logs.log_group_name,
                "CW_METRIC_NAMESPACE": "RootSense",
                "CHECKPOINTER": "dynamodb",
                "DYNAMODB_TABLE": checkpoints.table_name,
                "APPROVAL": "sns",
                "SNS_TOPIC_ARN": topic.topic_arn,
                "SERVICE_BASE_URL": orders_url.url,
                "ADMIN_TOKEN": admin_token.value_as_string,
                "REPORTS_BUCKET": reports.bucket_name,
                "INCIDENTS_TABLE": incidents.table_name,
                "REPORTS_DIR": "/tmp/reports",
            },
        )
        orders_logs.grant_read(copilot)
        checkpoints.grant_read_write_data(copilot)
        incidents.grant_write_data(copilot)
        reports.grant_put(copilot)
        topic.grant_publish(copilot)
        # GetMetricData has no resource-level permissions.
        copilot.add_to_role_policy(iam.PolicyStatement(actions=["cloudwatch:GetMetricData"], resources=["*"]))

        # --- budget alarm (account-wide monthly cost; the first two budgets are free) ---
        if alert_email:
            subscriber = budgets.CfnBudget.SubscriberProperty(subscription_type="EMAIL", address=alert_email)
            budgets.CfnBudget(
                self,
                "Budget",
                budget=budgets.CfnBudget.BudgetDataProperty(
                    budget_type="COST",
                    time_unit="MONTHLY",
                    budget_limit=budgets.CfnBudget.SpendProperty(amount=budget_usd, unit="USD"),
                ),
                notifications_with_subscribers=[
                    budgets.CfnBudget.NotificationWithSubscribersProperty(
                        notification=budgets.CfnBudget.NotificationProperty(
                            notification_type=kind,
                            comparison_operator="GREATER_THAN",
                            threshold=pct,
                        ),
                        subscribers=[subscriber],
                    )
                    for kind, pct in (("ACTUAL", 1), ("ACTUAL", 50), ("FORECASTED", 100))
                ],
            )

        for name, value in {
            "OrdersUrl": orders_url.url,
            "CopilotFunction": copilot.function_name,
            "ReportsBucket": reports.bucket_name,
            "IncidentsTable": incidents.table_name,
            "ApprovalTopic": topic.topic_arn,
        }.items():
            cdk.CfnOutput(self, name, value=value)
