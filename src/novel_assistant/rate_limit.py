from __future__ import annotations

import threading
import time
from collections.abc import Callable

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
# 记录的 key 数量超过这个值时清理已过期的 key，避免长期运行时内存一直增长。
PRUNE_THRESHOLD = 1000
# 注册按 IP 限制：每小时最多 10 次（原来 30 次/小时）。
REGISTER_MAX_ATTEMPTS = 10
REGISTER_WINDOW_SECONDS = 60 * 60


class LoginRateLimiter:
    """按（客户端 IP, 用户名）统计登录失败次数。

    数据只保存在当前进程内存中，服务重启后清零；适合当前单进程部署。
    """

    def __init__(
        self,
        max_failures: int = LOGIN_MAX_FAILURES,
        window_seconds: float = LOGIN_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        kept = [stamp for stamp in self._failures.get(key, []) if stamp > cutoff]
        if kept:
            self._failures[key] = kept
        else:
            self._failures.pop(key, None)
        return kept

    def _prune_expired(self, now: float) -> None:
        cutoff = now - self.window_seconds
        stale = [key for key, stamps in self._failures.items() if not stamps or stamps[-1] <= cutoff]
        for key in stale:
            self._failures.pop(key, None)

    def retry_after(self, key: str) -> int:
        """返回还需等待的秒数；0 表示未被限制。"""
        with self._lock:
            now = self._clock()
            if len(self._failures) >= PRUNE_THRESHOLD:
                self._prune_expired(now)
            kept = self._prune(key, now)
            if len(kept) < self.max_failures:
                return 0
            return max(1, int(self.window_seconds - (now - kept[0])) + 1)

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            if len(self._failures) >= PRUNE_THRESHOLD:
                self._prune_expired(now)
            kept = self._prune(key, now)
            kept.append(now)
            self._failures[key] = kept[-self.max_failures :]

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


class SqliteRateLimiter:
    """把失败 / 尝试计数落进 SQLite 的限流器，重启后不会清零。

    每次失败记一行（命名空间 + key + 发生时间），窗口外的行在读写时顺手清掉；
    接口与 LoginRateLimiter 保持一致，路由层不需要区分实现。
    仍然是单进程架构，不引入额外服务。
    """

    def __init__(
        self,
        engine,
        namespace: str,
        *,
        max_failures: int = LOGIN_MAX_FAILURES,
        window_seconds: float = LOGIN_WINDOW_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.namespace = namespace
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._engine = engine
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "CREATE TABLE IF NOT EXISTS rate_limit_hits ("
                " bucket VARCHAR(64) NOT NULL,"
                " key VARCHAR(200) NOT NULL,"
                " hit_at REAL NOT NULL)"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_rate_limit_hits_key ON rate_limit_hits (bucket, key, hit_at)"
            )

    def retry_after(self, key: str) -> int:
        """返回还需等待的秒数；0 表示未被限制。"""
        with self._lock:
            now = self._clock()
            cutoff = now - self.window_seconds
            with self._engine.begin() as conn:
                conn.exec_driver_sql(
                    "DELETE FROM rate_limit_hits WHERE bucket = ? AND hit_at <= ?",
                    (self.namespace, cutoff),
                )
                rows = conn.exec_driver_sql(
                    "SELECT hit_at FROM rate_limit_hits WHERE bucket = ? AND key = ? AND hit_at > ?"
                    " ORDER BY hit_at",
                    (self.namespace, key, cutoff),
                ).fetchall()
            if len(rows) < self.max_failures:
                return 0
            return max(1, int(self.window_seconds - (now - float(rows[0][0]))) + 1)

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            with self._engine.begin() as conn:
                conn.exec_driver_sql(
                    "INSERT INTO rate_limit_hits (bucket, key, hit_at) VALUES (?, ?, ?)",
                    (self.namespace, key, now),
                )
                # 只保留窗口内、且最多 max_failures 条，避免表无限增长。
                conn.exec_driver_sql(
                    "DELETE FROM rate_limit_hits WHERE bucket = ? AND hit_at <= ?",
                    (self.namespace, now - self.window_seconds),
                )
                conn.exec_driver_sql(
                    "DELETE FROM rate_limit_hits WHERE bucket = ? AND key = ? AND rowid NOT IN ("
                    " SELECT rowid FROM rate_limit_hits WHERE bucket = ? AND key = ?"
                    " ORDER BY hit_at DESC LIMIT ?)",
                    (self.namespace, key, self.namespace, key, self.max_failures),
                )

    def reset(self, key: str) -> None:
        with self._lock, self._engine.begin() as conn:
            conn.exec_driver_sql(
                "DELETE FROM rate_limit_hits WHERE bucket = ? AND key = ?", (self.namespace, key)
            )

    def clear(self) -> None:
        with self._lock, self._engine.begin() as conn:
            conn.exec_driver_sql(
                "DELETE FROM rate_limit_hits WHERE bucket = ?", (self.namespace,)
            )
