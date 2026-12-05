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

## Inventory Discovery Safety

- Inventory discovery is read-only and blocked when `app.read_only` is false via `ensure_read_only`.
- Discoverers call only APIs listed in `inventory/api_catalog.py`. That catalog is validated against installed botocore service models and rejects mutating operation names.
- `ReadOnlyClientProxy` enforces the allowlist at call time.
- Generate and review `policies/aws-ops-daemon-inventory-readonly.json` with `aws-ops-daemon generate-inventory-policy` before attaching roles in AWS accounts.
- Associated S3 access is limited to `s3:GetBucketTagging` for buckets referenced by Knowledge Base data sources. Inventory does not list every bucket in an account.
- Temporary STS credentials are refreshed before expiry; static keys are never stored in config.
- Bedrock FinOps APIs are allowlisted in `finops/api_catalog.py` and validated against botocore. Generate `policies/aws-ops-daemon-finops-readonly.json` before attaching roles.
- Pricing rows without AWS Price List evidence are marked `MISSING`; the platform never invents token rates.
- Latency / CloudWatch APIs are allowlisted in `latency/api_catalog.py` and validated against botocore. Generate `policies/aws-ops-daemon-latency-readonly.json` before attaching roles. Optional X-Ray span APIs remain disabled unless `latency.xray_spans_enabled` is true.
- CloudWatch collection uses bounded windows and query/datapoint budgets to limit GetMetricData cost.
- Prompt / invocation-log APIs are allowlisted in `prompts/api_catalog.py`. Generate `policies/aws-ops-daemon-prompts-readonly.json`. S3 reads are restricted to `prompts.approved_s3_destinations`.
- Invocation-log HMAC keys come from `prompts.hmac_key_env_var` (environment), never static config credentials.
- Raw prompts/responses are not persisted by default (`persist_raw_content: false`). Principal ARNs are replaced with keyed fingerprints; shared-role sessions are never used to infer end-user identity.
- Prompt bodies are treated as untrusted data and must not appear in application logs.
- The `bedrock-telemetry` SDK strips passwords, PII/PHI-like values, and raw emails from Bedrock `requestMetadata`, and pseudonymizes `user_id` before emission.

## Write Safety

Any future feature that performs a write operation must pass through an explicit feature gate and read-only guard. Lens collector stubs do not execute AWS operations. Inventory discovery never creates, updates, deletes, tags, or invokes models.

## Sensitive Data Handling

- Do not place account secrets or private data in repository config files.
- Use `config.yaml` for non-secret operational settings only.
- Prefer role assumption over long-lived credentials.
- Keep collected artifacts and SQLite files local unless a future export layer is intentionally added.

## Logging

Structured logging should avoid credential material, prompt bodies, and other high-risk payloads by default. Later collector implementations should redact request identifiers and user payloads as needed.
