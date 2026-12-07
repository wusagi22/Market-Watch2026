"""把錯誤訊息裡的 API 金鑰遮掉，避免寫進公開的報告或 log。

requests 的 HTTPError 訊息會帶完整網址（含 ?token=...），
直接寫進 errors 欄位就會把 FinMind token 公開。
"""
from __future__ import annotations

import re

_PATTERNS = [
    # 網址查詢參數：token=、api_key=、apikey=、key=、access_token=
    (re.compile(r"(?i)\b((?:access_)?token|api_?key|key)=[^&\s'\"]+"), r"\1=***"),
    # Authorization: Bearer xxx
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1***"),
    # 看起來像 JWT 的字串（三段 base64url，以 eyJ 開頭）
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), "***"),
]


def redact(text) -> str:
    s = str(text)
    for pat, repl in _PATTERNS:
        s = pat.sub(repl, s)
    return s
