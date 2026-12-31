"""上下文预算：按模型窗口决定每次调用能带多少共享资料与历史对话。

窗口来源有两层：
- 用户在模型设置里选择的上下文档位（32K / 64K / 128K / 256K，或 auto）；
- auto 时按模型名推断常见窗口大小，识别不出时用保守的 64K。

总预算按字数近似（1 汉字 ≈ 1 token，留足余量），再在共享资料与对话历史
之间分配；共享资料用不满的部分让给历史，见 `history_budget`。
"""

from __future__ import annotations

import re

# 可选的上下文档位；None 表示按模型名自动推断。
CONTEXT_TIERS: dict[str, int | None] = {
    "auto": None,
    "32k": 32000,
    "64k": 64000,
    "128k": 128000,
    "256k": 256000,
}
DEFAULT_TIER = "auto"
# 识别不出模型时按 64K 保守处理，避免小窗口模型直接报上下文超限。
DEFAULT_WINDOW = 64000

# 模型名关键字 → 常见上下文窗口（token）。先查带具体尺寸的模型名，再看关键字。
_KEYWORD_WINDOWS: tuple[tuple[tuple[str, ...], int], ...] = (
    (("gemini",), 256000),
    (("claude",), 200000),
    (("deepseek",), 128000),
    (("gpt-4o", "gpt-4.1", "gpt-4-turbo", "gpt-5"), 128000),
    (("qwen-long",), 1000000),
    (("qwen",), 128000),
    (("moonshot", "kimi"), 128000),
    (("glm",), 128000),
)

_SIZE_K = re.compile(r"(?<![a-z0-9])(\d{1,4})k(?![a-z])", re.I)
_SIZE_M = re.compile(r"(?<![a-z0-9])(\d+(?:\.\d+)?)m(?![a-z])", re.I)

# 总预算换算：窗口的 70% 可用，预留输出和提示词骨架的字数，再限上下限。
USABLE_RATIO = 0.7
MIN_OUTPUT_RESERVE = 1000
MAX_OUTPUT_RESERVE = 4000
FIXED_OVERHEAD_CHARS = 1500
MIN_TOTAL_CHARS = 4000
MAX_TOTAL_CHARS = 80000

# 共享资料默认拿总预算的 75%，最多 30000 字；其余留给历史对话。
SHARED_SHARE = 0.75
SHARED_MIN_CHARS = 4000
SHARED_MAX_CHARS = 30000
HISTORY_MIN_CHARS = 3000
HISTORY_MAX_CHARS = 16000


def resolve_context_window(model: str | None, tier: str | None = DEFAULT_TIER) -> int:
    """返回该模型/档位的上下文窗口（token）。"""
    chosen = (tier or DEFAULT_TIER).strip().lower()
    if chosen not in CONTEXT_TIERS:
        chosen = DEFAULT_TIER
    fixed = CONTEXT_TIERS[chosen]
    if fixed is not None:
        return fixed

    name = (model or "").strip().lower()
    if not name:
        return DEFAULT_WINDOW
    match = _SIZE_K.search(name)
    if match:
        return max(8000, int(match.group(1)) * 1000)
    match = _SIZE_M.search(name)
    if match:
        return max(32000, int(float(match.group(1)) * 1_000_000))
    for keywords, window in _KEYWORD_WINDOWS:
        if any(keyword in name for keyword in keywords):
            return window
    return DEFAULT_WINDOW


def total_chars_budget(window: int) -> int:
    """由一个窗口大小换算出一次调用可注入的总字数预算。"""
    window = max(8000, int(window or DEFAULT_WINDOW))
    usable = int(window * USABLE_RATIO)
    output_reserve = min(MAX_OUTPUT_RESERVE, max(MIN_OUTPUT_RESERVE, int(window * 0.15)))
    budget = usable - output_reserve - FIXED_OVERHEAD_CHARS
    return max(MIN_TOTAL_CHARS, min(MAX_TOTAL_CHARS, budget))


def shared_budget(total: int) -> int:
    """共享资料最多能占用的字数。"""
    return max(SHARED_MIN_CHARS, min(SHARED_MAX_CHARS, int(total * SHARED_SHARE)))


def history_budget(total: int, shared_actual_chars: int) -> int:
    """共享资料实际用完后，剩余给对话历史的字数（含摘要）。"""
    return max(
        HISTORY_MIN_CHARS,
        min(HISTORY_MAX_CHARS, total - max(0, int(shared_actual_chars)) - 500),
    )


def budget_for_model(model: str | None, tier: str | None = DEFAULT_TIER) -> int:
    return total_chars_budget(resolve_context_window(model, tier))


def user_total_budget(db, user_id: str) -> int:
    """读取用户保存的模型设置，算出本次调用的总字数预算。读不到时按默认窗口。"""
    model = ""
    tier = DEFAULT_TIER
    if db is not None:
        try:
            from novel_assistant.models import LlmSettings

            saved = db.get(LlmSettings, user_id)
            if saved is not None:
                model = str(getattr(saved, "model", "") or "")
                tier = str(getattr(saved, "context_tier", "") or DEFAULT_TIER)
            from novel_assistant.trial_llm import TRIAL_MODEL, trial_enabled

            if (
                saved is not None
                and bool(getattr(saved, "prefer_trial", False))
                and trial_enabled()
            ):
                model = TRIAL_MODEL
                tier = DEFAULT_TIER
        except Exception:  # noqa: BLE001  预算只影响注入量，读设置失败不能影响对话
            model = ""
            tier = DEFAULT_TIER
    return budget_for_model(model, tier)
