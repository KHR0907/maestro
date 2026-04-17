"""Agent runner — executes an agentic loop for a single issue."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.agent.tools import TOOL_DEFS, execute_tool
from src.agent.workpad import Workpad
from src.llm.base import LLMResponse, Message, TokenUsage, ToolCall
from src.llm.factory import LLMManager
from src.tracker.client import TrackerClient

logger = logging.getLogger(__name__)


@dataclass
class AgentEvent:
    """Event emitted by the agent runner to the orchestrator."""
    event: str  # session_started, turn_completed, turn_failed, tool_executed, finished
    issue_id: str
    issue_identifier: str
    timestamp: float = field(default_factory=time.time)
    usage: TokenUsage | None = None
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentResult:
    """Result of an agent run."""
    success: bool
    issue_id: str
    issue_identifier: str
    turns_used: int = 0
    total_usage: TokenUsage = field(default_factory=TokenUsage)
    error: str | None = None
    pr_url: str | None = None


class AgentRunner:
    """Runs an agentic loop for a single issue."""

    def __init__(
        self,
        llm_manager: LLMManager,
        tracker_client: TrackerClient,
        workspace: Path,
        issue: dict[str, Any],
        prompt: str,
        max_turns: int = 30,
        on_event: Callable[[AgentEvent], Any] | None = None,
    ):
        self.llm = llm_manager
        self.tracker = tracker_client
        self.workspace = workspace
        self.issue = issue
        self.prompt = prompt
        self.max_turns = max_turns
        self.on_event = on_event
        self._messages: list[Message] = []
        self._total_usage = TokenUsage()
        self.workpad = Workpad(
            issue_identifier=issue["identifier"],
            max_turns=max_turns,
        )

    async def run(self) -> AgentResult:
        """Execute the agent loop."""
        issue_id = self.issue["id"]
        identifier = self.issue["identifier"]

        await self._emit(AgentEvent(
            event="session_started",
            issue_id=issue_id,
            issue_identifier=identifier,
            message=f"Starting agent session for {identifier}",
        ))

        # Initialize conversation
        self._messages = [
            Message(role="system", content=self.prompt),
            Message(role="user", content=(
                f"Begin working on issue {identifier}: {self.issue['title']}\n\n"
                f"{self.issue.get('description', 'No description provided.')}"
            )),
        ]

        turns = 0
        try:
            while turns < self.max_turns:
                turns += 1
                self.workpad.turn = turns

                # Get LLM response
                response = await self.llm.chat(self._messages, TOOL_DEFS)
                self._accumulate_usage(response.usage)

                # Process response
                if response.tool_calls:
                    # Add assistant message with tool calls
                    self._messages.append(Message(
                        role="assistant",
                        content=response.content,
                        tool_calls=response.tool_calls,
                    ))

                    # Execute each tool call
                    for tc in response.tool_calls:
                        logger.info(
                            "Agent %s executing tool: %s", identifier, tc.name
                        )
                        result = await execute_tool(
                            tc.name,
                            tc.arguments,
                            self.workspace,
                            tracker_client=self.tracker,
                            issue_id=issue_id,
                        )
                        self._messages.append(Message(
                            role="tool",
                            content=result,
                            tool_call_id=tc.id,
                        ))

                        await self._emit(AgentEvent(
                            event="tool_executed",
                            issue_id=issue_id,
                            issue_identifier=identifier,
                            message=f"Executed {tc.name}",
                            data={"tool": tc.name},
                        ))

                        # Track file changes for workpad
                        if tc.name == "write_file" and "path" in tc.arguments:
                            self.workpad.add_change(
                                tc.arguments["path"],
                                "Created/modified",
                            )

                    await self._emit(AgentEvent(
                        event="turn_completed",
                        issue_id=issue_id,
                        issue_identifier=identifier,
                        usage=response.usage,
                        message=f"Turn {turns} completed with {len(response.tool_calls)} tool calls",
                    ))

                else:
                    # No tool calls — agent is done or providing final message
                    self._messages.append(Message(
                        role="assistant", content=response.content
                    ))

                    # Check if the agent explicitly says it's done
                    if response.stop_reason in ("end_turn", "stop"):
                        break

                    await self._emit(AgentEvent(
                        event="turn_completed",
                        issue_id=issue_id,
                        issue_identifier=identifier,
                        usage=response.usage,
                        message=f"Turn {turns} completed (no tool calls)",
                    ))
                    break  # No tool calls means done

            # Post workpad summary
            self.workpad.status = "Completed"
            await self.tracker.add_comment(
                issue_id, self.workpad.render(), author="agent"
            )

            # Transition issue to human_review
            try:
                await self.tracker.update_issue(issue_id, status="human_review")
                logger.info("Agent %s moved issue to human_review", identifier)
            except Exception as e:
                logger.warning("Failed to transition issue %s to human_review: %s", identifier, e)

            await self._emit(AgentEvent(
                event="finished",
                issue_id=issue_id,
                issue_identifier=identifier,
                usage=self._total_usage,
                message=f"Agent finished after {turns} turns",
            ))

            return AgentResult(
                success=True,
                issue_id=issue_id,
                issue_identifier=identifier,
                turns_used=turns,
                total_usage=self._total_usage,
                pr_url=self.workpad.pr_url,
            )

        except Exception as e:
            logger.exception("Agent %s failed: %s", identifier, e)
            self.workpad.status = "Failed"

            try:
                await self.tracker.add_comment(
                    issue_id,
                    f"Agent failed: {e}\n\n{self.workpad.render()}",
                    author="agent",
                )
            except Exception:
                pass

            await self._emit(AgentEvent(
                event="turn_failed",
                issue_id=issue_id,
                issue_identifier=identifier,
                message=str(e),
            ))

            return AgentResult(
                success=False,
                issue_id=issue_id,
                issue_identifier=identifier,
                turns_used=turns,
                total_usage=self._total_usage,
                error=str(e),
            )

    def _accumulate_usage(self, usage: TokenUsage) -> None:
        self._total_usage.input_tokens += usage.input_tokens
        self._total_usage.output_tokens += usage.output_tokens
        self._total_usage.total_tokens += usage.total_tokens

    async def _emit(self, event: AgentEvent) -> None:
        if self.on_event:
            try:
                result = self.on_event(event)
                if hasattr(result, "__await__"):
                    await result
            except Exception:
                logger.exception("Error in event callback")
