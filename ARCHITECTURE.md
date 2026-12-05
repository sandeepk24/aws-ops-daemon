# Architecture

## Overview

`aws-ops-daemon` separates concerns into independently testable modules:

- `config`: YAML-backed application configuration and validation
- `aws`: session creation, role assumption, and read-only safety boundaries
- `collectors`: interfaces and registries for data acquisition
- `analytics`: engines that derive metrics from collected datasets
- `recommendations`: rules that emit action guidance from analytics outputs
- `db`: persistence models and repository contracts
- `api`: FastAPI application surface
- `cli`: operational entrypoints
- `frontend`: React and TypeScript dashboard

## Execution Model

1. Load and validate `config.yaml`.
2. Build an application container with typed dependencies.
3. Resolve AWS account and region targets from config.
4. Invoke collectors in incremental mode.
5. Persist normalized snapshots and derived metrics.
6. Run recommendation rules against analytics outputs.
7. Expose health, config status, and lens data through the API and frontend.

## Lens Domains

### Bedrock FinOps

Designed to analyze model cost, usage patterns, token efficiency, and provisioned throughput posture.

### AgentOps

Designed to summarize agent execution health, tool-use trends, failure patterns, and account or region skew.

### Prompt Analytics

Designed to track prompt variants, prompt safety signals, and prompt-to-outcome correlations.

### RAG Optimization

Designed to surface retrieval quality indicators, chunking trade-offs, grounding issues, and context waste.

### Latency Analysis

Designed to compare end-to-end latency, model latency, retrieval latency, and request queueing behavior.

## Data Boundaries

- Collectors own source-specific acquisition contracts.
- Analytics engines consume normalized records rather than raw boto3 responses.
- Recommendation rules never invoke AWS APIs directly.
- The API layer reads service outputs and repository abstractions only.

## AWS Service Expectations

This scaffold targets read-oriented integrations for:

- Amazon Bedrock control-plane and runtime metadata
- Amazon CloudWatch metrics and dashboards
- AWS Cost Explorer reporting
- AWS CloudTrail audit events
- AWS STS role assumption

## Verified boto3 Service Models

The local development environment was verified against installed botocore service models. The scaffold does not call these APIs yet, but the following service identifiers and representative operations are available for future collector implementations:

- `bedrock`: model and governance control plane such as `ListFoundationModels`, `ListInferenceProfiles`, `GetProvisionedModelThroughput`, `GetCustomModel`, and guardrail-related operations
- `bedrock-runtime`: inference and token accounting surface such as `Converse`, `ConverseStream`, `CountTokens`, `InvokeModel`, `InvokeModelWithResponseStream`, and `ListAsyncInvokes`
- `bedrock-agent`: agent, prompt, knowledge-base, and flow control plane such as `CreateAgent`, `CreatePrompt`, `CreateKnowledgeBase`, and related `Get*` or `List*` operations
- `bedrock-agent-runtime`: execution telemetry and retrieval runtime such as `GetInvocationStep`, `GetSession`, `Retrieve`, `RetrieveAndGenerate`, and flow execution retrieval operations
- `cloudwatch`: metrics and alarm surfaces such as `GetMetricData`, `GetMetricStatistics`, `ListMetrics`, `DescribeAlarms`, and dashboard inspection operations
- `logs`: CloudWatch Logs search and analytics surfaces such as `DescribeLogGroups`, `FilterLogEvents`, `GetLogEvents`, `StartQuery`, and `GetQueryResults`
- `ce`: Cost Explorer reporting surfaces such as `GetCostAndUsage`, `GetCostAndUsageWithResources`, `GetUsageForecast`, `GetDimensionValues`, and anomaly-related reads
- `cloudtrail`: audit inspection surfaces such as `LookupEvents`, `ListTrails`, `DescribeTrails`, `GetEventDataStore`, and query-status reads
- `sts`: role assumption surface such as `AssumeRole` and caller identity inspection via `GetCallerIdentity`

Collector implementations are intentionally absent in this scaffold. The verified service model list exists to keep future collector work aligned with the currently installed boto3 and botocore inventory while preserving stable contracts in the rest of the platform.
