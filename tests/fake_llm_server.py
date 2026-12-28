from __future__ import annotations

import json
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any
from urllib.parse import urlparse


class FakeLlmState:
    def __init__(self) -> None:
        self.valid_key = "sk-fake-" + secrets.token_hex(8)
        self.models = ["fake-chat", "fake-chat-mini"]
        # 流式响应配置：测试可调整分段大小、每段延时，或让服务端忽略 stream 退回 JSON。
        self.stream_chunk_size = 8
        self.stream_delay = 0.0
        self.ignore_stream = False
        self.stream_requests = 0

    def reset_stream(self) -> None:
        self.stream_chunk_size = 8
        self.stream_delay = 0.0
        self.ignore_stream = False
        self.stream_requests = 0


STATE = FakeLlmState()


class FakeLlmHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _auth_key(self) -> str:
        header = self.headers.get("Authorization", "")
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return ""

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/")
        if path not in {"/models", "/v1/models"}:
            self._send(404, {"error": {"message": "not found"}})
            return
        if self._auth_key() != STATE.valid_key:
            self._send(401, {"error": {"message": "invalid api key", "code": "invalid_api_key"}})
            return
        self._send(200, {"data": [{"id": name} for name in STATE.models]})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/")
        if path not in {"/chat/completions", "/v1/chat/completions"}:
            self._send(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        payload = json.loads(raw.decode("utf-8") or "{}")
        if self._auth_key() != STATE.valid_key:
            self._send(401, {"error": {"message": "invalid api key", "code": "invalid_api_key"}})
            return
        model = payload.get("model")
        if model not in STATE.models:
            self._send(404, {"error": {"message": f"model {model} not found", "code": "model_not_found"}})
            return
        content = _fake_reply(payload.get("messages") or [])
        if payload.get("stream") and not STATE.ignore_stream:
            self._send_stream(content)
            return
        self._send(
            200,
            {
                "choices": [
                    {"message": {"role": "assistant", "content": content}},
                ]
            },
        )

    def _send_stream(self, content: str) -> None:
        """按 SSE 格式分段返回内容，模拟服务商的流式接口。"""
        STATE.stream_requests += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        size = max(1, int(STATE.stream_chunk_size))
        for start in range(0, len(content), size):
            piece = content[start : start + size]
            chunk = {"choices": [{"delta": {"content": piece}}]}
            self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.flush()
            if STATE.stream_delay:
                time.sleep(STATE.stream_delay)
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


def _joined_messages(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for item in messages:
        if isinstance(item, dict):
            parts.append(str(item.get("content") or ""))
    return "\n".join(parts)


def _last_user(messages: list[dict[str, Any]]) -> str:
    for item in reversed(messages):
        if isinstance(item, dict) and item.get("role") == "user":
            return str(item.get("content") or "")
    return _joined_messages(messages)


def _system_text(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for item in messages:
        if isinstance(item, dict) and item.get("role") == "system":
            parts.append(str(item.get("content") or ""))
    return "\n".join(parts)


def _fake_reply(messages: list[dict[str, Any]]) -> str:
    joined = _joined_messages(messages)
    user_text = _last_user(messages)
    system = _system_text(messages)
    if user_text.strip() == "ping":
        return "pong"
    if "请为自建子智能体生成提示词" in joined:
        return "你是「时间线」子智能体，负责整理各章时间线，发现时间冲突后写回共享资料并登记改动。"
    spoken = user_text.split("用户说：")[-1] if "用户说：" in user_text else user_text
    if "请给出调度计划" in user_text:
        agents: list[str] = []
        if "审稿" in spoken:
            agents = ["review"]
        elif "设计主角" in spoken and "第一章" in spoken:
            agents = ["characters", "chapters"]
        elif "大纲" in spoken:
            agents = ["outline"]
        elif "时间线" in spoken:
            agents = ["timeline"]
        return json.dumps({"agents": agents, "reason": "按用户需求安排子智能体"}, ensure_ascii=False)
    if "请汇总各子智能体的结果" in user_text:
        return "已按你的要求完成调度，相关共享文件已经更新。"
    if "你是「大纲」" in system:
        return json.dumps(
            {
                "reply": "大纲已写好。",
                "writes": [
                    {
                        "path": "大纲.md",
                        "content": "# 大纲\n\n主线：林夏踏上星河旅途。\n第一章：启程。\n",
                        "summary": "写入全书大纲和第一章安排",
                    }
                ],
            },
            ensure_ascii=False,
        )
    if "你是「人物设定」" in system:
        name = "苏晚" if "苏晚" in user_text else "林夏"
        return json.dumps(
            {
                "reply": f"人物设定已更新，主角是{name}。",
                "writes": [
                    {
                        "path": "人物设定.md",
                        "content": f"# 人物设定\n\n主角：{name}，性格冷静。\n",
                        "summary": f"写入主角{name}的设定",
                    }
                ],
            },
            ensure_ascii=False,
        )
    if "你是「分章节写作」" in system:
        name = "苏晚" if "苏晚" in joined else "林夏"
        spoken = user_text.split("用户说：")[-1] if "用户说：" in user_text else user_text
        match = re.search(r"第([0-9一二三四五六七八九十百两]+)章", spoken)
        if match:
            chapter = f"第{match.group(1)}章"
        elif "续写" in spoken:
            chapter = "第二章"
        else:
            chapter = "第一章"
        path = f"章节/{chapter}.md"
        return json.dumps(
            {
                "reply": f"{chapter}已写好，主角是{name}。",
                "writes": [
                    {
                        "path": path,
                        "content": f"# {chapter}\n\n{name}站在星港，准备出发。\n",
                        "summary": f"写入{chapter}，主角为{name}",
                    }
                ],
            },
            ensure_ascii=False,
        )
    if "你是「审稿」" in system:
        issues = []
        if "林夏" in joined and "张三" in joined:
            issues.append("人物设定中的主角是林夏，但章节正文写成了张三，前后矛盾。")
        reply = "；".join(issues) if issues else "未发现明显矛盾。"
        return json.dumps({"reply": reply, "writes": []}, ensure_ascii=False)
    if "你是「时间线」" in system:
        return json.dumps(
            {
                "reply": "时间线已整理。",
                "writes": [
                    {
                        "path": "章节/目录.md",
                        "content": "# 章节目录\n\n第一章发生在星历元年春。\n",
                        "summary": "补记第一章时间",
                    }
                ],
            },
            ensure_ascii=False,
        )
    return json.dumps({"reply": "已收到。", "writes": []}, ensure_ascii=False)


class FakeLlmServer:
    def __init__(self) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlmHandler)
        self._thread = Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
