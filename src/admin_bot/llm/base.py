"""Общий интерфейс LLM-провайдеров. Провайдер сам крутит цикл tool-calling."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from admin_bot.llm.tools import ToolSpec

MAX_TOOL_ROUNDS = 5
REQUEST_TIMEOUT = 45.0
MAX_OUTPUT_TOKENS = 800

ToolExecutor = Callable[[str, Any], Awaitable[str]]


@dataclass
class LLMResult:
    text: str
    tokens: int


class LLMProvider(Protocol):
    async def run(
        self,
        system: str,
        history: list[tuple[str, str]],
        tools: list[ToolSpec],
        execute: ToolExecutor,
    ) -> LLMResult: ...


FALLBACK_TEXT = (
    "Не смог подготовить ответ. Нажмите «👤 Связаться с менеджером» — вам ответит человек."
)
