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

## Quickstart

1. Create a local config from the example:
   `cp config.example.yaml config.yaml`
2. Create a virtual environment and install backend dependencies:
   `python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"`
3. Validate the config:
   `aws-ops-daemon validate-config --config config.yaml`
4. Start the API:
   `aws-ops-daemon serve --config config.yaml`

For the frontend:

1. `cd frontend`
2. `npm install`
3. `npm run dev`

## Operational Guarantees

- `config.yaml` is local-only and gitignored.
- Static keys such as `AWS_ACCESS_KEY_ID` are forbidden in config files.
- AWS auth is expected to come from the host credential chain plus optional STS `AssumeRole`.
- Collectors, analytics, and recommendation execution paths are scaffolded, but collectors remain stubs only in this repository version.
