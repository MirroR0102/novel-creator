#!/usr/bin/env bash
# 备份数据目录。默认备份 /var/lib/novel-assistant 到 /var/backups/novel-assistant。
#
# 数据库是 WAL 模式且服务一直在跑，直接 tar 运行中的 app.db 可能拿到写了一半的
# 快照。所以先把其它文件按原结构放进暂存目录，再用 sqlite 的一致性备份
# （sqlite3 的 VACUUM INTO，或 Python 的 sqlite3 backup API）生成 app.db，
# 最后整目录打包。备份目录、保留策略和文件名格式保持不变。
set -euo pipefail

DATA_DIR="${DATA_DIR:-/var/lib/novel-assistant}"
BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/novel-assistant}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
DB_NAME="${DB_NAME:-app.db}"
PYTHON="${PYTHON:-/opt/novel-assistant/.venv/bin/python3}"
STAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="${BACKUP_ROOT}/novel-assistant-${STAMP}.tar.gz"
BASE="$(basename "${DATA_DIR}")"

if [ ! -d "${DATA_DIR}" ]; then
  echo "备份失败：数据目录不存在 ${DATA_DIR}" >&2
  exit 1
fi

mkdir -p "${BACKUP_ROOT}"
STAGE="$(mktemp -d)"
cleanup() { rm -rf "${STAGE}"; }
trap cleanup EXIT

# 1) 除数据库（含 -wal/-shm/-journal）外的内容原样摆到暂存目录。
tar -cf - -C "$(dirname "${DATA_DIR}")" \
  --exclude="${BASE}/${DB_NAME}" \
  --exclude="${BASE}/${DB_NAME}-wal" \
  --exclude="${BASE}/${DB_NAME}-shm" \
  --exclude="${BASE}/${DB_NAME}-journal" \
  "${BASE}" | tar -xf - -C "${STAGE}"

# 2) 用一致性快照替换运行中的数据库文件。
if [ -f "${DATA_DIR}/${DB_NAME}" ]; then
  SNAPSHOT="${STAGE}/${BASE}/${DB_NAME}"
  if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "${DATA_DIR}/${DB_NAME}" "VACUUM INTO '${SNAPSHOT}'"
  elif [ -x "${PYTHON}" ]; then
    "${PYTHON}" - "${DATA_DIR}/${DB_NAME}" "${SNAPSHOT}" <<'PY'
import sqlite3
import sys

source = sqlite3.connect(sys.argv[1])
target = sqlite3.connect(sys.argv[2])
with target:
    source.backup(target)
target.close()
source.close()
PY
  else
    echo "备份失败：找不到 sqlite3 或 python，无法生成一致的数据库快照" >&2
    exit 1
  fi
fi

# 3) 打包暂存目录，文件名与以前一致。
tar -czf "${TARGET}" -C "${STAGE}" "${BASE}"
echo "备份完成: ${TARGET}"

# 删除超过保留期的旧备份（默认 30 天），避免长期定时备份占满磁盘。
find "${BACKUP_ROOT}" -maxdepth 1 -type f -name 'novel-assistant-*.tar.gz' -mtime "+${RETENTION_DAYS}" -delete || true
