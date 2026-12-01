from __future__ import annotations

from typing import Any

from admin_bot.llm.base import (
    FALLBACK_TEXT,
    MAX_OUTPUT_TOKENS,
    MAX_TOOL_ROUNDS,
    REQUEST_TIMEOUT,
    LLMResult,
    ToolExecutor,
)
from admin_bot.llm.tools import ToolSpec


class AnthropicProvider:
    def __init__(self, api_key: str, model: str) -> None:
        from anthropic import AsyncAnthropic  # опциональная зависимость

        self.client = AsyncAnthropic(api_key=api_key, timeout=REQUEST_TIMEOUT, max_retries=2)
        self.model = model

    async def run(
        self,
        system: str,
        history: list[tuple[str, str]],
        tools: list[ToolSpec],
        execute: ToolExecutor,
    ) -> LLMResult:
        messages: list[dict[str, Any]] = [{"role": r, "content": c} for r, c in history]
        tool_defs = [
            {"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools
        ]
        tokens = 0
        for _ in range(MAX_TOOL_ROUNDS):
            resp = await self.client.messages.create(
                model=self.model,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=system,
                messages=messages,  # type: ignore[arg-type]
                tools=tool_defs,  # type: ignore[arg-type]
            )
            tokens += resp.usage.input_tokens + resp.usage.output_tokens
            if resp.stop_reason != "tool_use":
                text = "".join(b.text for b in resp.content if b.type == "text").strip()
                return LLMResult(text or FALLBACK_TEXT, tokens)

            messages.append({"role": "assistant", "content": resp.content})
            results = [
                {
                    "type": "tool_result",
                    "tool_use_id": b.id,
                    "content": await execute(b.name, b.input),
                }
                for b in resp.content
                if b.type == "tool_use"
            ]
            messages.append({"role": "user", "content": results})
        return LLMResult(FALLBACK_TEXT, tokens)
