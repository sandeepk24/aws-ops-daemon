# Production Readiness — AWS AI Lens (`aws-ops-daemon`)

**Audit date:** 2026-12-05  
**Audience:** Platform owners deploying on a Linux build server / container host.

## Go / no-go checklist

| Gate | Required for production | Status |
|------|-------------------------|--------|
| `app.read_only: true` | Yes | Default |
| `app.allow_llm_invocations: false` | Yes (default mode) | Default |
| `api.auth_enabled: true` + `AWS_OPS_DAEMON_API_TOKENS` | Yes when API is network-reachable | Operator action |
| `ops.require_external_id_on_assume_role: true` | Yes for cross-account | Operator action |
| IAM policies include Deny invoke/mutate | Yes | Shipped in `policies/` |
| No static AWS keys in config/image/env files | Yes | Enforced by validation |
| Live AWS tests gated | Yes | `AWS_OPS_DAEMON_ALLOW_LIVE_AWS_TESTS` |
| Single-writer collect + budgets | Yes | `ai-lens collect` |
| Security / accuracy / performance audits reviewed | Yes | Companion markdown reports |

## Default operating mode (non-negotiable)

1. **Zero model invocations** — feature flag off; IAM Deny on Invoke/Converse/RetrieveAndGenerate.
2. **No AWS infrastructure mutations** — collectors are read-only; Deny on S3 write/delete and mutating FinOps/Athena admin APIs.
3. **No guaranteed savings claims** — recommendations emit projected ranges only; remediations never auto-apply.
4. **Synthetic / Stubber tests by default** — chargeable live integration tests require explicit env authorization.

## Deploy path

1. Copy `config.example.yaml` → host `config.yaml`; set accounts, regions, ExternalId, budgets.
2. Copy `deploy/env.example` → runtime env (tokens, HMAC key). Never commit secrets.
3. Build: `docker compose -f deploy/docker-compose.yml build`
4. Validate: `ai-lens validate --config /config/config.yaml`
5. Doctor: `ai-lens doctor --config /config/config.yaml`
6. Collect: `ai-lens collect --config /config/config.yaml`
7. Serve: Compose service `ai-lens-api` or `ai-lens serve`
8. Schedule: cron/Bamboo profiles for collect + daily/weekly reports (`docs/DEPLOYMENT.md`)

## Security posture (prod)

- Bind API to trusted network or reverse proxy; enable auth before `0.0.0.0`.
- Attach Deny-inclusive read-only roles with ExternalId.
- Keep Compose `read_only` + `no-new-privileges` (API and jobs).
- Rotate API tokens and prompt HMAC keys on a fixed cadence.
- See `SECURITY_AUDIT.md` for residual items (catalog proxy, dependency scanning).

## Accuracy posture (prod)

- Prefer CUR Athena for actuals; keep CE as corroboration under dedupe.
- Monitor pricing freshness (`pricing_max_age_hours`); treat `MISSING` rates as non-estimateable.
- Require recommendation UI/API consumers to display evidence, resource, period, and calculation method.
- See `ACCURACY_REPORT.md`.

## Performance posture (prod)

- Tune CE/Athena/CW budgets before expanding account/region fan-out.
- Use `ai-lens collect` (locked) rather than concurrent ad-hoc CLI analyzes against one DB.
- See `PERFORMANCE_REPORT.md`.

## Test strategy before cutover

```bash
# Default: synthetic + Stubber (no AWS charges)
pytest -q

# Explicitly authorized live suite only
AWS_OPS_DAEMON_ALLOW_LIVE_AWS_TESTS=1 pytest -m live_aws
```

Covered suites: unit, integration (SQLite), security (auth/IAM/SQL/live gate), performance (pagination/WAL).

## Known residual risks (accepted or deferred)

1. Shared boto client proxy not yet universal outside inventory.
2. Dependency graph payload is capped, not cursor-paginated.
3. Auth-off mode remains for local demo — must not be used on exposed hosts.
4. `pip-audit`/image CVE scanning should be wired into CI before broad rollout.

## Sign-off template

| Role | Name | Date | Decision |
|------|------|------|----------|
| Solutions Architect | | | |
| Application Security | | | |
| FinOps Owner | | | |
| Platform Operator | | | |

Decision options: **Ready** / **Ready with exceptions** / **Not ready**.
