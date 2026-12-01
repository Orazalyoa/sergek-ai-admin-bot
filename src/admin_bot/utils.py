"""Мелкие утилиты: телефоны, маскирование персональных данных, разбиение текста."""

from __future__ import annotations

import logging
import re

TG_LIMIT = 4096
_PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{8,}\d")
_TOKEN_RE = re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}\b|\bsk-[A-Za-z0-9_-]{16,}\b")


def normalize_phone(raw: str) -> str | None:
    """Нормализует номер в формат +7XXXXXXXXXX (KZ/RU) или +<10–15 цифр>. None — если невалиден."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits[0] == "8":
        digits = "7" + digits[1:]
    if len(digits) == 10 and digits[0] == "7":  # 705xxxxxxx без кода страны
        digits = "7" + digits
    if not 10 <= len(digits) <= 15:
        return None
    return "+" + digits


def mask_pii(text: str) -> str:
    """Скрывает номера телефонов и токены в логах."""
    text = _TOKEN_RE.sub("***TOKEN***", text)
    return _PHONE_RE.sub(lambda m: m.group()[:3] + "***" + m.group()[-2:], text)


class PIIFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_pii(record.getMessage())
        record.args = None
        return True


def split_text(text: str, limit: int = TG_LIMIT) -> list[str]:
    """Режет длинный текст под лимит Telegram, по возможности по абзацам/строкам."""
    parts: list[str] = []
    text = text.strip()
    while len(text) > limit:
        cut = max(text.rfind("\n", 0, limit), text.rfind(" ", 0, limit))
        if cut <= 0:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts
