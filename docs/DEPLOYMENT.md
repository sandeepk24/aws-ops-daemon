# AWS AI Lens — Production Deployment

This guide covers installing and operating the **Bedrock-first** AWS AI Lens platform (`aws-ops-daemon` / `ai-lens`) on an **existing Linux build server** with host IAM credentials (instance profile / role). Static AWS access keys must never be embedded in config, containers, reports, or logs.

Default posture: `app.read_only: true`, `app.allow_llm_invocations: false` (zero Bedrock model invocations for collection/analysis). Persistence is SQLite (WAL), not DuckDB. Remediations are never auto-applied.

## Prerequisites

- Linux build server with Docker (optional but recommended) or Python 3.12+
- IAM role usable by the host that can `sts:AssumeRole` into configured account roles
- Outbound access to AWS APIs used by enabled lenses
- Disk for `/data` (SQLite, checkpoints, reports)

## Installation

### Option A — Virtualenv on the host

```bash
cd /opt/ai-lens
python3 -m venv .venv
. .venv/bin/activate
pip install -e .

cp config.example.yaml config.yaml
# Edit accounts/regions. Keep app.read_only: true.
# Point ops.* and storage.sqlite_path at a durable data directory.

mkdir -p data/{locks,checkpoints,reports,staging,published} /var/log/ai-lens
./deploy/scripts/validate-env.sh config.yaml
```

### Option B — Docker Compose

```bash
cp config.example.yaml config.yaml
# Prefer deploy/config.container.example.yaml paths (/data/...) when containerized.
cp deploy/env.example deploy/.env   # fill non-secret region only

./deploy/scripts/deploy.sh config.yaml
```

Compose mounts `config.yaml` read-only and a named volume for `/data`. The image does **not** contain AWS credentials.

## Configuration

| Area | Notes |
|---|---|
| `aws.accounts` | Role ARNs only — no access keys |
| `ops.frequencies` | Hours between successful collections per lens |
| `ops.budgets` | Athena / CloudWatch / Cost Explorer ceilings |
| `finops.max_cost_explorer_requests_per_run` | CE request budget |
| `finops.cur_athena.max_queries_per_run` | Athena workgroup query budget |
| `latency.max_metric_queries_per_run` | CloudWatch GetMetricData budget |
| `api.auth_enabled` | Dashboard tokens via `AWS_OPS_DAEMON_API_TOKENS` env only |
| `api.demo_mode` | Must be `false` in production; demo payloads are synthetic-only |
| `prompts.hmac_key_env_var` | Set matching env (default `AWS_OPS_DAEMON_PROMPT_HMAC_KEY`) for prompt fingerprints |
| Dashboard | Lands on Bedrock Cost Overview; AgentCore/S3 under secondary nav |

## CLI (`ai-lens`)

```bash
ai-lens validate --config config.yaml
ai-lens doctor --config config.yaml
ai-lens discover --config config.yaml
ai-lens collect --config config.yaml          # due lenses only
ai-lens collect --config config.yaml --force # ignore frequency gates
ai-lens analyze --config config.yaml --lens bedrock_finops
ai-lens recommend --config config.yaml
ai-lens report --config config.yaml --type daily-anomaly
ai-lens report --config config.yaml --type weekly-optimization
ai-lens serve --config config.yaml
```

Legacy `aws-ops-daemon` commands remain available.

## Scheduling

### Cron

Install `deploy/cron/ai-lens.crontab` (adjust paths). Collection uses an inner single-writer lock plus `flock` so overlapping cron ticks do not corrupt SQLite.

### Bamboo

Import `deploy/bamboo/ai-lens-plan.yaml`. Bamboo agents must use the build-server IAM role. **Do not** store `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` as Bamboo variables.

## Collection guarantees

- **Incremental checkpoints** under `ops.checkpoint_dir` track last success/failure per lens/account/region
- **Single-writer lock** at `ops.lock_path` (fcntl) serializes collect runs
- **Bounded concurrency** via `aws.collection.max_parallel_*` inside lens services
- **Atomic publication** writes reports to `staging/` then renames into `published/`
- **Failure recovery**: failed lenses mark checkpoints; `fail_open_on_partial` continues other lenses; re-run `collect` / `--force` after fixing IAM or budgets
- **Budgets**: orchestrator enforces Athena, CloudWatch, and Cost Explorer ceilings before lens execution

## Reports

| Report | Command | Output |
|---|---|---|
| Daily anomalies | `ai-lens report --type daily-anomaly` | `data/published/daily/anomaly-*.{json,md}` |
| Weekly optimization | `ai-lens report --type weekly-optimization` | `data/published/weekly/optimization-*.{json,md}` |

Projected savings in weekly reports are **never guaranteed**. Remediations are never auto-applied. Reports are sanitized to strip credential-like strings.

## Upgrades

1. `git pull` (or deploy a new image tag)
2. `pip install -e .` or `docker compose build`
3. `ai-lens validate && ai-lens doctor`
4. Restart API (`docker compose up -d ai-lens-api` or systemd)
5. Run `ai-lens collect --dry-run` then a forced collect in a maintenance window if schema/migrations require it

SQLite schemas use `CREATE TABLE IF NOT EXISTS`; keep a backup before major upgrades.

## Backups

```bash
./deploy/scripts/backup.sh
# produces backups/ai-lens-<UTC>.tar.gz (data only; no credentials)
```

Restore by extracting into `ops.data_dir` / volume and verifying with `ai-lens doctor`.

## Recovery

| Symptom | Action |
|---|---|
| Lock timeout | Ensure no hung `ai-lens collect`; inspect `ops.lock_path`; restart after process exit |
| Checkpoint `failed` | Read sanitized `last_error`; fix IAM/budget; `ai-lens collect --lens <lens> --force` |
| Budget exceeded | Raise configured ceilings carefully or reduce lookback / parallelism |
| IAM identity failure | Confirm instance profile / role; unset static `AWS_*` keys |
| Empty reports | Run collect/analyze so FinOps snapshots exist |

## Troubleshooting

- `ai-lens doctor` — config paths, checkpoints, IAM caller identity (ARN only)
- Logs are JSON and pass through credential redaction
- Dashboard `demo_mode` must be **false** in production
- Never mount long-lived `~/.aws/credentials` into containers unless using short-lived, rotated session files managed outside git

## Collection cost controls

`ai-lens collect` incurs AWS API charges (Cost Explorer, Athena when CUR is enabled, CloudWatch, Logs, optional X-Ray/S3). The platform does **not** publish a fixed USD cost per run. Bound exposure with `ops.budgets`, per-lens `max_*_per_run` settings, shorter lookbacks, and by leaving optional Retrieve/X-Ray/full-bucket listing disabled.

## Security checklist

- [ ] No static keys in `config.yaml` / Compose env / Bamboo vars
- [ ] Host IAM role least-privilege aligned with generated `policies/*-readonly.json`
- [ ] `app.read_only: true`, `allow_llm_invocations: false`
- [ ] Dashboard auth enabled with tokens from a secret store
- [ ] Prompt HMAC key set when prompt analytics is enabled
- [ ] `api.demo_mode: false` in production
- [ ] Reports/logs reviewed for accidental secret leakage (sanitizer is defense in depth)
