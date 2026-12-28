from typing import Any

PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "requires_base_url": False,
        "models": ["deepseek-chat", "deepseek-reasoner"],
    },
    {
        "id": "qwen",
        "name": "通义千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "requires_base_url": False,
        "models": ["qwen-plus", "qwen-turbo", "qwen-max", "qwen-long"],
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "requires_base_url": False,
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
    },
    {
        "id": "kimi",
        "name": "Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "requires_base_url": False,
        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k", "kimi-k2-0711-preview"],
    },
    {
        "id": "custom",
        "name": "自定义（兼容 OpenAI 接口）",
        "base_url": "",
        "requires_base_url": True,
        "models": [],
    },
]


def get_provider(provider_id: str) -> dict[str, Any] | None:
    for item in PROVIDERS:
        if item["id"] == provider_id:
            return item
    return None


_ALLOWED_URL_SCHEMES = {"http", "https"}


def _validate_base_url(value: str) -> str:
    from urllib.parse import urlparse

    cleaned = value.strip().rstrip("/")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError("接口地址不能包含空白字符")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
        raise ValueError("接口地址需以 http:// 或 https:// 开头，并填写完整域名")
    return cleaned


def resolve_base_url(provider_id: str, base_url: str | None) -> str:
    provider = get_provider(provider_id)
    if provider is None:
        raise ValueError("不支持的服务商")
    if provider["requires_base_url"]:
        if not base_url or not base_url.strip():
            raise ValueError("自定义服务商需要填写接口地址")
        return _validate_base_url(base_url)
    if base_url and base_url.strip():
        return _validate_base_url(base_url)
    return str(provider["base_url"]).rstrip("/")
