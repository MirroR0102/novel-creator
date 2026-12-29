from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def stream_key(folder: Path, agent_id: str) -> str:
    """一个对话（小说目录 + 智能体）对应的事件通道键。"""
    return f"{Path(folder).resolve()}::{agent_id}"


@dataclass
class _Channel:
    turn_id: str
    progress: str = "正在生成…"
    partial: str = ""
    subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = field(default_factory=list)


class StreamBroker:
    """进程内的对话事件广播：后台生成线程发布，SSE 接口订阅。

    只保留正在生成中的对话通道；生成结束（done/error）时立即删除通道并通知订阅者。
    新订阅者如果拿不到通道，会收到 idle，页面随即回退到读取对话记录。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._channels: dict[str, _Channel] = {}

    def open(self, key: str, turn_id: str) -> None:
        with self._lock:
            self._channels[key] = _Channel(turn_id=turn_id)

    def active(self, key: str) -> bool:
        with self._lock:
            return key in self._channels

    def publish(self, key: str, event: dict[str, Any]) -> None:
        payload = dict(event)
        kind = str(payload.get("type") or "")
        with self._lock:
            channel = self._channels.get(key)
            if channel is None:
                return
            if kind == "progress":
                channel.progress = str(payload.get("text") or "")
            elif kind == "delta":
                channel.partial += str(payload.get("text") or "")
            subscribers = list(channel.subscribers)
            if kind in {"done", "error", "cancelled"}:
                self._channels.pop(key, None)
                channel.subscribers.clear()
        for loop, queue in subscribers:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
            except RuntimeError:
                # 事件循环已关闭（客户端断开或服务退出），忽略这条事件。
                continue

    def subscribe(self, key: str) -> tuple[dict[str, Any] | None, asyncio.Queue | None]:
        """订阅某个对话的事件；返回 (快照事件, 队列)，没有正在生成的通道时返回 (None, None)。"""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        with self._lock:
            channel = self._channels.get(key)
            if channel is None:
                return None, None
            channel.subscribers.append((loop, queue))
            snapshot = {
                "type": "snapshot",
                "turn_id": channel.turn_id,
                "progress": channel.progress,
                "partial": channel.partial,
            }
            return snapshot, queue

    def unsubscribe(self, key: str, queue: asyncio.Queue) -> None:
        with self._lock:
            channel = self._channels.get(key)
            if channel is not None:
                channel.subscribers = [(loop, item) for loop, item in channel.subscribers if item is not queue]
