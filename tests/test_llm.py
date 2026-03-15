"""Tests for LLM adapter base types and factory."""

from __future__ import annotations

import pytest

from src.llm.base import LLMAdapter, LLMChunk, LLMResponse, Message, ToolCall, ToolDef, TokenUsage
from src.llm.factory import create_adapter, LLMManager
from src.config import LLMProviderConfig


def test_tool_def():
    tool = ToolDef(
        name="read_file",
        description="Read a file",
        parameters={"type": "object", "properties": {"path": {"type": "string"}}},
    )
    assert tool.name == "read_file"


def test_tool_call():
    tc = ToolCall(id="tc_1", name="read_file", arguments={"path": "test.py"})
    assert tc.name == "read_file"
    assert tc.arguments["path"] == "test.py"


def test_token_usage():
    u = TokenUsage(input_tokens=100, output_tokens=50)
    assert u.total_tokens == 0  # Not auto-calculated
    u.total_tokens = 150
    assert u.total_tokens == 150


def test_message():
    msg = Message(role="user", content="Hello")
    assert msg.role == "user"

    msg_with_tools = Message(
        role="assistant",
        content="",
        tool_calls=[ToolCall(id="1", name="test", arguments={})],
    )
    assert len(msg_with_tools.tool_calls) == 1


def test_llm_response():
    resp = LLMResponse(
        content="Hello!",
        tool_calls=[],
        usage=TokenUsage(input_tokens=10, output_tokens=5, total_tokens=15),
        stop_reason="stop",
    )
    assert resp.content == "Hello!"
    assert resp.usage.total_tokens == 15


def test_create_adapter_claude():
    config = LLMProviderConfig(
        provider="claude", api_key="test-key", model="claude-sonnet-4-20250514"
    )
    adapter = create_adapter(config)
    from src.llm.claude import ClaudeAdapter
    assert isinstance(adapter, ClaudeAdapter)


def test_create_adapter_openai():
    config = LLMProviderConfig(
        provider="openai", api_key="test-key", model="gpt-4o"
    )
    adapter = create_adapter(config)
    from src.llm.openai_adapter import OpenAIAdapter
    assert isinstance(adapter, OpenAIAdapter)


def test_create_adapter_ollama():
    config = LLMProviderConfig(provider="ollama", model="llama3")
    adapter = create_adapter(config)
    from src.llm.openai_adapter import OpenAIAdapter
    assert isinstance(adapter, OpenAIAdapter)


def test_create_adapter_openai_compatible():
    config = LLMProviderConfig(
        provider="openai-compatible",
        api_key="key",
        model="model",
        base_url="http://localhost:8080/v1",
    )
    adapter = create_adapter(config)
    from src.llm.openai_adapter import OpenAIAdapter
    assert isinstance(adapter, OpenAIAdapter)


def test_create_adapter_unknown():
    config = LLMProviderConfig(provider="unknown", api_key="key")
    with pytest.raises(ValueError, match="Unsupported"):
        create_adapter(config)


def test_create_adapter_openai_compatible_no_base_url():
    config = LLMProviderConfig(provider="openai-compatible", api_key="key", model="m")
    with pytest.raises(ValueError, match="base_url"):
        create_adapter(config)


def test_claude_format_tools():
    from src.llm.claude import ClaudeAdapter
    adapter = ClaudeAdapter(api_key="test")
    tools = [
        ToolDef(
            name="test_tool",
            description="A test",
            parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        )
    ]
    formatted = adapter.format_tools(tools)
    assert len(formatted) == 1
    assert formatted[0]["name"] == "test_tool"
    assert "input_schema" in formatted[0]


def test_openai_format_tools():
    from src.llm.openai_adapter import OpenAIAdapter
    adapter = OpenAIAdapter(api_key="test")
    tools = [
        ToolDef(
            name="test_tool",
            description="A test",
            parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        )
    ]
    formatted = adapter.format_tools(tools)
    assert len(formatted) == 1
    assert formatted[0]["type"] == "function"
    assert formatted[0]["function"]["name"] == "test_tool"
    assert "parameters" in formatted[0]["function"]
