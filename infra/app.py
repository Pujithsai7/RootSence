"""CDK app. Build the Lambda bundle first: `python scripts/build_lambda.py`. Then, from infra/:

    cdk synth  -c alertEmail=you@example.com
    cdk deploy -c alertEmail=you@example.com --parameters LlmApiKey=$KEY --parameters AdminToken=$TOKEN

Deploy only when you mean it. See docs/AWS.md.
"""

import aws_cdk as cdk
from rootsense_stack import RootSenseStack

app = cdk.App()
ctx = app.node.try_get_context
RootSenseStack(
    app,
    "RootSense",
    alert_email=ctx("alertEmail") or "",
    budget_usd=float(ctx("budgetUsd") or 1),
    llm_base_url=ctx("llmBaseUrl") or "https://openrouter.ai/api/v1",
    llm_model=ctx("llmModel") or "google/gemma-4-26b-a4b-it:free",
    llm_structured_method=ctx("llmStructuredMethod") or "function_calling",
)
app.synth()
