from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)

NOTIFY_TO = os.environ.get("REVIEW_NOTIFY_EMAIL", "2326995887@qq.com").strip()


def send_review_notice(*, name: str, role: str, prompt: str, publisher: str, reason: str) -> bool:
    """自动审查未通过时通知管理员。没有发信配置时跳过，不影响待审核记录。"""
    user = (os.environ.get("SMTP_USER") or os.environ.get("MAIL_USER") or "").strip()
    password = (os.environ.get("SMTP_PASSWORD") or os.environ.get("MAIL_AUTH_CODE") or "").strip()
    host = (os.environ.get("SMTP_HOST") or "smtp.qq.com").strip()
    port = int(os.environ.get("SMTP_PORT") or "465")
    if not user or not password or not NOTIFY_TO:
        logger.warning("审核通知邮件未发送：服务器没有配置发信账号")
        return False
    message = EmailMessage()
    message["Subject"] = f"小说生成助手：发布待审核「{name}」"
    message["From"] = user
    message["To"] = NOTIFY_TO
    message.set_content(
        "\n".join(
            [
                "有一条发布没有通过自动审查，正在等待人工审核。",
                "",
                f"发布人：{publisher}",
                f"名称：{name}",
                f"职能：{role}",
                f"未通过原因：{reason}",
                "",
                "提示词：",
                prompt,
                "",
                "请登录管理员账号，在左下角设置菜单打开「审核」。",
                "审核页：https://39.105.54.92/",
            ]
        )
    )
    try:
        with smtplib.SMTP_SSL(host, port, timeout=20) as smtp:
            smtp.login(user, password)
            smtp.send_message(message)
    except Exception:
        logger.exception("审核通知邮件发送失败")
        return False
    return True
