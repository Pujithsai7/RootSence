# Run the RootSense copilot on your machine against the deployed AWS stack: CloudWatch logs and
# metrics, DynamoDB checkpoints, SNS approval email, S3 reports. Only the LLM is local (Ollama from .env),
# so the Lambda's internet-facing LLM endpoint is not needed.
#
#   .\scripts\copilot_on_aws.ps1 run --alert var/alert_aws.json --no-stream
#   .\scripts\copilot_on_aws.ps1 resume inc-xxxxxxxx --approve
#
# Needs the AWS CLI signed in and ADMIN_TOKEN in .env (the same value the stack was deployed with).
param([Parameter(ValueFromRemainingArguments = $true)] [string[]] $CliArgs)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$stack = if ($env:ROOTSENSE_STACK) { $env:ROOTSENSE_STACK } else { 'RootSense' }

$outputs = @{}
$o = aws cloudformation describe-stacks --stack-name $stack --query 'Stacks[0].Outputs' --output json | ConvertFrom-Json
foreach ($x in $o) { $outputs[$x.OutputKey] = $x.OutputValue }
$checkpoints = aws cloudformation describe-stack-resources --stack-name $stack `
    --query "StackResources[?ResourceType=='AWS::DynamoDB::Table' && starts_with(LogicalResourceId, 'Checkpoints')].PhysicalResourceId" `
    --output text

$env:SOURCES = 'cloudwatch'
$env:CW_LOG_GROUP = '/rootsense/orders'
$env:CHECKPOINTER = 'dynamodb'
$env:DYNAMODB_TABLE = $checkpoints.Trim()
$env:APPROVAL = 'sns'
$env:SNS_TOPIC_ARN = $outputs['ApprovalTopic']
$env:SERVICE_BASE_URL = $outputs['OrdersUrl'].TrimEnd('/')
$env:REPORTS_BUCKET = $outputs['ReportsBucket']
$env:INCIDENTS_TABLE = $outputs['IncidentsTable']
$env:RETRIEVAL = 'bm25'  # same retrieval as the Lambda
$env:AWS_REGION = if ($env:AWS_REGION) { $env:AWS_REGION } else { (aws configure get region) }

# Python logs to stderr; under Stop, Windows PowerShell would turn the first log line into a fatal error.
$ErrorActionPreference = 'Continue'
& (Join-Path $root '.venv\Scripts\python.exe') -m rootsense.cli @CliArgs
exit $LASTEXITCODE
