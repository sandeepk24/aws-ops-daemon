#!/usr/bin/env bash
# Validate AI Lens runtime environment on the Linux build server.
# Never prints secret values.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CONFIG_PATH="${1:-${ROOT_DIR}/config.yaml}"

echo "==> AI Lens environment validation"
echo "config=${CONFIG_PATH}"

if [[ ! -f "${CONFIG_PATH}" ]]; then
  echo "ERROR: config file not found: ${CONFIG_PATH}" >&2
  exit 1
fi

for forbidden in AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_SECURITY_TOKEN; do
  if [[ -n "${!forbidden:-}" ]]; then
    echo "WARNING: ${forbidden} is set. Prefer build-server IAM role credentials and unset static keys."
  fi
done

if [[ -n "${AWS_PROFILE:-}" ]]; then
  echo "note: AWS_PROFILE is set (name not printed beyond presence)"
fi

if command -v ai-lens >/dev/null 2>&1; then
  ai-lens validate --config "${CONFIG_PATH}"
  ai-lens doctor --config "${CONFIG_PATH}"
else
  echo "note: ai-lens not on PATH; running via PYTHONPATH"
  PYTHONPATH="${ROOT_DIR}/src:${PYTHONPATH:-}" python -c "from aws_ops_daemon.cli.ai_lens import app; app()" validate --config "${CONFIG_PATH}"
  PYTHONPATH="${ROOT_DIR}/src:${PYTHONPATH:-}" python -c "from aws_ops_daemon.cli.ai_lens import app; app()" doctor --config "${CONFIG_PATH}"
fi

echo "==> validate-env completed"
