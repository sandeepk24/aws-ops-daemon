# bedrock-telemetry

Lightweight, reusable Python telemetry SDK for existing Bedrock applications using
**Boto3**, **Strands Agents**, **FastAPI**, **ECS**, **EKS**, and **AgentCore**.

## Guarantees

- Optional wrappers / framework-compatible hooks only
- Does **not** change application behavior, response content, or retry semantics
- Streaming and non-streaming invocations supported
- Telemetry failures are fail-open and never interrupt application execution
- Never transmits raw user identities, passwords, PII, or PHI in `requestMetadata`

## Install

From the monorepo root:

```bash
pip install -e "packages/bedrock_telemetry[dev]"
```

Runtime dependency: `opentelemetry-api`  
Optional: `boto3`, `opentelemetry-sdk` (tests/exporters)

## requestMetadata fields

The SDK attaches these sanitized Bedrock `requestMetadata` keys when present:

| Field | Notes |
|---|---|
| `app_id` | Application identifier |
| `environment` | e.g. `dev` / `staging` / `prod` |
| `agent_id` | Agent or runtime id |
| `tenant_id` | Tenant key (non-PII) |
| `user_id` | Pseudonymous only; emails/raw ids are hashed to `pseudo:…` |
| `session_id` | Session correlation id |
| `trace_id` | Distributed trace id |
| `prompt_template_id` | Template identifier |
| `prompt_version` | Template version |

Unsafe keys/values (emails, AWS keys, bearer tokens, password-like fields, PHI hints)
are dropped.

## OpenTelemetry spans

| Span name | Purpose |
|---|---|
| `bedrock.model_call` | Model invocations (stream + unary) |
| `bedrock.retrieval` | Retrieval / KB operations |
| `bedrock.tool_call` | Tool invocations |
| `bedrock.retry` | Retry attempts (opt-in helper) |
| `bedrock.agent_execution` | Complete agent/handler execution |

Captured attributes include token usage, cache tokens, latency, success, and
prompt-component size estimates (chars / message counts). Raw prompt text is not exported.

## Quick start (Boto3)

```python
import boto3
from bedrock_telemetry import TelemetryContext, use_context
from bedrock_telemetry.boto3 import instrument_bedrock_runtime

client = instrument_bedrock_runtime(boto3.client("bedrock-runtime"))

with use_context(TelemetryContext(app_id="orders", environment="prod", user_id="uid:123")):
    response = client.converse(
        modelId="anthropic.claude-3-haiku-20240307-v1:0",
        messages=[{"role": "user", "content": [{"text": "hello"}]}],
    )
```

## Strands Agents

```python
from bedrock_telemetry import TelemetryContext
from bedrock_telemetry.hooks.strands import instrument_strands_agent

instrument_strands_agent(agent, context=TelemetryContext(app_id="support", agent_id="s1"))
```

See `examples/strands_agents.py`.

## AgentCore

```python
from bedrock_telemetry.hooks.agentcore import (
    instrument_agentcore_bedrock_client,
    wrap_agentcore_handler,
    wrap_retrieval,
    wrap_tool,
)
```

See `examples/agentcore.py`.

## FastAPI + ECS/EKS

```python
from bedrock_telemetry.hooks.fastapi import bedrock_telemetry_middleware
from bedrock_telemetry.hooks.runtime import telemetry_context_for_runtime

telemetry_context_for_runtime(app_id="api", environment="prod")
bedrock_telemetry_middleware(app)
```

Request headers such as `X-App-Id`, `X-Session-Id`, and `X-User-Id` bind request-scoped
context. `X-User-Id` is pseudonymized; `Authorization` is ignored.

See `examples/fastapi_app.py`.

## Tests

```bash
pytest packages/bedrock_telemetry/tests_sdk -q
```

Includes unit tests and an instrumentation overhead measurement
(`test_overhead.py`) asserting wrapper cost stays under 2ms/call.

## Design notes

- Caller kwargs are shallow-copied before metadata merge; originals are not mutated
- Streaming wrappers yield original event objects unchanged
- Underlying boto3 client attributes (including retry config) remain accessible
- Bring your own OpenTelemetry SDK/exporter; this package depends only on the API
