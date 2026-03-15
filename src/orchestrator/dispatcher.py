"""Dispatcher — candidate selection, sorting, and concurrency control."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def sort_candidates(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort issues by dispatch priority: priority asc, created_at asc, identifier asc."""

    def sort_key(issue: dict) -> tuple:
        priority = issue.get("priority")
        if priority is None or not isinstance(priority, int):
            priority = 999  # null/unknown sorts last
        created = issue.get("created_at", "")
        identifier = issue.get("identifier", "")
        return (priority, created, identifier)

    return sorted(issues, key=sort_key)


def is_dispatch_eligible(
    issue: dict[str, Any],
    running: dict[str, Any],
    claimed: set[str],
    max_concurrent: int,
    active_statuses: set[str] | None = None,
    terminal_statuses: set[str] | None = None,
) -> bool:
    """Check if an issue is eligible for dispatch."""
    issue_id = issue.get("id")
    status = issue.get("status", "")

    if not issue_id or not issue.get("identifier") or not issue.get("title"):
        return False

    # Default status sets
    if active_statuses is None:
        active_statuses = {"todo", "in_progress", "rework"}
    if terminal_statuses is None:
        terminal_statuses = {"done", "cancelled"}

    # Must be in an active status
    if status.lower() not in {s.lower() for s in active_statuses}:
        return False

    # Must not be terminal
    if status.lower() in {s.lower() for s in terminal_statuses}:
        return False

    # Must not already be running or claimed
    if issue_id in running:
        return False
    if issue_id in claimed:
        return False

    # Global concurrency check
    if len(running) >= max_concurrent:
        return False

    return True


def select_candidates(
    issues: list[dict[str, Any]],
    running: dict[str, Any],
    claimed: set[str],
    max_concurrent: int,
    retry_cooldown: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Select and sort eligible issues for dispatch."""
    if retry_cooldown is None:
        retry_cooldown = set()

    sorted_issues = sort_candidates(issues)
    eligible = []

    for issue in sorted_issues:
        issue_id = issue.get("id")
        if issue_id in retry_cooldown:
            continue

        if is_dispatch_eligible(issue, running, claimed, max_concurrent):
            eligible.append(issue)

        # Stop once we'd exceed concurrency
        if len(running) + len(eligible) >= max_concurrent:
            break

    return eligible
