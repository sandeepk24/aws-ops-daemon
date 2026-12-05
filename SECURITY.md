# Security

## Default Security Posture

- `read_only` is enabled by default.
- `allow_llm_invocations` is disabled by default.
- Static AWS access keys are not supported in config files.
- `config.yaml`, `.env`, and local databases are excluded from git.

## AWS Authentication Model

The application is designed to use the build host's AWS credential chain, including:

- Environment-based credentials supplied outside repository config
- Shared AWS config and credential profiles
- EC2 or ECS task roles
- STS `AssumeRole` into target accounts

## Write Safety

Any future feature that performs a write operation must pass through an explicit feature gate and read-only guard. Collector stubs in this scaffold do not execute any AWS operations.

## Sensitive Data Handling

- Do not place account secrets or private data in repository config files.
- Use `config.yaml` for non-secret operational settings only.
- Prefer role assumption over long-lived credentials.
- Keep collected artifacts and SQLite files local unless a future export layer is intentionally added.

## Logging

Structured logging should avoid credential material, prompt bodies, and other high-risk payloads by default. Later collector implementations should redact request identifiers and user payloads as needed.
