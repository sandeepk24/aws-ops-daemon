#!/usr/bin/env bash
# Build and deploy AI Lens containers on the Linux build server.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEPLOY_DIR="${ROOT_DIR}/deploy"
CONFIG_SRC="${1:-${ROOT_DIR}/config.yaml}"

echo "==> Deploying AWS AI Lens"
echo "root=${ROOT_DIR}"

if [[ ! -f "${CONFIG_SRC}" ]]; then
  echo "ERROR: missing config ${CONFIG_SRC}. Copy config.example.yaml first." >&2
  exit 1
fi

# Refuse to deploy if config embeds static credential keys (defense in depth).
if grep -Eiq 'aws_access_key_id|aws_secret_access_key|aws_session_token' "${CONFIG_SRC}"; then
  echo "ERROR: static AWS credential keys detected in ${CONFIG_SRC}" >&2
  exit 1
fi

mkdir -p "${ROOT_DIR}/data"/{locks,checkpoints,reports,staging,published}

bash "${DEPLOY_DIR}/scripts/validate-env.sh" "${CONFIG_SRC}"

cd "${DEPLOY_DIR}"
docker compose build
docker compose up -d ai-lens-api

echo "==> API container started on :8080"
echo "==> Scheduled jobs: use cron/Bamboo with compose --profile jobs"
echo "==> deploy completed"
