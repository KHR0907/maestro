"""Orchestrator core — main polling loop, retry, reconciliation."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.agent.runner import AgentEvent, AgentResult, AgentRunner
from src.config import MaestroConfig
from src.llm.base import TokenUsage
from src.llm.factory import LLMManager, create_adapter
from src.orchestrator.dispatcher import select_candidates
from src.orchestrator.workflow import WorkflowLoader
from src.orchestrator.workspace import WorkspaceManager
from src.tracker.client import TrackerClient

logger = logging.getLogger(__name__)


@dataclass
class RunningEntry:
    issue_id: str
    issue_identifier: str
    issue: dict[str, Any]
    task: asyncio.Task
    workspace_path: Path
    started_at: float = field(default_factory=time.time)
    last_event: str | None = None
    last_event_at: float | None = None
    last_message: str = ""
    turn_count: int = 0
    session_id: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass
class RetryEntry:
    issue_id: str
    identifier: str
    attempt: int
    due_at: float
    timer_handle: asyncio.TimerHandle | None = None
    error: str | None = None


@dataclass
class FinishedEntry:
    """Record of a finished agent for log history."""
    issue_id: str
    issue_identifier: str
    events: list[dict[str, Any]] = field(default_factory=list)
    finished_at: float = field(default_factory=time.time)


@dataclass
class OrchestratorState:
    """Runtime state snapshot for the dashboard."""
    running: dict[str, RunningEntry] = field(default_factory=dict)
    claimed: set[str] = field(default_factory=set)
    retry_attempts: dict[str, RetryEntry] = field(default_factory=dict)
    completed: set[str] = field(default_factory=set)
    finished_logs: dict[str, FinishedEntry] = field(default_factory=dict)
    total_usage: TokenUsage = field(default_factory=TokenUsage)
    total_seconds_running: float = 0.0
    started_at: float = field(default_factory=time.time)


class Orchestrator:
    """Main orchestrator — polls tracker, dispatches agents, manages lifecycle."""

    def __init__(self, config: MaestroConfig, workflow_loader: WorkflowLoader):
        self.config = config
        self.workflow_loader = workflow_loader
        self.state = OrchestratorState()
        self._running = False
        self._poll_task: asyncio.Task | None = None

        # Create LLM manager
        primary = create_adapter(config.llm.primary)
        fallback = create_adapter(config.llm.fallback) if config.llm.fallback else None
        self.llm_manager = LLMManager(primary, fallback)

        # Create workspace manager
        hooks_config = {}
        workflow = self.workflow_loader.load()
        if "hooks" in workflow.config:
            hooks_config = workflow.config["hooks"]
        self.workspace_manager = WorkspaceManager(
            root=config.workspace.root,
            hooks_config=hooks_config,
            hook_timeout_ms=config.workspace.hooks.timeout_ms,
        )

        # Create tracker client
        self.tracker = TrackerClient(
            base_url=config.tracker.url,
            api_token=config.tracker.api_token,
        )

    async def start(self) -> None:
        """Start the orchestrator polling loop."""
        logger.info("Starting orchestrator")
        self._running = True
        self._poll_task = asyncio.create_task(self._main_loop())

    async def stop(self) -> None:
        """Stop the orchestrator and cancel running agents."""
        logger.info("Stopping orchestrator")
        self._running = False

        # Cancel all running agents
        for entry in list(self.state.running.values()):
            entry.task.cancel()

        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass

        await self.tracker.close()

    async def _main_loop(self) -> None:
        """Main polling loop."""
        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error in orchestrator tick")

            interval_s = self.config.polling.interval_ms / 1000.0
            await asyncio.sleep(interval_s)

    async def _tick(self) -> None:
        """Single orchestrator tick: reconcile, fetch, dispatch."""
        # 1. Reconcile running agents
        await self._reconcile()

        # 2. Reload workflow (hot reload)
        try:
            workflow = self.workflow_loader.load()
        except Exception as e:
            logger.error("Failed to load workflow, skipping dispatch: %s", e)
            return

        # 3. Fetch candidate issues
        project_slug = self.config.tracker.project_slug
        if not project_slug:
            logger.warning("No project_slug configured, skipping dispatch")
            return

        try:
            todo_issues = await self.tracker.poll(project_slug, status="todo")
            rework_issues = await self.tracker.poll(project_slug, status="rework")
            candidates = todo_issues + rework_issues
        except Exception as e:
            logger.error("Failed to poll tracker: %s", e)
            return

        # 4. Select eligible candidates
        retry_cooldown = set(self.state.retry_attempts.keys())
        eligible = select_candidates(
            candidates,
            running=self.state.running,
            claimed=self.state.claimed,
            max_concurrent=self.config.agent.max_concurrent,
            retry_cooldown=retry_cooldown,
        )

        # 5. Dispatch
        for issue in eligible:
            await self._dispatch(issue, workflow)

        logger.info(
            "Tick: running=%d, claimed=%d, retrying=%d, eligible=%d",
            len(self.state.running),
            len(self.state.claimed),
            len(self.state.retry_attempts),
            len(eligible),
        )

    async def _dispatch(self, issue: dict[str, Any], workflow: Any) -> None:
        """Dispatch an agent for an issue."""
        issue_id = issue["id"]
        identifier = issue["identifier"]

        # Claim the issue
        self.state.claimed.add(issue_id)

        try:
            # Update issue status to in_progress
            try:
                await self.tracker.update_issue(issue_id, status="in_progress")
            except Exception as e:
                logger.warning("Failed to update issue status: %s", e)

            # Resolve project repo_url for workspace cloning
            repo_url = None
            default_branch = "main"
            try:
                project_id = issue.get("project_id")
                if project_id:
                    projects = await self.tracker.list_projects()
                    for p in projects:
                        if p.get("id") == project_id:
                            repo_url = p.get("repo_url")
                            default_branch = p.get("default_branch", "main")
                            break
            except Exception as e:
                logger.warning("Failed to resolve project repo info: %s", e)

            # Ensure workspace (auto-clones repo if repo_url exists)
            ws_info = await self.workspace_manager.ensure_workspace(
                identifier, repo_url=repo_url, default_branch=default_branch
            )

            # Run before_run hook
            await self.workspace_manager.run_before_run_hook(ws_info.path)

            # Render prompt
            prompt = self.workflow_loader.render_prompt(workflow, issue)

            # Create agent runner
            runner = AgentRunner(
                llm_manager=self.llm_manager,
                tracker_client=self.tracker,
                workspace=ws_info.path,
                issue=issue,
                prompt=prompt,
                max_turns=self.config.agent.max_turns,
                on_event=lambda e: self._on_agent_event(e),
            )

            # Launch as async task
            task = asyncio.create_task(self._run_agent(runner, issue))

            self.state.running[issue_id] = RunningEntry(
                issue_id=issue_id,
                issue_identifier=identifier,
                issue=issue,
                task=task,
                workspace_path=ws_info.path,
            )

            logger.info("Dispatched agent for %s", identifier)

        except Exception as e:
            logger.error("Failed to dispatch agent for %s: %s", identifier, e)
            self.state.claimed.discard(issue_id)
            self._schedule_retry(issue_id, identifier, str(e))

    async def _run_agent(self, runner: AgentRunner, issue: dict) -> None:
        """Run an agent and handle completion."""
        issue_id = issue["id"]
        identifier = issue["identifier"]

        try:
            result = await runner.run()

            if result.success:
                logger.info("Agent %s completed successfully", identifier)
                self.state.completed.add(issue_id)
            else:
                logger.warning("Agent %s failed: %s", identifier, result.error)
                self._schedule_retry(issue_id, identifier, result.error)

            # Accumulate usage
            self.state.total_usage.input_tokens += result.total_usage.input_tokens
            self.state.total_usage.output_tokens += result.total_usage.output_tokens
            self.state.total_usage.total_tokens += result.total_usage.total_tokens

        except asyncio.CancelledError:
            logger.info("Agent %s cancelled", identifier)
        except Exception as e:
            logger.exception("Agent %s crashed: %s", identifier, e)
            self._schedule_retry(issue_id, identifier, str(e))
        finally:
            # Cleanup
            entry = self.state.running.pop(issue_id, None)
            if entry:
                elapsed = time.time() - entry.started_at
                self.state.total_seconds_running += elapsed

            # Run after_run hook
            ws_info = self.workspace_manager.root / sanitize_key(identifier)
            if ws_info.exists():
                await self.workspace_manager.run_after_run_hook(ws_info)

    async def _reconcile(self) -> None:
        """Reconcile running agents with tracker state."""
        if not self.state.running:
            return

        running_ids = list(self.state.running.keys())

        # Stall detection
        stall_timeout = self.config.agent.stall_timeout_ms
        if stall_timeout > 0:
            now = time.time()
            for issue_id, entry in list(self.state.running.items()):
                last_activity = entry.last_event_at or entry.started_at
                elapsed_ms = (now - last_activity) * 1000
                if elapsed_ms > stall_timeout:
                    logger.warning(
                        "Agent %s stalled (%.0fs since last event), killing",
                        entry.issue_identifier,
                        elapsed_ms / 1000,
                    )
                    entry.task.cancel()

        # Tracker state refresh
        try:
            issues = await self.tracker.fetch_issues_by_ids(running_ids)
            issue_map = {i["id"]: i for i in issues}

            for issue_id, entry in list(self.state.running.items()):
                tracker_issue = issue_map.get(issue_id)
                if not tracker_issue:
                    continue

                status = tracker_issue.get("status", "").lower()
                terminal = {"done", "cancelled"}

                if status in terminal:
                    logger.info(
                        "Issue %s is now %s, stopping agent",
                        entry.issue_identifier,
                        status,
                    )
                    entry.task.cancel()
                    # Clean up workspace for terminal issues
                    await self.workspace_manager.cleanup_workspace(
                        entry.issue_identifier
                    )
        except Exception as e:
            logger.error("Reconciliation failed: %s", e)

    def _on_agent_event(self, event: AgentEvent) -> None:
        """Handle events from agent runners."""
        entry = self.state.running.get(event.issue_id)
        if not entry:
            return

        entry.last_event = event.event
        entry.last_event_at = event.timestamp
        entry.last_message = event.message

        if event.event == "turn_completed":
            entry.turn_count += 1

        if event.usage:
            entry.usage.input_tokens += event.usage.input_tokens
            entry.usage.output_tokens += event.usage.output_tokens
            entry.usage.total_tokens += event.usage.total_tokens

        # Store event in finished_logs for history
        log_entry = self.state.finished_logs.get(event.issue_id)
        if not log_entry:
            log_entry = FinishedEntry(
                issue_id=event.issue_id,
                issue_identifier=event.issue_identifier,
            )
            self.state.finished_logs[event.issue_id] = log_entry
        log_entry.events.append({
            "event": event.event,
            "message": event.message,
            "timestamp": event.timestamp,
            "turn": entry.turn_count,
        })

    def _schedule_retry(
        self, issue_id: str, identifier: str, error: str | None = None, attempt: int = 1
    ) -> None:
        """Schedule a retry with exponential backoff."""
        max_backoff = self.config.agent.max_retry_backoff_ms
        delay_ms = min(10000 * (2 ** (attempt - 1)), max_backoff)
        due_at = time.time() + (delay_ms / 1000.0)

        # Cancel existing retry
        existing = self.state.retry_attempts.get(issue_id)
        if existing and existing.timer_handle:
            existing.timer_handle.cancel()

        self.state.retry_attempts[issue_id] = RetryEntry(
            issue_id=issue_id,
            identifier=identifier,
            attempt=attempt,
            due_at=due_at,
            error=error,
        )

        logger.info(
            "Scheduled retry for %s: attempt=%d, delay=%.1fs",
            identifier,
            attempt,
            delay_ms / 1000,
        )

        # Schedule the retry via asyncio
        loop = asyncio.get_event_loop()
        handle = loop.call_later(
            delay_ms / 1000.0,
            lambda: asyncio.create_task(self._handle_retry(issue_id)),
        )
        self.state.retry_attempts[issue_id].timer_handle = handle

    async def _handle_retry(self, issue_id: str) -> None:
        """Handle a retry timer firing."""
        retry = self.state.retry_attempts.pop(issue_id, None)
        if not retry:
            return

        self.state.claimed.discard(issue_id)

        logger.info("Retry fired for %s (attempt %d)", retry.identifier, retry.attempt)

        # The next tick will pick up the issue again if it's still eligible

    def get_snapshot(self) -> dict[str, Any]:
        """Get a runtime state snapshot for the dashboard."""
        now = time.time()
        running_list = []
        for entry in self.state.running.values():
            running_list.append({
                "issue_id": entry.issue_id,
                "issue_identifier": entry.issue_identifier,
                "state": entry.issue.get("status", "unknown"),
                "session_id": entry.session_id,
                "turn_count": entry.turn_count,
                "last_event": entry.last_event,
                "last_message": entry.last_message,
                "started_at": entry.started_at,
                "last_event_at": entry.last_event_at,
                "tokens": {
                    "input_tokens": entry.usage.input_tokens,
                    "output_tokens": entry.usage.output_tokens,
                    "total_tokens": entry.usage.total_tokens,
                },
            })

        retrying_list = []
        for retry in self.state.retry_attempts.values():
            retrying_list.append({
                "issue_id": retry.issue_id,
                "issue_identifier": retry.identifier,
                "attempt": retry.attempt,
                "due_at": retry.due_at,
                "error": retry.error,
            })

        # Calculate active runtime
        active_seconds = sum(
            now - e.started_at for e in self.state.running.values()
        )

        return {
            "status": "running" if self._running else "stopped",
            "uptime_seconds": now - self.state.started_at,
            "counts": {
                "running": len(self.state.running),
                "retrying": len(self.state.retry_attempts),
                "completed": len(self.state.completed),
            },
            "running": running_list,
            "retrying": retrying_list,
            "totals": {
                "input_tokens": self.state.total_usage.input_tokens,
                "output_tokens": self.state.total_usage.output_tokens,
                "total_tokens": self.state.total_usage.total_tokens,
                "seconds_running": self.state.total_seconds_running + active_seconds,
            },
        }


def sanitize_key(identifier: str) -> str:
    """Helper to sanitize workspace key."""
    import re
    return re.sub(r"[^A-Za-z0-9._-]", "_", identifier)
