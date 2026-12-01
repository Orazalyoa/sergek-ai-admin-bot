"""OpenAI и любые OpenAI-совместимые API (Groq, OpenRouter, Gemini и др. через OPENAI_BASE_URL)."""

from __future__ import annotations

import json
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


class OpenAIProvider:
    def __init__(self, api_key: str, model: str, base_url: str | None = None) -> None:
        from openai import AsyncOpenAI  # опциональная зависимость

        self.client = AsyncOpenAI(
            api_key=api_key, base_url=base_url, timeout=REQUEST_TIMEOUT, max_retries=2
        )
        self.model = model

    async def run(
        self,
        system: str,
        history: list[tuple[str, str]],
        tools: list[ToolSpec],
        execute: ToolExecutor,
    ) -> LLMResult:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        messages += [{"role": r, "content": c} for r, c in history]
        tool_defs = [
            {
                "type": "function",
                "function": {"name": t.name, "description": t.description, "parameters": t.schema},
            }
            for t in tools
        ]
        tokens = 0
        for _ in range(MAX_TOOL_ROUNDS):
            resp = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,  # type: ignore[arg-type]
                tools=tool_defs,  # type: ignore[arg-type]
                max_tokens=MAX_OUTPUT_TOKENS,
            )
            if resp.usage:
                tokens += resp.usage.total_tokens
            msg = resp.choices[0].message
            if not msg.tool_calls:
                return LLMResult((msg.content or "").strip() or FALLBACK_TEXT, tokens)

            messages.append(msg.model_dump(exclude_none=True))
            for call in msg.tool_calls:
                fn = getattr(call, "function", None)
                if fn is None:
                    continue
                try:
                    args = json.loads(fn.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = await execute(fn.name, args)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        return LLMResult(FALLBACK_TEXT, tokens)
