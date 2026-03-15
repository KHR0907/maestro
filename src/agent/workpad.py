"""Agent workpad — progress reporting via issue comments."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class WorkpadEntry:
    path: str
    description: str


@dataclass
class Workpad:
    """Tracks agent progress and generates markdown reports."""

    issue_identifier: str
    branch: str | None = None
    status: str = "In Progress"
    turn: int = 0
    max_turns: int = 30
    changes: list[WorkpadEntry] = field(default_factory=list)
    test_passed: int = 0
    test_failed: int = 0
    pr_url: str | None = None

    def add_change(self, path: str, description: str) -> None:
        self.changes.append(WorkpadEntry(path=path, description=description))

    def set_test_results(self, passed: int, failed: int) -> None:
        self.test_passed = passed
        self.test_failed = failed

    def set_pr(self, url: str) -> None:
        self.pr_url = url

    def render(self) -> str:
        """Render the workpad as a markdown comment."""
        lines = [
            f"## Agent Workpad — {self.issue_identifier}",
            "",
            f"**Status:** {self.status} (Turn {self.turn}/{self.max_turns})",
        ]

        if self.branch:
            lines.append(f"**Branch:** `{self.branch}`")
        lines.append("")

        if self.changes:
            lines.append("### Changes")
            for c in self.changes:
                lines.append(f"- `{c.path}` — {c.description}")
            lines.append("")

        if self.test_passed or self.test_failed:
            lines.append("### Test Results")
            if self.test_failed == 0:
                lines.append(f"All {self.test_passed} tests passed")
            else:
                lines.append(
                    f"{self.test_passed} passed, {self.test_failed} failed"
                )
            lines.append("")

        if self.pr_url:
            lines.append("### PR")
            lines.append(f"[Pull Request]({self.pr_url})")
            lines.append("")

        return "\n".join(lines)
