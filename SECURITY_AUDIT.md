# Security Audit — AWS AI Lens (`aws-ops-daemon`)

**Audit date:** 2026-12-05  
**Scope:** Repository-wide AppSec, IAM, data protection, container, and API authorization.  
**Default operating mode:** zero Bedrock/model invocations; no AWS resource mutations.

## Executive summary

The platform is designed as a **read-only** AWS AI Lens with explicit Deny IAM statements, redacted prompt handling, allowlisted prompt SQL, bearer RBAC on dashboard and legacy snapshot APIs, and a gated path for chargeable live AWS tests. Remaining residual risks are documented below with severity and remediation status.

## Findings and corrections

| ID | Area | Severity | Status | Notes |
|----|------|----------|--------|-------|
| S-01 | Legacy FastAPI snapshot/recommendation routes unauthenticated | Critical | **Fixed** | All `/inventory|finops|latency|prompts|rag|storage|agentops/latest`, `/recommendations/*`, `/config/status`, `/status` now require bearer auth when `api.auth_enabled=true`. `/health` remains public. |
| S-02 | `auth_enabled=false` granted synthetic ADMIN | High | **Fixed** | Anonymous principal is now `analyst`; prompt analytics still allowed only while auth is off (local/demo). |
| S-03 | IAM policies lacked explicit Deny for invoke/mutate | High | **Fixed** | Shared `READ_ONLY_DENY_ACTIONS` layered into every lens `iam_policy.py`; regenerated `policies/*-readonly.json`. |
| S-04 | Cross-account AssumeRole without ExternalId | High | **Mitigated** | `ops.require_external_id_on_assume_role` fails validation when ExternalId missing; default warns. Production should set the flag true. |
| S-05 | Prompt / PII / secret leakage in logs | High | **Mitigated** | `UntrustedText`, redaction helpers, and `PromptLogFilter` installed on `aws_ops_daemon` logger tree at API startup. Raw bodies are not persisted by default. |
| S-06 | Prompt injection via collected content | Medium | **Mitigated** | Collected prompt text treated as untrusted; analytics use fingerprints/metrics, not instruction-following on content. |
| S-07 | SQL injection in prompt analytics SQL | Medium | **Mitigated** | Named allowlist + `execute_allowlisted_query` rejects unknown queries and SQL metacharacters in bound strings. |
| S-08 | Live AWS tests could incur charges | Medium | **Fixed** | `AWS_OPS_DAEMON_ALLOW_LIVE_AWS_TESTS=1` required; pytest `live_aws` marker auto-skips otherwise. |
| S-09 | Container privilege escalation | Medium | **Mitigated** | Non-root `ailens` user; Compose `no-new-privileges`, `read_only`, `tmpfs` on API and job profiles. No static AWS keys in image. |
| S-10 | CORS with credentials | Medium | **Accepted risk** | Origins default to localhost Vite ports; production must keep an explicit allowlist. |
| S-11 | Catalog allowlist not proxied for every lens client | Medium | **Open** | Inventory uses `ReadOnlyClientProxy`; other lenses assert at call sites. Future work: shared proxy for all boto clients. |
| S-12 | Dependency / supply-chain | Medium | **Ongoing** | Pin via `pyproject.toml`; run `pip-audit` / Dependabot in CI before production cutover. |

## IAM least privilege

- Allow statements are generated from per-lens `api_catalog.py` operation lists validated against botocore shapes in unit tests.
- Explicit Deny covers `bedrock:InvokeModel*`, `Converse*`, `RetrieveAndGenerate*`, AgentCore invoke, S3 write/delete, Athena named-query mutate, and Cost Explorer anomaly-create APIs.
- Prefer attaching Deny-inclusive JSON under `policies/` to cross-account roles with **ExternalId** conditions.

## Authentication and authorization

- Tokens: env `AWS_OPS_DAEMON_API_TOKENS` (JSON); never stored in YAML.
- Roles: `viewer` < `analyst` < `prompt_reader` < `admin`.
- Prompt analytics (dashboard + `/prompts/latest`) require `prompt_reader` or `admin` when auth is enabled.
- Recommendation evaluate requires at least `analyst`.

## Data protection

- Prompt HMAC fingerprints use keyed HMAC (`AWS_OPS_DAEMON_PROMPT_HMAC_KEY`); do not infer individuals from shared IAM roles.
- Persistence stores redacted/derived metrics; `raw_content_persisted=false` by default.
- Ops report sanitization strips credential-like strings from published artifacts.

## Test coverage

- `tests/security/test_iam_denies_and_live_gate.py`
- `tests/security/test_api_auth_and_budgets.py`
- `tests/security/test_accuracy_stubber_and_sql.py`
- Existing prompts secure-parsing and dashboard RBAC tests

## Follow-up hardening (post deep-audit)

| ID | Finding | Status |
|----|---------|--------|
| F-09 | No-op raw-content safety filter in `PromptAnalyticsRepository.save_snapshot` | **Fixed** — unsafe rows dropped; payload uses filtered snapshot |
| F-10 | Predictable HMAC fallback key | **Fixed** — missing key errors unless `prompts.allow_insecure_hmac_fallback` |
| F-12 | Athena database/table SQL identifier injection | **Fixed** — `^[A-Za-z0-9_]{1,255}$` patterns |
| F-05 | Preview APIs blocking startup | **Mitigated** — `optional=True` soft-skip via `aws.catalog_validate` |
| F-07 | AgentOps operator token rates | **Mitigated** — labeled PARTIAL / not Pricing API evidence |
| F-13 / F-14 | Legacy auth / anonymous ADMIN | **Fixed** earlier in this audit cycle |
| F-01 / F-03 | Policy Deny drift | **Fixed** earlier — Deny present in committed JSON |
| F-02 | Wildcard AssumeRole account IDs in example policies | **Open** — regenerate with account-scoped ARNs at deploy time |

## Residual recommendations for operators

1. Set `api.auth_enabled: true` and inject tokens before binding `api.host: 0.0.0.0`.
2. Set `ops.require_external_id_on_assume_role: true` for every multi-account deployment.
3. Keep `app.read_only: true` and `app.allow_llm_invocations: false` unless a change-controlled exception is approved.
4. Set `AWS_OPS_DAEMON_PROMPT_HMAC_KEY` whenever prompt analytics is enabled.
5. Run dependency vulnerability scans in CI; rebuild images from clean base regularly.
6. Scope committed `sts:AssumeRole` resources to concrete account IDs before attaching policies.
