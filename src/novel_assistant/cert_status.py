"""HTTPS 证书到期检测与续期失败告警。

服务器使用 Let's Encrypt 短期 IP 证书（约 6 天有效），由 certbot timer 自动续期。
这里通过本机 TLS 握手读取 nginx 正在使用的证书，计算剩余有效期；剩余不足时
写告警日志，并在配置了 CERT_ALERT_WEBHOOK 时推送消息（钉钉/企业微信群机器人格式）。
"""

from __future__ import annotations

import logging
import socket
import ssl
import threading
from datetime import datetime, timedelta, timezone

import httpx
from cryptography import x509

logger = logging.getLogger("novel_assistant.cert_status")

WARNING_THRESHOLD = timedelta(days=2)
CRITICAL_THRESHOLD = timedelta(days=1)
CHECK_INTERVAL_SECONDS = 6 * 3600

ALERT_STATUSES = ("warning", "critical", "expired")


def evaluate_cert_expiry(not_after: datetime, now: datetime | None = None) -> dict:
    """根据证书到期时间计算状态与剩余天数。"""
    now = now or datetime.now(timezone.utc)
    if not_after.tzinfo is None:
        not_after = not_after.replace(tzinfo=timezone.utc)
    remaining = not_after - now
    seconds = remaining.total_seconds()
    if seconds <= 0:
        status = "expired"
    elif remaining <= CRITICAL_THRESHOLD:
        status = "critical"
    elif remaining <= WARNING_THRESHOLD:
        status = "warning"
    else:
        status = "ok"
    return {
        "status": status,
        "days_remaining": round(seconds / 86400, 2) if seconds > 0 else 0.0,
        "not_after": not_after.astimezone(timezone.utc).isoformat(),
        "checked_at": now.isoformat(),
    }


def fetch_certificate_not_after(host: str, port: int, timeout: float = 2.0) -> datetime:
    """连接本机 HTTPS 端口并读取服务端证书的到期时间。"""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with context.wrap_socket(sock, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
    if not der:
        raise ValueError("empty certificate")
    cert = x509.load_der_x509_certificate(der)
    not_after = getattr(cert, "not_valid_after_utc", None)
    if not_after is None:
        not_after = cert.not_valid_after.replace(tzinfo=timezone.utc)
    return not_after


def get_certificate_status(
    host: str,
    port: int,
    timeout: float = 2.0,
    now: datetime | None = None,
) -> dict:
    """返回证书状态；没有 HTTPS 或握手失败时返回 unavailable。"""
    try:
        not_after = fetch_certificate_not_after(host, port, timeout)
    except Exception:
        now = now or datetime.now(timezone.utc)
        return {
            "status": "unavailable",
            "days_remaining": None,
            "not_after": None,
            "checked_at": now.isoformat(),
        }
    return evaluate_cert_expiry(not_after, now)


def format_alert_message(status: dict) -> str:
    """把证书状态转成告警文案。"""
    state = status.get("status")
    not_after = status.get("not_after") or "未知时间"
    days = status.get("days_remaining")
    if state == "expired":
        return f"【小说生成助手】HTTPS 证书已过期（{not_after}），请立即检查服务器证书续期。"
    days_text = f"{days:.1f}" if isinstance(days, (int, float)) else "未知"
    if state == "critical":
        return f"【小说生成助手】HTTPS 证书将在约 {days_text} 天后到期（{not_after}），请立即检查服务器 certbot 续期日志。"
    return f"【小说生成助手】HTTPS 证书将在约 {days_text} 天后到期（{not_after}），自动续期可能没有成功，请检查服务器 certbot 续期日志。"


def send_alert_webhook(url: str, message: str, timeout: float = 5.0) -> bool:
    """向钉钉/企业微信群机器人发送文本消息，失败只记日志不抛出。"""
    url = (url or "").strip()
    if not url:
        return False
    payload = {"msgtype": "text", "text": {"content": message}}
    try:
        response = httpx.post(url, json=payload, timeout=timeout)
        if response.status_code >= 400:
            logger.warning("证书告警 webhook 返回 %s", response.status_code)
            return False
        return True
    except Exception as exc:  # pragma: no cover - 网络异常路径
        logger.warning("证书告警 webhook 发送失败：%s", exc)
        return False


class CertWatcher(threading.Thread):
    """后台线程：定时检查证书，到期前告警，状态变化时只提醒一次。"""

    def __init__(
        self,
        host: str,
        port: int,
        webhook_url: str = "",
        interval: float = CHECK_INTERVAL_SECONDS,
    ) -> None:
        super().__init__(daemon=True, name="cert-watcher")
        self.host = host
        self.port = port
        self.webhook_url = webhook_url
        self.interval = interval
        self.stop_event = threading.Event()
        self.last_alert_key = ""

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.check_once()
            except Exception:  # pragma: no cover - 兜底日志
                logger.exception("证书检查失败")
            self.stop_event.wait(self.interval)

    def check_once(self) -> dict:
        status = get_certificate_status(self.host, self.port)
        state = status.get("status")
        if state not in ALERT_STATUSES:
            self.last_alert_key = ""
            return status
        key = f"{state}:{status.get('not_after')}"
        if key == self.last_alert_key:
            return status
        message = format_alert_message(status)
        logger.warning(message)
        if self.webhook_url:
            send_alert_webhook(self.webhook_url, message)
        self.last_alert_key = key
        return status

    def stop(self) -> None:
        self.stop_event.set()
