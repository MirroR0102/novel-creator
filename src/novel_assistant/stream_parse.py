from __future__ import annotations

_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
}
_HEX = set("0123456789abcdefABCDEF")
_SEARCH_LIMIT = 2000


class JsonReplyStreamExtractor:
    """从流式模型输出里增量提取 JSON 的 reply 字段。

    子智能体被要求输出 {"reply":"...","writes":[...]}。边生成边把 reply 的文本
    交给页面显示，避免先露出 JSON 语法。若输出看起来不是 JSON，则退化为直接显示原文。
    解析不确定时宁可少显示，完整结果仍会在生成结束后按对话记录重绘。
    """

    def __init__(self, field: str = "reply") -> None:
        self.field = field
        self._raw = ""
        self._index = 0
        self._state = "search"  # search -> string -> done，或 search -> raw
        self._emitted_raw = 0

    @property
    def state(self) -> str:
        return self._state

    def feed(self, chunk: str) -> str:
        if not chunk or self._state == "done":
            return ""
        self._raw += chunk
        if self._state == "raw":
            return self._emit_raw()
        if self._state == "search":
            if not self._locate_value():
                return ""
        if self._state == "raw":
            return self._emit_raw()
        if self._state == "string":
            return self._consume_string()
        return ""

    def _emit_raw(self) -> str:
        piece = self._raw[self._emitted_raw :]
        self._emitted_raw = len(self._raw)
        return piece

    def _locate_value(self) -> bool:
        marker = f'"{self.field}"'
        pos = self._raw.find(marker)
        if pos < 0:
            stripped = self._raw.lstrip()
            if len(stripped) >= 40 and not stripped.startswith(("{", "```")):
                # 不是 JSON 输出，直接按原文流式显示。
                self._state = "raw"
                return True
            if len(self._raw) >= _SEARCH_LIMIT:
                # 太长还找不到 reply 字段，放弃增量提取，等结束后整段显示。
                self._state = "done"
            return False
        cursor = pos + len(marker)
        while cursor < len(self._raw) and self._raw[cursor] in " \t\r\n":
            cursor += 1
        if cursor >= len(self._raw):
            return False
        if self._raw[cursor] != ":":
            # 形如 "reply_xxx" 之类的其他字段名，继续往后找。
            next_pos = self._raw.find(marker, pos + 1)
            if next_pos < 0:
                return False
            return self._locate_value_from(next_pos)
        cursor += 1
        while cursor < len(self._raw) and self._raw[cursor] in " \t\r\n":
            cursor += 1
        if cursor >= len(self._raw):
            return False
        if self._raw[cursor] != '"':
            return False
        self._index = cursor + 1
        self._state = "string"
        return True

    def _locate_value_from(self, pos: int) -> bool:
        # 简化处理：从新的位置重新判断字段名后是否紧跟冒号和引号。
        marker = f'"{self.field}"'
        cursor = pos + len(marker)
        while cursor < len(self._raw) and self._raw[cursor] in " \t\r\n":
            cursor += 1
        if cursor >= len(self._raw) or self._raw[cursor] != ":":
            return False
        cursor += 1
        while cursor < len(self._raw) and self._raw[cursor] in " \t\r\n":
            cursor += 1
        if cursor >= len(self._raw):
            return False
        if self._raw[cursor] != '"':
            return False
        self._index = cursor + 1
        self._state = "string"
        return True

    def _consume_string(self) -> str:
        out: list[str] = []
        raw = self._raw
        while self._index < len(raw):
            ch = raw[self._index]
            if ch != "\\":
                if ch == '"':
                    self._state = "done"
                    self._index += 1
                    break
                out.append(ch)
                self._index += 1
                continue
            if self._index + 1 >= len(raw):
                break  # 反斜杠后面还没到，等下一段
            nxt = raw[self._index + 1]
            if nxt != "u":
                out.append(_ESCAPES.get(nxt, nxt))
                self._index += 2
                continue
            decoded = self._decode_unicode(self._index)
            if decoded is None:
                break  # \uXXXX 还没收全，等下一段
            text, consumed = decoded
            out.append(text)
            self._index += consumed
        return "".join(out)

    def _decode_unicode(self, pos: int) -> tuple[str, int] | None:
        raw = self._raw
        if pos + 6 > len(raw):
            return None
        digits = raw[pos + 2 : pos + 6]
        if any(c not in _HEX for c in digits):
            return raw[pos : pos + 2], 2
        code = int(digits, 16)
        if 0xD800 <= code <= 0xDBFF:
            # 高代理项，需要紧跟着的低代理项一起解码。
            if pos + 12 > len(raw):
                return None
            if raw[pos + 6 : pos + 8] != "\\u":
                return "\ufffd", 6
            low_digits = raw[pos + 8 : pos + 12]
            if any(c not in _HEX for c in low_digits):
                return "\ufffd", 6
            low = int(low_digits, 16)
            if not (0xDC00 <= low <= 0xDFFF):
                return "\ufffd", 6
            combined = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
            return chr(combined), 12
        if 0xDC00 <= code <= 0xDFFF:
            return "\ufffd", 6
        return chr(code), 6
