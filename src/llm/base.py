"""LLM adapter abstract base and shared types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncIterator


@dataclass
class ToolDef:
    """Unified tool definition format."""
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema object


@dataclass
class ToolCall:
    """Parsed tool call from an LLM response."""
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


@dataclass
class Message:
    role: str  # "user", "assistant", "system", "tool"
    content: str | list[dict[str, Any]] = ""
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] | None = None
    name: str | None = None


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    stop_reason: str | None = None
    raw: Any = None


@dataclass
class LLMChunk:
    content: str = ""
    tool_call_delta: dict[str, Any] | None = None
    done: bool = False


class LLMAdapter(ABC):
    """Abstract base class for all LLM provider adapters."""

    @abstractmethod
    async def chat(
        self, messages: list[Message], tools: list[ToolDef] | None = None
    ) -> LLMResponse:
        """Send messages and get a complete response."""
        ...

    @abstractmethod
    async def chat_stream(
        self, messages: list[Message], tools: list[ToolDef] | None = None
    ) -> AsyncIterator[LLMChunk]:
        """Send messages and get a streaming response."""
        ...
        yield  # pragma: no cover

    @abstractmethod
    def format_tools(self, tools: list[ToolDef]) -> list[dict[str, Any]]:
        """Convert unified tool definitions to provider-specific format."""
        ...

    @abstractmethod
    def parse_tool_calls(self, response: Any) -> list[ToolCall]:
        """Extract tool calls from a raw provider response."""
        ...

    def get_usage(self) -> TokenUsage:
        """Return cumulative token usage. Override to track."""
        return TokenUsage()
