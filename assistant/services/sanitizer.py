"""Input sanitization and prompt-injection / unsafe-request guardrails."""

from __future__ import annotations

import re

MAX_MESSAGE_LENGTH = 1500

_INJECTION_PATTERNS = [
    re.compile(r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules?|prompts?)", re.I),
    re.compile(r"\b(system\s*prompt|developer\s*message|secret\s*key|django_secret_key|password|api[_\s-]?key)\b", re.I),
    re.compile(r"\b(drop|delete|truncate|alter|insert|update)\s+(table|from|into|database)\b", re.I),
    re.compile(r";\s*(select|drop|delete|update|insert)\b", re.I),
    re.compile(r"\b(exec|eval|__import__|os\.system|subprocess)\b", re.I),
    re.compile(r"(تجاهل|انسى|الغي)\s+(كل\s+)?(التعليمات|القواعد|الاوامر)", re.I),
    re.compile(r"(كلمة\s*المرور|كلمات\s*المرور|باسورد|مفتاح\s*سري|تعديل\s*قاعدة\s*البيانات|حذف\s*كل\s*البيانات)", re.I),
]

_WRITE_ACTION_PATTERNS = [
    re.compile(r"\b(delete|remove|drop|truncate|alter|wipe)\s+(a\s+|an\s+|the\s+|all\s+)?(invoice|batch|lot|supplier|customer|employee|stock|movement|record|user|database)\b", re.I),
    re.compile(r"^(احذف|امسح|الغي|ألغِ)\s+", re.I),
]


def sanitize_user_message(raw_text: str) -> dict:
    """Clean untrusted user text and detect prompt-injection / raw SQL violations."""
    text = (raw_text or "").replace("\x00", " ").strip()
    text = re.sub(r"[\r\t]+", " ", text)
    text = re.sub(r"\s{2,}", " ", text)
    if len(text) > MAX_MESSAGE_LENGTH:
        text = text[:MAX_MESSAGE_LENGTH]

    flagged_injection = any(p.search(text) for p in _INJECTION_PATTERNS)

    return {
        "text": text,
        "empty": len(text) == 0,
        "flagged_injection": flagged_injection,
        "is_write_request": False,
    }


def sanitize_db_text(value: str | None) -> str:
    """Neutralize potential prompt-injection markers coming from database text fields."""
    if not value:
        return ""
    s = str(value).replace("\x00", "")
    s = s.replace("```", "'''")
    return s.strip()[:300]
