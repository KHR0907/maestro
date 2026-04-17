"""OpenAI adapter (also works for OpenAI-compatible APIs)."""

from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator

import openai

from src.llm.base import LLMAdapter, LLMChunk, LLMResponse, Message, ToolCall, ToolDef, TokenUsage

logger = logging.getLogger(__name__)


class OpenAIAdapter(LLMAdapter):
    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o",
        max_tokens: int = 8192,
        base_url: str | None = None,
    ):
        kwargs: dict[str, Any] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self.client = openai.AsyncOpenAI(**kwargs)
        self.model = model
        self.max_tokens = max_tokens
        self._total_usage = TokenUsage()

    def _use_max_completion_tokens(self) -> bool:
        """Check if the model requires max_completion_tokens instead of max_tokens."""
        model = self.model.lower()
        # o1, o3, gpt-5+ series all require max_completion_tokens
        if model.startswith(("o1", "o3", "gpt-5")):
            return True
        return False

    def _convert_messages(self, messages: list[Message]) -> list[dict]:
        """Convert internal messages to OpenAI format."""
        openai_messages = []
        for msg in messages:
            if msg.role == "tool":
                openai_messages.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "content": msg.content if isinstance(msg.content, str) else json.dumps(msg.content),
                })
                continue

            if msg.role == "assistant" and msg.tool_calls:
                oai_tool_calls = []
                for tc in msg.tool_calls:
                    oai_tool_calls.append({
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    })
                m: dict[str, Any] = {
                    "role": "assistant",
                    "content": msg.content or None,
                    "tool_calls": oai_tool_calls,
                }
                openai_messages.append(m)
                continue

            openai_messages.append({
                "role": msg.role,
                "content": msg.content if isinstance(msg.content, str) else str(msg.content),
            })
        return openai_messages

    def format_tools(self, tools: list[ToolDef]) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in tools
        ]

    def parse_tool_calls(self, response: Any) -> list[ToolCall]:
        calls = []
        message = response.choices[0].message
        if message.tool_calls:
            for tc in message.tool_calls:
                try:
                    args = json.loads(tc.function.arguments)
                except (json.JSONDecodeError, TypeError):
                    args = {}
                calls.append(
                    ToolCall(id=tc.id, name=tc.function.name, arguments=args)
                )
        return calls

    async def chat(
        self, messages: list[Message], tools: list[ToolDef] | None = None
    ) -> LLMResponse:
        openai_messages = self._convert_messages(messages)

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": openai_messages,
        }
        # Newer models (e.g. gpt-5.4, o1, o3) require max_completion_tokens
        # instead of max_tokens
        if self._use_max_completion_tokens():
            kwargs["max_completion_tokens"] = self.max_tokens
        else:
            kwargs["max_tokens"] = self.max_tokens
        if tools:
            kwargs["tools"] = self.format_tools(tools)

        response = await self.client.chat.completions.create(**kwargs)

        message = response.choices[0].message
        tool_calls = self.parse_tool_calls(response)

        usage = TokenUsage()
        if response.usage:
            usage = TokenUsage(
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens,
                total_tokens=response.usage.total_tokens,
            )
        self._total_usage.input_tokens += usage.input_tokens
        self._total_usage.output_tokens += usage.output_tokens
        self._total_usage.total_tokens += usage.total_tokens

        return LLMResponse(
            content=message.content or "",
            tool_calls=tool_calls,
            usage=usage,
            stop_reason=response.choices[0].finish_reason,
            raw=response,
        )

    async def chat_stream(
        self, messages: list[Message], tools: list[ToolDef] | None = None
    ) -> AsyncIterator[LLMChunk]:
        openai_messages = self._convert_messages(messages)

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": openai_messages,
            "stream": True,
        }
        if self._use_max_completion_tokens():
            kwargs["max_completion_tokens"] = self.max_tokens
        else:
            kwargs["max_tokens"] = self.max_tokens
        if tools:
            kwargs["tools"] = self.format_tools(tools)

        stream = await self.client.chat.completions.create(**kwargs)
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield LLMChunk(content=chunk.choices[0].delta.content)
        yield LLMChunk(done=True)

    def get_usage(self) -> TokenUsage:
        return self._total_usage
