from __future__ import annotations

import json
from typing import Any, Iterator
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy.orm import Session

from novel_assistant.crypto import decrypt_text
from novel_assistant.models import LlmSettings
from novel_assistant.providers import ensure_outbound_url_allowed, get_provider, resolve_base_url

TIMEOUT = 90.0
MAX_REDIRECTS = 3
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}

# 某些 HTTP 代理在无法解析上游域名时会返回 502/503/504，并带上连接失败的文字；
# 这类响应说明是接口地址不可达，而不是服务商暂时故障。
_CONNECT_FAILURE_HINTS = (
    "connect failed",
    "connection refused",
    "connection reset",
    "connection timed out",
    "getaddrinfo",
    "name or service not known",
    "temporary failure in name resolution",
    "no such host",
    "不知道这样的主机",
    "无法连接",
    "域名解析",
)


class LlmError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class TurnCancelled(Exception):
    """用户主动停止这一轮生成：不是错误，调用方按「已取消」收尾。"""


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _candidate_urls(base_url: str, path: str) -> list[str]:
    base = base_url.rstrip("/")
    urls = [f"{base}/{path.lstrip('/')}"]
    if not base.endswith("/v1"):
        urls.append(f"{base}/v1/{path.lstrip('/')}")
    return urls


def _error_text(payload: Any) -> str:
    if isinstance(payload, dict):
        error = payload.get("error", payload)
        if isinstance(error, dict):
            parts = [str(error.get("message") or ""), str(error.get("code") or ""), str(error.get("type") or "")]
            return " ".join(part for part in parts if part)
        return str(error)
    return str(payload)


def classify_http_error(status_code: int, payload: Any, *, context: str) -> LlmError:
    text = _error_text(payload).lower()
    if status_code in {401, 403} or any(token in text for token in ("invalid_api_key", "incorrect api key", "unauthorized", "authentication", "invalid key")):
        return LlmError("invalid_key", "API Key 不正确或没有权限")
    if any(token in text for token in ("model_not_found", "model not found", "does not exist", "invalid model", "unknown model", "模型")):
        return LlmError("invalid_model", "模型名不正确或当前 Key 不能使用该模型")
    if status_code == 404 and context == "chat":
        return LlmError("invalid_model", "模型名不正确或当前 Key 不能使用该模型")
    if status_code == 404:
        return LlmError("invalid_base_url", "接口地址不正确或无法访问")
    if status_code in {502, 503, 504} and (
        not text.strip() or any(hint in text for hint in _CONNECT_FAILURE_HINTS)
    ):
        return LlmError("invalid_base_url", "接口地址不正确或无法访问")
    if status_code >= 500:
        return LlmError("provider_error", "服务商暂时不可用，请稍后重试")
    return LlmError("provider_error", "连通测试失败，请检查地址、模型名和 API Key")


def _allowed_url(url: str) -> str:
    """发请求前校验目标地址；内网/回环/保留地址直接按地址问题报错。"""
    try:
        return ensure_outbound_url_allowed(url)
    except ValueError as exc:
        raise LlmError("invalid_base_url", str(exc)) from None


def _redirect_target(current: str, location: str) -> str:
    """校验重定向目标：只允许同主机跳转（如 http→https），每一跳都重新做地址校验。"""
    target = urljoin(current, location)
    current_host = (urlparse(current).hostname or "").lower()
    target_host = (urlparse(target).hostname or "").lower()
    if not target_host or target_host != current_host:
        raise LlmError("invalid_base_url", "接口地址被重定向到其他站点，已拒绝代发请求")
    return _allowed_url(target)


def _send(
    client: httpx.Client,
    method: str,
    url: str,
    api_key: str,
    json_body: dict[str, Any] | None,
) -> httpx.Response:
    """发一次请求，遇到重定向时手动逐跳跟随（httpx 的自动跟随会跳过地址校验）。"""
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        response = client.request(method, current, headers=_headers(api_key), json=json_body)
        location = response.headers.get("location")
        if response.status_code not in _REDIRECT_STATUSES or not location:
            return response
        response.read()
        current = _redirect_target(current, location)
    raise LlmError("invalid_base_url", "接口地址跳转次数过多，请检查地址是否正确")


def _request(method: str, urls: list[str], api_key: str, json_body: dict[str, Any] | None = None) -> tuple[int, Any, str]:
    last_connect_error: Exception | None = None
    last_response: tuple[int, Any, str] | None = None
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
            for url in urls:
                try:
                    response = _send(client, method, _allowed_url(url), api_key, json_body)
                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol, httpx.InvalidURL) as exc:
                    last_connect_error = exc
                    continue
                except httpx.TimeoutException as exc:
                    raise LlmError("timeout", "模型响应超时，请稍后重试或换用更快的模型") from exc
                payload: Any
                try:
                    payload = response.json()
                except ValueError:
                    payload = {"message": response.text}
                last_response = (response.status_code, payload, url)
                if response.status_code != 404:
                    return last_response
    except LlmError:
        raise
    except httpx.HTTPError as exc:
        raise LlmError("invalid_base_url", "接口地址不正确或无法访问") from exc

    if last_response is not None:
        return last_response
    raise LlmError("invalid_base_url", "接口地址不正确或无法访问") from last_connect_error


def list_remote_models(base_url: str, api_key: str) -> list[str]:
    status, payload, _url = _request("GET", _candidate_urls(base_url, "models"), api_key)
    if status >= 400:
        raise classify_http_error(status, payload, context="models")
    data = payload.get("data") if isinstance(payload, dict) else None
    models: list[str] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("id"):
                models.append(str(item["id"]))
            elif isinstance(item, str):
                models.append(item)
    if not models:
        raise LlmError("provider_error", "服务商没有返回可用模型列表")
    return models


def test_chat(base_url: str, api_key: str, model: str) -> None:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 8,
        "temperature": 0,
    }
    status, payload, _url = _request("POST", _candidate_urls(base_url, "chat/completions"), api_key, body)
    if status >= 400:
        raise classify_http_error(status, payload, context="chat")
    if not isinstance(payload, dict) or not payload.get("choices"):
        raise LlmError("provider_error", "服务商返回了无法识别的测试结果")


def chat_complete(base_url: str, api_key: str, model: str, messages: list[dict[str, str]], **kwargs: Any) -> str:
    body: dict[str, Any] = {"model": model, "messages": messages}
    body.update(kwargs)
    status, payload, _url = _request("POST", _candidate_urls(base_url, "chat/completions"), api_key, body)
    if status >= 400:
        raise classify_http_error(status, payload, context="chat")
    try:
        return str(payload["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise LlmError("provider_error", "服务商返回了无法识别的回复") from exc


def _stream_delta(payload: Any) -> str:
    """从一条流式响应的 JSON 里取出文本增量；取不到返回空字符串。"""
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    choice = choices[0]
    if not isinstance(choice, dict):
        return ""
    delta = choice.get("delta")
    if isinstance(delta, dict) and isinstance(delta.get("content"), str):
        return delta["content"]
    message = choice.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    text = choice.get("text")
    return text if isinstance(text, str) else ""


def _decode_stream_error(status_code: int, raw: str) -> LlmError:
    try:
        payload: Any = json.loads(raw)
    except ValueError:
        payload = {"message": raw}
    return classify_http_error(status_code, payload, context="chat")


def chat_complete_stream(
    base_url: str, api_key: str, model: str, messages: list[dict[str, str]], **kwargs: Any
) -> Iterator[str]:
    """流式调用模型，逐段产出文本增量。

    服务商不支持流式（忽略 stream 直接返回 JSON）时整段产出一次；
    流式接口返回 400 且提示不支持 stream 时退回普通一次性调用。
    """
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": True}
    body.update(kwargs)
    urls = _candidate_urls(base_url, "chat/completions")
    last_connect_error: Exception | None = None
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
            for url in urls:
                current = _allowed_url(url)
                try:
                    for _hop in range(MAX_REDIRECTS + 1):
                        with client.stream("POST", current, headers=_headers(api_key), json=body) as response:
                            location = response.headers.get("location")
                            if response.status_code in _REDIRECT_STATUSES and location:
                                response.read()
                                current = _redirect_target(current, location)
                                continue
                            if response.status_code == 404 and url != urls[-1]:
                                response.read()
                                break
                            if response.status_code >= 400:
                                raw = response.read().decode("utf-8", errors="replace")
                                error = _decode_stream_error(response.status_code, raw)
                                if response.status_code == 400 and "stream" in raw.lower():
                                    yield chat_complete(base_url, api_key, model, messages, **kwargs)
                                    return
                                raise error
                            content_type = (response.headers.get("content-type") or "").lower()
                            if "text/event-stream" not in content_type:
                                # 服务商忽略了 stream，按普通 JSON 响应解析整段内容。
                                raw = response.read().decode("utf-8", errors="replace")
                                try:
                                    payload: Any = json.loads(raw)
                                except ValueError as exc:
                                    raise LlmError("provider_error", "服务商返回了无法识别的回复") from exc
                                if isinstance(payload, dict) and payload.get("error") and not payload.get("choices"):
                                    raise classify_http_error(400, payload, context="chat")
                                try:
                                    content = str(payload["choices"][0]["message"]["content"])
                                except (KeyError, IndexError, TypeError) as exc:
                                    raise LlmError("provider_error", "服务商返回了无法识别的回复") from exc
                                yield content
                                return
                            for line in response.iter_lines():
                                line = line.strip()
                                if not line.startswith("data:"):
                                    continue
                                data = line[5:].strip()
                                if not data or data == "[DONE]":
                                    if data == "[DONE]":
                                        break
                                    continue
                                try:
                                    payload = json.loads(data)
                                except ValueError:
                                    continue
                                if isinstance(payload, dict) and payload.get("error") and not payload.get("choices"):
                                    raise classify_http_error(500, payload, context="chat")
                                piece = _stream_delta(payload)
                                if piece:
                                    yield piece
                            return
                    else:
                        raise LlmError("invalid_base_url", "接口地址跳转次数过多，请检查地址是否正确")
                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol, httpx.InvalidURL) as exc:
                    last_connect_error = exc
                    continue
    except LlmError:
        raise
    except httpx.TimeoutException as exc:
        raise LlmError("timeout", "模型响应超时，请稍后重试或换用更快的模型") from exc
    except httpx.HTTPError as exc:
        raise LlmError("invalid_base_url", "接口地址不正确或无法访问") from exc
    raise LlmError("invalid_base_url", "接口地址不正确或无法访问") from last_connect_error


def resolve_runtime_config(
    *,
    provider: str | None,
    api_key: str | None,
    base_url: str | None,
    model: str | None,
    saved: LlmSettings | None,
    fernet,
    allow_saved_key: bool = False,
) -> tuple[str, str, str, str]:
    resolved_provider = (provider or (saved.provider if saved else "")).strip()
    if not resolved_provider:
        raise LlmError("not_configured", "请先选择服务商并保存 API Key")
    if get_provider(resolved_provider) is None:
        raise LlmError("invalid_provider", "不支持的服务商")

    resolved_key = (api_key or "").strip()
    if not resolved_key and allow_saved_key and saved is not None and (saved.api_key_encrypted or "").strip():
        try:
            resolved_key = decrypt_text(fernet, saved.api_key_encrypted).strip()
        except ValueError as exc:
            raise LlmError("invalid_key", "请填写 API Key") from exc
    if not resolved_key:
        raise LlmError("invalid_key", "请填写 API Key")

    # 切换服务商时不沿用旧服务商的地址和模型名，避免把请求发到旧地址或带错模型。
    same_provider = saved is not None and saved.provider == resolved_provider
    try:
        resolved_base = resolve_base_url(
            resolved_provider,
            base_url or (saved.base_url if same_provider else None),
        )
    except ValueError as exc:
        raise LlmError("invalid_base_url", str(exc)) from exc

    resolved_model = (model or (saved.model if same_provider else "")).strip()
    return resolved_provider, resolved_key, resolved_base, resolved_model


def ensure_llm_ready(db: Session, fernet, user_id: str) -> LlmSettings | None:
    saved = db.get(LlmSettings, user_id)
    own_key = False
    if saved is not None and (saved.api_key_encrypted or "").strip():
        try:
            own_key = bool(decrypt_text(fernet, saved.api_key_encrypted).strip())
        except ValueError:
            own_key = False
    from novel_assistant.trial_llm import quota_exhausted, trial_enabled, user_prefers_trial

    prefers_trial = user_prefers_trial(db, user_id)
    if own_key and not (trial_enabled() and prefers_trial):
        if saved is None or not (saved.model or "").strip():
            raise LlmError("not_configured", "请先保存大模型设置")
        return saved

    if trial_enabled():
        if quota_exhausted(db, user_id):
            from novel_assistant.trial_llm import QUOTA_MESSAGE

            raise LlmError("trial_quota_exceeded", QUOTA_MESSAGE)
        return None
    raise LlmError("not_configured", "请先保存大模型设置")


def complete_for_user(
    db: Session,
    fernet,
    user_id: str,
    messages: list[dict[str, str]],
    *,
    on_delta=None,
    should_stop=None,
    **kwargs: Any,
) -> str:
    """调用用户保存的模型。传入 on_delta 时改为流式调用，每收到一段增量就回调一次。

    should_stop 是可选的「是否已被用户停止」判断：流式调用时每收到一段就检查一次，
    命中后抛出 TurnCancelled，让本轮尽快收尾；非流式调用只能在请求前后检查。
    """
    saved = ensure_llm_ready(db, fernet, user_id)
    using_trial = saved is None
    if using_trial:
        from novel_assistant.trial_llm import TRIAL_BASE_URL, TRIAL_MODEL, trial_api_key

        encrypted = ""
        base_url = TRIAL_BASE_URL
        model = TRIAL_MODEL
        api_key = trial_api_key()
        if not api_key:
            raise LlmError("not_configured", "请先保存大模型设置")
    else:
        encrypted = saved.api_key_encrypted
        base_url = saved.base_url
        model = saved.model
        api_key = ""
    # 只读取完配置就结束这次查询事务、把连接还给连接池：生成可能持续很久，
    # 不能让后台线程在整个生成期间一直占着数据库连接。
    if db is not None and db.in_transaction():
        db.rollback()
    if not using_trial:
        api_key = decrypt_text(fernet, encrypted)
    else:
        from novel_assistant.trial_llm import message_chars, reserve_trial_call

        reserve_trial_call(db, user_id, message_chars(messages))
    if should_stop is not None and should_stop():
        raise TurnCancelled()
    if on_delta is None:
        result = chat_complete(base_url, api_key, model, messages, **kwargs)
        if should_stop is not None and should_stop():
            raise TurnCancelled()
        if using_trial:
            from novel_assistant.trial_llm import add_trial_output_chars

            add_trial_output_chars(db, user_id, len(result or ""))
        return result
    parts: list[str] = []
    for piece in chat_complete_stream(base_url, api_key, model, messages, **kwargs):
        if should_stop is not None and should_stop():
            raise TurnCancelled()
        if piece:
            parts.append(piece)
            on_delta(piece)
    result = "".join(parts)
    if using_trial:
        from novel_assistant.trial_llm import add_trial_output_chars

        add_trial_output_chars(db, user_id, len(result))
    return result
