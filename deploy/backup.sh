#!/usr/bin/env bash
# 备份数据目录。默认备份 /var/lib/novel-assistant 到 /var/backups/novel-assistant。
#
# 数据库是 WAL 模式且服务一直在跑，直接 tar 运行中的 app.db 可能拿到写了一半的
# 快照。所以先把其它文件按原结构放进暂存目录，再用 sqlite 的一致性备份
# （sqlite3 的 VACUUM INTO，或 Python 的 sqlite3 backup API）生成 app.db，
# 最后整目录打包。备份目录、保留策略和文件名格式保持不变。
#
# 密钥不进备份：DATA_DIR 下的 .encryption_key / .jwt_secret 能解开所有用户已存的
# API Key，一旦随备份外流就等于泄露全部密钥。生产环境这两个密钥通常改由
# /etc/novel-assistant.env 提供（本就不会进数据目录备份），但开发/测试环境或早期
# 部署里可能已经落在数据目录，所以这里两种位置都按文件名排除，并在打包后复查
# 产物，确认没有漏网的密钥才保留备份。密钥请单独备份，见部署说明第 6 节。
# 只收紧备份目录与备份文件的权限；DATA_DIR 的属主和权限一律不动，www-data 照常读写。
set -euo pipefail

DATA_DIR="${DATA_DIR:-/var/lib/novel-assistant}"
BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/novel-assistant}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
DB_NAME="${DB_NAME:-app.db}"
PYTHON="${PYTHON:-/opt/novel-assistant/.venv/bin/python3}"
STAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="${BACKUP_ROOT}/novel-assistant-${STAMP}.tar.gz"
BASE="$(basename "${DATA_DIR}")"

# 备份产物只给管理员看：新建文件默认 600，目录默认 700。
umask 077

if [ ! -d "${DATA_DIR}" ]; then
  echo "备份失败：数据目录不存在 ${DATA_DIR}" >&2
  exit 1
fi

mkdir -p -m 700 "${BACKUP_ROOT}"
chmod 700 "${BACKUP_ROOT}"
STAGE="$(mktemp -d)"
LIST="$(mktemp)"
cleanup() { rm -rf "${STAGE}"; rm -f "${LIST}"; }
trap cleanup EXIT

# 1) 除数据库（含 -wal/-shm/-journal）和密钥外的内容原样摆到暂存目录。
#    密钥按文件名排除：无论它在数据目录还是子目录里都不会被打进备份。
tar -cf - -C "$(dirname "${DATA_DIR}")" \
  --exclude="${BASE}/${DB_NAME}" \
  --exclude="${BASE}/${DB_NAME}-wal" \
  --exclude="${BASE}/${DB_NAME}-shm" \
  --exclude="${BASE}/${DB_NAME}-journal" \
  --exclude="${BASE}/.encryption_key" \
  --exclude="${BASE}/.jwt_secret" \
  --exclude='.encryption_key' \
  --exclude='.jwt_secret' \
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

# 3) 打包暂存目录，文件名与以前一致，权限收紧到仅管理员可读。
tar -czf "${TARGET}" -C "${STAGE}" "${BASE}"
chmod 600 "${TARGET}"

# 4) 复查产物：只要还带着密钥文件名就删掉这次备份并报错，宁可没有备份也不留隐患。
tar -tzf "${TARGET}" > "${LIST}"
if grep -Eq '(^|/)\.(encryption_key|jwt_secret)$' "${LIST}"; then
  rm -f "${TARGET}"
  echo "备份失败：备份产物里含密钥文件（.encryption_key / .jwt_secret），已删除该备份" >&2
  exit 1
fi
echo "备份完成: ${TARGET}"

# 删除超过保留期的旧备份（默认 30 天），避免长期定时备份占满磁盘。
find "${BACKUP_ROOT}" -maxdepth 1 -type f -name 'novel-assistant-*.tar.gz' -mtime "+${RETENTION_DAYS}" -delete || true
