"""Maestro configuration system.

Loads maestro.yaml and resolves environment variables.
"""

from __future__ import annotations

import os
import re
from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator


def _resolve_env_vars(value: str) -> str:
    """Resolve $VAR_NAME references in a string value."""
    if not isinstance(value, str):
        return value
    pattern = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
    def replacer(m: re.Match) -> str:
        return os.environ.get(m.group(1), "")
    return pattern.sub(replacer, value)


class SandboxMode(str, Enum):
    DOCKER = "docker"
    WORKSPACE_ONLY = "workspace-only"
    NONE = "none"


class LLMProviderConfig(BaseModel):
    provider: str  # claude, openai, gemini, ollama, openai-compatible
    api_key: str = ""
    model: str = ""
    max_tokens: int = 8192
    base_url: str | None = None
    temperature: float = 0.0

    @model_validator(mode="before")
    @classmethod
    def resolve_env(cls, data: dict[str, Any]) -> dict[str, Any]:
        if isinstance(data, dict) and "api_key" in data:
            data["api_key"] = _resolve_env_vars(str(data["api_key"]))
        return data


class LLMConfig(BaseModel):
    primary: LLMProviderConfig
    fallback: LLMProviderConfig | None = None


class TrackerConfig(BaseModel):
    url: str = "http://localhost:8000"
    project_slug: str = ""
    api_token: str = ""

    @model_validator(mode="before")
    @classmethod
    def resolve_env(cls, data: dict[str, Any]) -> dict[str, Any]:
        if isinstance(data, dict) and "api_token" in data:
            data["api_token"] = _resolve_env_vars(str(data["api_token"]))
        return data


class HooksConfig(BaseModel):
    after_create: str | None = None
    before_run: str | None = None
    after_run: str | None = None
    before_remove: str | None = None
    timeout_ms: int = 60000


class WorkspaceConfig(BaseModel):
    root: str = "~/maestro-workspaces"
    hooks: HooksConfig = Field(default_factory=HooksConfig)

    @model_validator(mode="after")
    def expand_root(self) -> WorkspaceConfig:
        self.root = str(Path(self.root).expanduser())
        return self


class AgentConfig(BaseModel):
    max_concurrent: int = 5
    max_turns: int = 30
    sandbox: SandboxMode = SandboxMode.WORKSPACE_ONLY
    max_retry_backoff_ms: int = 300000
    stall_timeout_ms: int = 300000


class PollingConfig(BaseModel):
    interval_ms: int = 30000


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000


class MaestroConfig(BaseModel):
    llm: LLMConfig
    tracker: TrackerConfig = Field(default_factory=TrackerConfig)
    workspace: WorkspaceConfig = Field(default_factory=WorkspaceConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    polling: PollingConfig = Field(default_factory=PollingConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)


def load_config(path: str | Path = "maestro.yaml") -> MaestroConfig:
    """Load configuration from a YAML file."""
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(config_path) as f:
        raw = yaml.safe_load(f)

    if not isinstance(raw, dict):
        raise ValueError("Config file must contain a YAML mapping")

    return MaestroConfig(**raw)
