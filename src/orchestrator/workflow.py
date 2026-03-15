"""WORKFLOW.md parser — loads prompt templates with YAML front matter."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, StrictUndefined, TemplateSyntaxError

logger = logging.getLogger(__name__)


@dataclass
class WorkflowDefinition:
    config: dict[str, Any]
    prompt_template: str
    raw_content: str


class WorkflowLoader:
    """Loads and parses WORKFLOW.md files."""

    def __init__(self, path: str | Path = "WORKFLOW.md"):
        self.path = Path(path)
        self._last_good: WorkflowDefinition | None = None
        self._jinja_env = Environment(undefined=StrictUndefined)

    def load(self) -> WorkflowDefinition:
        """Load and parse the workflow file."""
        if not self.path.exists():
            if self._last_good:
                logger.warning(
                    "Workflow file not found, using last known good config"
                )
                return self._last_good
            raise FileNotFoundError(f"Workflow file not found: {self.path}")

        raw = self.path.read_text()

        try:
            config, prompt = self._parse(raw)
            definition = WorkflowDefinition(
                config=config, prompt_template=prompt, raw_content=raw
            )
            self._last_good = definition
            return definition
        except Exception as e:
            if self._last_good:
                logger.error(
                    "Failed to parse workflow file (%s), using last known good", e
                )
                return self._last_good
            raise

    def _parse(self, content: str) -> tuple[dict[str, Any], str]:
        """Parse YAML front matter and prompt body."""
        config: dict[str, Any] = {}
        prompt = content

        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) >= 3:
                # parts[0] is empty (before first ---), parts[1] is YAML, parts[2] is prompt
                yaml_str = parts[1]
                prompt = parts[2].strip()

                parsed = yaml.safe_load(yaml_str)
                if parsed is not None:
                    if not isinstance(parsed, dict):
                        raise ValueError("YAML front matter must be a mapping")
                    config = parsed
            else:
                # Malformed front matter — treat entire content as prompt
                prompt = content.strip()

        return config, prompt

    def render_prompt(
        self,
        definition: WorkflowDefinition,
        issue: dict[str, Any],
        attempt: int | None = None,
    ) -> str:
        """Render the prompt template with issue context."""
        if not definition.prompt_template:
            return f"You are working on issue {issue.get('identifier', 'unknown')}."

        try:
            template = self._jinja_env.from_string(definition.prompt_template)
            return template.render(issue=issue, attempt=attempt)
        except TemplateSyntaxError as e:
            raise ValueError(f"Template syntax error: {e}") from e
        except Exception as e:
            raise ValueError(f"Template render error: {e}") from e
