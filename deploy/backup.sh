#!/usr/bin/env bash
# 备份数据目录。默认备份 /var/lib/novel-assistant 到 /var/backups/novel-assistant。
set -euo pipefail

DATA_DIR="${DATA_DIR:-/var/lib/novel-assistant}"
BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/novel-assistant}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
STAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="${BACKUP_ROOT}/novel-assistant-${STAMP}.tar.gz"

mkdir -p "${BACKUP_ROOT}"
tar -czf "${TARGET}" -C "$(dirname "${DATA_DIR}")" "$(basename "${DATA_DIR}")"
echo "备份完成: ${TARGET}"

# 删除超过保留期的旧备份（默认 30 天），避免长期定时备份占满磁盘。
find "${BACKUP_ROOT}" -maxdepth 1 -type f -name 'novel-assistant-*.tar.gz' -mtime "+${RETENTION_DAYS}" -delete || true
