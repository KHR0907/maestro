"""Dashboard REST API — orchestrator state and monitoring."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


def _get_orchestrator():
    from src.main import get_orchestrator
    orch = get_orchestrator()
    if not orch:
        raise HTTPException(503, "Orchestrator not running")
    return orch


@router.get("/state")
async def get_state() -> dict[str, Any]:
    """Get full orchestrator state snapshot."""
    orch = _get_orchestrator()
    snapshot = orch.get_snapshot()

    # Format uptime
    uptime_s = snapshot["uptime_seconds"]
    days = int(uptime_s // 86400)
    hours = int((uptime_s % 86400) // 3600)
    minutes = int((uptime_s % 3600) // 60)
    uptime_str = f"{days}d {hours}h {minutes}m"

    return {
        "status": snapshot["status"],
        "uptime": uptime_str,
        "agents": {
            "active": snapshot["counts"]["running"],
            "queued": snapshot["counts"]["retrying"],
            "completed_today": snapshot["counts"]["completed"],
        },
        "llm": {
            "primary": orch.config.llm.primary.model,
            "fallback": orch.config.llm.fallback.model if orch.config.llm.fallback else None,
            "tokens_today": {
                "input": snapshot["totals"]["input_tokens"],
                "output": snapshot["totals"]["output_tokens"],
                "estimated_cost_usd": _estimate_cost(snapshot["totals"]),
            },
        },
    }


@router.get("/agents")
async def list_agents() -> list[dict[str, Any]]:
    """List active agents."""
    orch = _get_orchestrator()
    return orch.get_snapshot()["running"]


@router.get("/agents/{agent_id}")
async def get_agent(agent_id: str) -> dict[str, Any]:
    """Get agent detail."""
    orch = _get_orchestrator()
    entry = orch.state.running.get(agent_id)
    if not entry:
        raise HTTPException(404, "Agent not found")

    return {
        "issue_id": entry.issue_id,
        "issue_identifier": entry.issue_identifier,
        "status": "running",
        "workspace_path": str(entry.workspace_path),
        "started_at": entry.started_at,
        "turn_count": entry.turn_count,
        "last_event": entry.last_event,
        "last_message": entry.last_message,
        "last_event_at": entry.last_event_at,
        "tokens": {
            "input_tokens": entry.usage.input_tokens,
            "output_tokens": entry.usage.output_tokens,
            "total_tokens": entry.usage.total_tokens,
        },
    }


@router.get("/agents/{agent_id}/logs")
async def agent_logs_stream(agent_id: str):
    """Stream agent events via SSE. Also serves historical logs for finished agents."""
    orch = _get_orchestrator()

    # Check if agent is currently running
    if agent_id in orch.state.running:
        async def live_event_generator():
            last_event_at = 0.0
            while True:
                entry = orch.state.running.get(agent_id)
                if not entry:
                    # Agent just finished — send any remaining history then close
                    finished = orch.state.finished_logs.get(agent_id)
                    if finished:
                        for ev in finished.events:
                            if ev["timestamp"] > last_event_at:
                                yield f"data: {json.dumps(ev)}\n\n"
                    yield f"data: {json.dumps({'event': 'agent_finished'})}\n\n"
                    break

                if entry.last_event_at and entry.last_event_at > last_event_at:
                    last_event_at = entry.last_event_at
                    yield f"data: {json.dumps({'event': entry.last_event, 'message': entry.last_message, 'turn': entry.turn_count, 'timestamp': entry.last_event_at})}\n\n"

                await asyncio.sleep(1)

        return StreamingResponse(
            live_event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    # Check if agent has finished logs (historical)
    finished = orch.state.finished_logs.get(agent_id)
    if finished:
        async def history_event_generator():
            for ev in finished.events:
                yield f"data: {json.dumps(ev)}\n\n"
            yield f"data: {json.dumps({'event': 'agent_finished'})}\n\n"

        return StreamingResponse(
            history_event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    raise HTTPException(404, "Agent not found")


@router.get("/usage")
async def get_usage() -> dict[str, Any]:
    """Get token usage statistics."""
    orch = _get_orchestrator()
    snapshot = orch.get_snapshot()
    totals = snapshot["totals"]

    return {
        "tokens": {
            "input": totals["input_tokens"],
            "output": totals["output_tokens"],
            "total": totals["total_tokens"],
        },
        "runtime_seconds": totals["seconds_running"],
        "estimated_cost_usd": _estimate_cost(totals),
        "agents": {
            "running": snapshot["counts"]["running"],
            "completed": snapshot["counts"]["completed"],
        },
    }


@router.post("/refresh")
async def trigger_refresh():
    """Manually trigger a poll cycle."""
    orch = _get_orchestrator()
    asyncio.create_task(orch._tick())
    return {"status": "refresh_triggered"}


def _estimate_cost(totals: dict[str, Any]) -> float:
    """Rough cost estimate based on token counts.

    Uses approximate Claude pricing as default reference.
    """
    input_cost = totals.get("input_tokens", 0) * 3.0 / 1_000_000  # $3/MTok
    output_cost = totals.get("output_tokens", 0) * 15.0 / 1_000_000  # $15/MTok
    return round(input_cost + output_cost, 4)
