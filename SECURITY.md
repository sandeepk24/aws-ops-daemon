# Security

## Default security posture

- `app.read_only: true` by default.
- `app.allow_llm_invocations: false` by default — **platform operation requires zero Bedrock model invocations**.
- Static AWS access keys are rejected in config validation and unsupported in models.
- `config.yaml`, `.env`, and local SQLite databases are gitignored.
- Recommendation engine forbids `auto_apply_remediations` and `claim_guaranteed_savings`.

## AWS authentication model

Use the host credential chain only:

- EC2 / ECS / build-server instance profiles or task roles
- Shared AWS config profiles supplied outside the repository
- STS `AssumeRole` into per-account roles listed under `aws.accounts`

Production `ai-lens` ops set `ops.require_host_iam_credentials: true`. Never embed `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` in containers, reports, logs, cron, or CI variables.

## Least-privilege IAM

Each lens registers APIs in `*/api_catalog.py`, validates them against installed botocore, and can emit JSON under `policies/`:

| Generator CLI | Policy file |
|---|---|
| `generate-inventory-policy` | `policies/aws-ops-daemon-inventory-readonly.json` |
| `generate-finops-policy` | `policies/aws-ops-daemon-finops-readonly.json` |
| `generate-latency-policy` | `policies/aws-ops-daemon-latency-readonly.json` |
| `generate-prompts-policy` | `policies/aws-ops-daemon-prompts-readonly.json` |
| `generate-rag-policy` | `policies/aws-ops-daemon-rag-readonly.json` |
| `generate-storage-policy` | `policies/aws-ops-daemon-storage-opt-readonly.json` |
| `generate-agentops-policy` | `policies/aws-ops-daemon-agentops-readonly.json` |

Shared explicit Deny (`security/iam_denies.py`) includes Bedrock Invoke/Converse, RetrieveAndGenerate, agent invoke, ingestion start, and selected S3/Athena/CE mutations. RAG and storage policies add further Deny SIDs for ingest/generate and storage mutations.

Inventory associated-S3 access is limited (e.g. tagging for KB-linked buckets) — inventory does not list every object in an account. Prompt S3 reads are restricted to `prompts.approved_s3_destinations`.

## Dashboard authentication and RBAC

When `api.auth_enabled: true`, load tokens from **`AWS_OPS_DAEMON_API_TOKENS`** (JSON array of `{username, token, role}`) — never from YAML.

| Role | Access |
|---|---|
| `viewer` | Most GET dashboard/lens endpoints |
| `analyst` | + exports and `POST /recommendations/evaluate` |
| `prompt_reader` | + prompt analytics views |
| `admin` | Full dashboard including prompts |

Prompt analytics remains gated even when auth is disabled for local demos (anonymous role is not `admin`).

## Invocation-log and prompt privacy

- `persist_raw_content: false` by default.
- HMAC fingerprints via `AWS_OPS_DAEMON_PROMPT_HMAC_KEY` (or `prompts.hmac_key_env_var`).
- Shared assumed-role sessions are not used to infer end-user identity.
- Prompt bodies are untrusted data and must not appear in application logs (`install_prompt_log_filter`).
- `bedrock-telemetry` sanitizes passwords / PII-like values / emails from `requestMetadata` and pseudonymizes `user_id` before emission.

## Write safety

Collectors and inventory discovery never create, update, delete, tag, or invoke models. Any future write path must pass explicit feature gates and `ensure_read_only` / `ensure_llm_invocations_allowed` guards. Optimization outcomes record operator-supplied spend windows only — they do not apply remediations in AWS.

## Pricing and cost integrity

- Token USD estimates require AWS Price List evidence; otherwise rates are `MISSING`.
- Actual totals come from CE/CUR only; invocation and AgentCore estimates stay labeled estimated.
- Projected recommendation savings are ranges under exclusivity budgets — never guaranteed.

## Collection cost exposure

Read APIs (Cost Explorer, Athena, CloudWatch, Logs, S3, X-Ray) incur **AWS account charges** governed by AWS pricing. The platform limits exposure via `ops.budgets` and per-lens ceilings; it does not invent a fixed USD “collector fee.” Prefer Inventory/Storage Lens over full-bucket scans.

## Logging and retention

Structured logs must omit credentials and raw prompts. SQLite snapshots and reports under `ops.data_dir` are operator-managed; use `deploy/scripts/backup.sh` for backups. Synthetic `demo_mode` payloads are labeled and must stay separate from live data.

## Related

`SECURITY_AUDIT.md`, `README.md`, `docs/DEPLOYMENT.md`, `AGENTS.md`.
