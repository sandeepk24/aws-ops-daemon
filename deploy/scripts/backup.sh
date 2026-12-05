#!/usr/bin/env bash
# Backup SQLite DB, checkpoints, and published reports. No credentials included.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DATA_DIR="${AI_LENS_DATA_DIR:-${ROOT_DIR}/data}"
BACKUP_ROOT="${AI_LENS_BACKUP_DIR:-${ROOT_DIR}/backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="${BACKUP_ROOT}/ai-lens-${STAMP}"

mkdir -p "${DEST}"

echo "==> Backing up AI Lens data to ${DEST}"

if [[ -d "${DATA_DIR}" ]]; then
  cp -a "${DATA_DIR}/." "${DEST}/"
fi

# Exclude lock files from restore confusion
rm -f "${DEST}/locks/"*.lock 2>/dev/null || true

tar -C "${BACKUP_ROOT}" -czf "${DEST}.tar.gz" "ai-lens-${STAMP}"
rm -rf "${DEST}"

echo "==> backup written ${DEST}.tar.gz"
echo "Restore: tar -xzf ${DEST}.tar.gz -C ${DATA_DIR} --strip-components=1"
