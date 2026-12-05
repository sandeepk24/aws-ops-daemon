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

Collector implementations are intentionally absent in this scaffold. Service-model validation is documented as part of future implementation work, and the project keeps the expected integrations explicit so later collectors can be implemented behind stable interfaces.
