from __future__ import annotations

import threading
import time
from collections.abc import Callable

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60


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

    def retry_after(self, key: str) -> int:
        """返回还需等待的秒数；0 表示未被限制。"""
        with self._lock:
            now = self._clock()
            kept = self._prune(key, now)
            if len(kept) < self.max_failures:
                return 0
            return max(1, int(self.window_seconds - (now - kept[0])) + 1)

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            kept = self._prune(key, now)
            kept.append(now)
            self._failures[key] = kept[-self.max_failures :]

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()
