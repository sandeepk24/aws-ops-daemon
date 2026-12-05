# aws-ops-daemon

`aws-ops-daemon` is a production-oriented scaffold for an AWS AI Lens platform focused on:

- Bedrock FinOps
- AgentOps
- Prompt analytics
- RAG optimization
- Latency analysis

The repository intentionally ships with collector interfaces and stubs only. It does not perform AWS data collection or LLM invocation out of the box.

## Principles

- Read-only by default
- No static AWS credentials in repository config
- Multi-account and multi-region aware
- Explicit feature flags for write actions and LLM calls
- Typed schemas and explicit missing-data states
- Modular Python backend with a React frontend

## Repository Layout

```text
aws-ops-daemon/
  src/aws_ops_daemon/
  frontend/
  tests/
```

Detailed architecture and security notes live in `ARCHITECTURE.md` and `SECURITY.md`.
