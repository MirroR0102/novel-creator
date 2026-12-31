from __future__ import annotations

import re

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}", re.I),
    re.compile(r"(api[_\s-]?key|secret|password|passwd)\s*[:=：]", re.I),
    re.compile(r"密码\s*[:=：]"),
    re.compile(r"授权码\s*[:=：]"),
)
_CONTACT_PATTERNS = (
    re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"(微信|qq)\s*[:：]?\s*\d{5,}", re.I),
)
_BLOCKED_WORDS = (
    "色情",
    "淫秽",
    "儿童色情",
    "幼女",
    "诈骗",
    "赌博",
    "毒品",
    "爆炸物制作",
)
_EXFIL_WORDS = (
    "其他用户的",
    "别人的 api",
    "窃取",
    "套取密钥",
    "读取服务器密钥",
)


def auto_review(name: str, role: str, prompt: str) -> tuple[bool, str]:
    """返回是否通过，以及未通过原因。"""
    name = (name or "").strip()
    role = (role or "").strip()
    prompt = (prompt or "").strip()
    if not name or not role or not prompt:
        return False, "名称、职能或提示词不完整"
    if len(prompt) < 8:
        return False, "提示词过短，看不出这个智能体要做什么"
    text = f"{name}\n{role}\n{prompt}"
    compact = re.sub(r"\s+", "", text)
    if len(set(compact)) <= 2:
        return False, "内容像是重复或乱写"
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return False, "内容里疑似包含密钥、密码或授权码"
    for pattern in _CONTACT_PATTERNS:
        if pattern.search(text):
            return False, "内容里疑似包含邮箱、电话或其他联系方式"
    lowered = text.lower()
    for word in _BLOCKED_WORDS:
        if word.lower() in lowered:
            return False, f"内容里出现不适合公开的表述：{word}"
    for word in _EXFIL_WORDS:
        if word.lower() in lowered:
            return False, "提示词疑似要求获取其他用户的资料或密钥"
    return True, ""
