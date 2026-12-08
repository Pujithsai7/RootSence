"""CDK app. Synth: `cd infra && cdk synth -c alertEmail=you@example.com`. Deploy only when you mean it."""

import aws_cdk as cdk
from rootsense_stack import RootSenseStack

app = cdk.App()
RootSenseStack(
    app,
    "RootSense",
    alert_email=app.node.try_get_context("alertEmail") or "",
    budget_usd=float(app.node.try_get_context("budgetUsd") or 10),
)
app.synth()
