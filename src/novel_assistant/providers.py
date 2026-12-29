from typing import Any

from novel_assistant.config import Settings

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
_DEFAULT_PORTS = {"http": 80, "https": 443}
# 只说明「不允许」和「怎么放开」，不回显解析出的 IP 或端口，避免被当成内网探测器。
_PRIVATE_TARGET_MESSAGE = (
    "接口地址指向内网、回环或保留地址，服务器不代为请求；"
    "如果模型网关确实部署在本机或内网，请让管理员把它加入 LLM_ALLOWED_HOSTS 白名单"
)


def _allowlist() -> tuple[set[str], list[Any]]:
    """把白名单环境变量拆成「主机名集合」和「网段列表」。"""
    import ipaddress

    hosts: set[str] = set()
    networks: list[Any] = []
    for entry in Settings().allowed_llm_hosts():
        item = entry.strip().lower()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            hosts.add(item)
    return hosts, networks


def _resolve_ips(host: str, port: int) -> list[Any]:
    """解析域名到 IP 列表；解析失败按地址不可用处理。"""
    import ipaddress
    import socket

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, OSError, UnicodeError):
        raise ValueError("接口地址的域名无法解析，请检查地址是否正确") from None
    ips: list[Any] = []
    for info in infos:
        try:
            ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        except ValueError:
            continue
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise ValueError("接口地址的域名无法解析，请检查地址是否正确")
    return ips


def _is_blocked(ip: Any) -> bool:
    """私网、回环、链路本地、保留、组播、未指定地址都不允许服务器代发请求。"""
    import ipaddress

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_multicast or not ip.is_global


def _ensure_target_allowed(host: str, port: int) -> None:
    hosts, networks = _allowlist()
    name = host.strip().lower().strip("[]").rstrip(".")
    if name in hosts or f"{name}:{port}" in hosts:
        return
    for ip in _resolve_ips(name, port):
        if str(ip) in hosts or any(ip.version == net.version and ip in net for net in networks):
            continue
        if _is_blocked(ip):
            raise ValueError(_PRIVATE_TARGET_MESSAGE)


def ensure_outbound_url_allowed(url: str) -> str:
    """校验一个服务器即将请求的完整地址；不允许时抛 ValueError（消息可直接给用户看）。

    自定义接口地址、以及每次重定向后的目标地址都要过这一关，避免 302 跳到内网绕过校验。
    """
    from urllib.parse import urlparse

    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_URL_SCHEMES or not parsed.hostname:
        raise ValueError("接口地址需以 http:// 或 https:// 开头，并填写完整域名")
    try:
        port = parsed.port or _DEFAULT_PORTS[scheme]
    except ValueError:
        raise ValueError("接口地址的端口不正确") from None
    _ensure_target_allowed(parsed.hostname, port)
    return url


def _validate_base_url(value: str) -> str:
    from urllib.parse import urlparse

    cleaned = value.strip().rstrip("/")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError("接口地址不能包含空白字符")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
        raise ValueError("接口地址需以 http:// 或 https:// 开头，并填写完整域名")
    if parsed.username or parsed.password:
        raise ValueError("接口地址不能包含用户名或密码")
    ensure_outbound_url_allowed(cleaned)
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
