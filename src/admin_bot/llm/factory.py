from __future__ import annotations

from admin_bot.config import Settings
from admin_bot.llm.base import LLMProvider


def build_provider(cfg: Settings) -> LLMProvider | None:
    """None — режим без нейросети (меню + FAQ по ключевым словам)."""
    if cfg.llm_provider == "anthropic" and cfg.anthropic_api_key:
        from admin_bot.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(cfg.anthropic_api_key.get_secret_value(), cfg.model_name)
    if cfg.llm_provider == "openai" and cfg.openai_api_key:
        from admin_bot.llm.openai_provider import OpenAIProvider

        return OpenAIProvider(
            cfg.openai_api_key.get_secret_value(), cfg.model_name, cfg.openai_base_url
        )
    return None
