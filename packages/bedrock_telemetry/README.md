# bedrock-telemetry

Lightweight, reusable Python telemetry SDK for Bedrock applications using Boto3,
Strands Agents, FastAPI, ECS, EKS, and AgentCore.

## Goals

- Optional wrappers / hooks around model invocations
- Attach supported Bedrock `requestMetadata` fields
- OpenTelemetry spans for model, retrieval, tool, retry, and agent executions
- Capture tokens, cache tokens, latency, success, and prompt-component size estimates
- Never transmit raw user identities, passwords, PII, or PHI in metadata
- Do not change application behavior, response content, or retry semantics
- Streaming and non-streaming support
- Telemetry failures never interrupt application execution

## Install

```bash
pip install -e "packages/bedrock_telemetry[dev]"
```

Integration examples live in `examples/`.
