"""RootSense on AWS: demo service on ECS Fargate, copilot as an on-demand ECS task, Bedrock, DynamoDB checkpoints,
SNS approvals, and a monthly budget alarm.

Cost choices (portfolio account): public subnets with no NAT gateway (~$32/month saved), no load balancer
(the copilot reaches the service via Cloud Map DNS inside the VPC), 0.25 vCPU tasks, on-demand DynamoDB,
1-week log retention, and every stateful resource set to DESTROY so `cdk destroy` leaves nothing behind.
"""

from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_iam as iam
from aws_cdk import aws_logs as logs
from aws_cdk import aws_servicediscovery as sd
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from constructs import Construct

REPO_ROOT = str(Path(__file__).resolve().parent.parent)
NAMESPACE = "rootsense.local"


class RootSenseStack(cdk.Stack):
    def __init__(self, scope: Construct, cid: str, alert_email: str, budget_usd: float, **kw) -> None:
        super().__init__(scope, cid, **kw)
        destroy = cdk.RemovalPolicy.DESTROY

        vpc = ec2.Vpc(
            self,
            "Vpc",
            max_azs=2,
            nat_gateways=0,
            subnet_configuration=[ec2.SubnetConfiguration(name="public", subnet_type=ec2.SubnetType.PUBLIC)],
        )
        cluster = ecs.Cluster(
            self,
            "Cluster",
            vpc=vpc,
            default_cloud_map_namespace=ecs.CloudMapNamespaceOptions(
                name=NAMESPACE, type=sd.NamespaceType.DNS_PRIVATE, vpc=vpc
            ),
        )
        sg = ec2.SecurityGroup(self, "TasksSg", vpc=vpc, description="RootSense tasks")
        sg.add_ingress_rule(sg, ec2.Port.tcp(8080), "copilot -> orders admin API, inside the VPC only")

        log_group = logs.LogGroup(
            self,
            "OrdersLogs",
            log_group_name="/rootsense/orders",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=destroy,
        )
        table = ddb.Table(
            self,
            "Checkpoints",
            partition_key=ddb.Attribute(name="PK", type=ddb.AttributeType.STRING),
            sort_key=ddb.Attribute(name="SK", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            removal_policy=destroy,
        )
        topic = sns.Topic(self, "Approvals", display_name="RootSense approvals")
        if alert_email:
            topic.add_subscription(subs.EmailSubscription(alert_email))

        image = ecs.ContainerImage.from_asset(REPO_ROOT)

        # --- demo orders service (always on) ---
        svc_task = ecs.FargateTaskDefinition(self, "OrdersTask", cpu=256, memory_limit_mib=512)
        svc_task.add_container(
            "orders",
            image=image,
            port_mappings=[ecs.PortMapping(container_port=8080)],
            environment={"DEMO_STDOUT": "1"},
            logging=ecs.LogDrivers.aws_logs(stream_prefix="orders", log_group=log_group),
        )
        ecs.FargateService(
            self,
            "OrdersService",
            cluster=cluster,
            task_definition=svc_task,
            desired_count=1,
            min_healthy_percent=0,  # one task; a brief gap on redeploy is fine for a demo
            circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True),
            assign_public_ip=True,  # needed to pull the image without a NAT gateway
            security_groups=[sg],
            cloud_map_options=ecs.CloudMapOptions(name="orders"),
        )

        # --- copilot (on-demand task: run / resume) ---
        copilot_task = ecs.FargateTaskDefinition(self, "CopilotTask", cpu=256, memory_limit_mib=1024)
        copilot_task.add_container(
            "copilot",
            image=image,
            command=["python", "-m", "rootsense.cli", "run", "--no-stream"],
            environment={
                "LLM_PROVIDER": "bedrock",
                "BEDROCK_MODEL_ID": "",  # set at run time with --overrides, or edit here
                "AWS_REGION": self.region,
                "SOURCES": "cloudwatch",
                "CW_LOG_GROUP": log_group.log_group_name,
                "CW_METRIC_NAMESPACE": "RootSense",
                "CHECKPOINTER": "dynamodb",
                "DYNAMODB_TABLE": table.table_name,
                "APPROVAL": "sns",
                "SNS_TOPIC_ARN": topic.topic_arn,
                "SERVICE_BASE_URL": f"http://orders.{NAMESPACE}:8080",
            },
            logging=ecs.LogDrivers.aws_logs(stream_prefix="copilot", log_retention=logs.RetentionDays.ONE_WEEK),
        )
        role = copilot_task.task_role
        log_group.grant_read(role)
        table.grant_read_write_data(role)
        topic.grant_publish(role)
        role.add_to_principal_policy(iam.PolicyStatement(actions=["cloudwatch:GetMetricData"], resources=["*"]))
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock:InvokeModel",
                    "bedrock:InvokeModelWithResponseStream",
                    "bedrock:Converse",
                    "bedrock:ConverseStream",
                ],
                resources=["*"],  # shortcut: scope to the chosen model / inference-profile ARN once picked
            )
        )

        # --- budget alarm (account-wide monthly cost) ---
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
                    for kind, pct in (("ACTUAL", 50), ("ACTUAL", 80), ("FORECASTED", 100))
                ],
            )

        for name, value in {
            "ClusterName": cluster.cluster_name,
            "CopilotTaskDef": copilot_task.task_definition_arn,
            "Subnets": ",".join(s.subnet_id for s in vpc.public_subnets),
            "SecurityGroup": sg.security_group_id,
            "ApprovalTopic": topic.topic_arn,
            "CheckpointTable": table.table_name,
        }.items():
            cdk.CfnOutput(self, name, value=value)
