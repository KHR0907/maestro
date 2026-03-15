"""LLM adapter factory and manager with fallback chain."""

from __future__ import annotations

import logging
from typing import Any

from src.config import LLMProviderConfig
from src.llm.base import LLMAdapter, LLMResponse, Message, ToolDef, TokenUsage

logger = logging.getLogger(__name__)


def create_adapter(config: LLMProviderConfig) -> LLMAdapter:
    """Create an LLM adapter from provider config."""
    provider = config.provider.lower()

    if provider == "claude" or provider == "anthropic":
        from src.llm.claude import ClaudeAdapter
        return ClaudeAdapter(
            api_key=config.api_key,
            model=config.model or "claude-sonnet-4-20250514",
            max_tokens=config.max_tokens,
        )

    if provider == "openai":
        from src.llm.openai_adapter import OpenAIAdapter
        return OpenAIAdapter(
            api_key=config.api_key,
            model=config.model or "gpt-4o",
            max_tokens=config.max_tokens,
            base_url=config.base_url,
        )

    if provider == "ollama":
        from src.llm.openai_adapter import OpenAIAdapter
        return OpenAIAdapter(
            api_key="ollama",
            model=config.model or "llama3",
            max_tokens=config.max_tokens,
            base_url=config.base_url or "http://localhost:11434/v1",
        )

    if provider == "openai-compatible":
        from src.llm.openai_adapter import OpenAIAdapter
        if not config.base_url:
            raise ValueError("openai-compatible provider requires base_url")
        return OpenAIAdapter(
            api_key=config.api_key,
            model=config.model,
            max_tokens=config.max_tokens,
            base_url=config.base_url,
        )

    raise ValueError(f"Unsupported LLM provider: {provider}")


_RETRIABLE_ERRORS = (
    TimeoutError,
    ConnectionError,
)


class LLMManager:
    """Manages primary + fallback LLM adapters with automatic fallback."""

    def __init__(self, primary: LLMAdapter, fallback: LLMAdapter | None = None):
        self.primary = primary
        self.fallback = fallback
        self._total_usage = TokenUsage()

    async def chat(
        self, messages: list[Message], tools: list[ToolDef] | None = None
    ) -> LLMResponse:
        try:
            response = await self.primary.chat(messages, tools)
            self._accumulate_usage(response.usage)
            return response
        except Exception as e:
            if self.fallback and self._is_retriable(e):
                logger.warning(
                    "Primary LLM failed (%s), falling back to secondary", e
                )
                response = await self.fallback.chat(messages, tools)
                self._accumulate_usage(response.usage)
                return response
            raise

    def _is_retriable(self, error: Exception) -> bool:
        if isinstance(error, _RETRIABLE_ERRORS):
            return True
        # Check for HTTP status codes that warrant fallback
        error_str = str(error).lower()
        return any(code in error_str for code in ("429", "500", "502", "503", "timeout"))

    def _accumulate_usage(self, usage: TokenUsage) -> None:
        self._total_usage.input_tokens += usage.input_tokens
        self._total_usage.output_tokens += usage.output_tokens
        self._total_usage.total_tokens += usage.total_tokens

    def get_usage(self) -> TokenUsage:
        return self._total_usage
