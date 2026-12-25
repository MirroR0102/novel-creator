#!/usr/bin/env bash
# 备份数据目录。默认备份 /var/lib/novel-assistant 到 /var/backups/novel-assistant。
set -euo pipefail

DATA_DIR="${DATA_DIR:-/var/lib/novel-assistant}"
BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/novel-assistant}"
STAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="${BACKUP_ROOT}/novel-assistant-${STAMP}.tar.gz"

mkdir -p "${BACKUP_ROOT}"
tar -czf "${TARGET}" -C "$(dirname "${DATA_DIR}")" "$(basename "${DATA_DIR}")"
echo "备份完成: ${TARGET}"
