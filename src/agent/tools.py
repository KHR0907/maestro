"""Agent tool definitions and workspace-scoped implementations."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

from src.llm.base import ToolDef

logger = logging.getLogger(__name__)


def _validate_path(workspace: Path, target: str) -> Path:
    """Validate that a path stays within the workspace."""
    resolved = (workspace / target).resolve()
    workspace_resolved = workspace.resolve()
    if not str(resolved).startswith(str(workspace_resolved)):
        raise PermissionError(
            f"Path '{target}' resolves outside workspace: {resolved}"
        )
    return resolved


# --- Tool Definitions ---

TOOL_DEFS: list[ToolDef] = [
    ToolDef(
        name="run_command",
        description="Execute a shell command in the workspace directory. Use for build, test, install, etc.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute"},
                "timeout": {"type": "integer", "description": "Timeout in seconds (default 120)", "default": 120},
            },
            "required": ["command"],
        },
    ),
    ToolDef(
        name="read_file",
        description="Read the contents of a file in the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path relative to workspace"},
            },
            "required": ["path"],
        },
    ),
    ToolDef(
        name="write_file",
        description="Create or overwrite a file in the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path relative to workspace"},
                "content": {"type": "string", "description": "File content to write"},
            },
            "required": ["path", "content"],
        },
    ),
    ToolDef(
        name="search_files",
        description="Search for a pattern in files using grep. Returns matching lines.",
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Search pattern (regex)"},
                "path": {"type": "string", "description": "Directory to search (relative to workspace)", "default": "."},
                "include": {"type": "string", "description": "File glob pattern to include (e.g. '*.py')"},
            },
            "required": ["pattern"],
        },
    ),
    ToolDef(
        name="list_files",
        description="List files and directories at a given path in the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path relative to workspace", "default": "."},
            },
        },
    ),
    ToolDef(
        name="git_operations",
        description="Execute git commands in the workspace (add, commit, push, branch, checkout, etc).",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Git subcommand and arguments (e.g. 'add -A', 'commit -m \"msg\"', 'push origin branch')"},
            },
            "required": ["command"],
        },
    ),
    ToolDef(
        name="create_pr",
        description="Create a GitHub pull request using gh CLI.",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "PR title"},
                "body": {"type": "string", "description": "PR body/description"},
                "base": {"type": "string", "description": "Base branch (default: main)", "default": "main"},
                "head": {"type": "string", "description": "Head branch name"},
            },
            "required": ["title", "body", "head"],
        },
    ),
    ToolDef(
        name="update_issue",
        description="Update the issue status or add a comment via the tracker API.",
        parameters={
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "New status (optional)", "enum": ["todo", "in_progress", "human_review", "merging", "done", "rework", "cancelled"]},
                "comment": {"type": "string", "description": "Comment to add (optional)"},
            },
        },
    ),
    ToolDef(
        name="run_tests",
        description="Run the project's test suite.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Test command to run (e.g. 'npm test', 'pytest')", "default": "npm test"},
                "timeout": {"type": "integer", "description": "Timeout in seconds (default 300)", "default": 300},
            },
        },
    ),
]


# --- Tool Implementations ---


async def execute_tool(
    tool_name: str,
    arguments: dict[str, Any],
    workspace: Path,
    tracker_client: Any = None,
    issue_id: str | None = None,
) -> str:
    """Execute a tool and return the result as a string."""
    try:
        if tool_name == "run_command":
            return await _run_command(workspace, arguments)
        elif tool_name == "read_file":
            return await _read_file(workspace, arguments)
        elif tool_name == "write_file":
            return await _write_file(workspace, arguments)
        elif tool_name == "search_files":
            return await _search_files(workspace, arguments)
        elif tool_name == "list_files":
            return await _list_files(workspace, arguments)
        elif tool_name == "git_operations":
            return await _git_operations(workspace, arguments)
        elif tool_name == "create_pr":
            return await _create_pr(workspace, arguments)
        elif tool_name == "update_issue":
            return await _update_issue(arguments, tracker_client, issue_id)
        elif tool_name == "run_tests":
            return await _run_tests(workspace, arguments)
        else:
            return f"Error: Unknown tool '{tool_name}'"
    except PermissionError as e:
        return f"Error: {e}"
    except Exception as e:
        logger.exception("Tool execution error: %s", tool_name)
        return f"Error executing {tool_name}: {e}"


async def _run_command(workspace: Path, args: dict) -> str:
    cmd = args["command"]
    timeout = args.get("timeout", 120)
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            cwd=str(workspace),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        output = stdout.decode(errors="replace")
        if stderr:
            output += "\nSTDERR:\n" + stderr.decode(errors="replace")
        if proc.returncode != 0:
            output += f"\nExit code: {proc.returncode}"
        return output[:50000]  # Truncate large outputs
    except asyncio.TimeoutError:
        proc.kill()
        return f"Error: Command timed out after {timeout}s"


async def _read_file(workspace: Path, args: dict) -> str:
    raw_path = args.get("path") or args.get("file_path") or args.get("filename") or args.get("file")
    if not raw_path:
        return "Error: Missing required parameter 'path'. Provide the file path relative to workspace."
    path = _validate_path(workspace, raw_path)
    if not path.exists():
        return f"Error: File not found: {raw_path}"
    if not path.is_file():
        return f"Error: Not a file: {raw_path}"
    content = path.read_text(errors="replace")
    if len(content) > 100000:
        content = content[:100000] + "\n... (truncated)"
    return content


async def _write_file(workspace: Path, args: dict) -> str:
    # LLMs sometimes use alternate key names for the path parameter
    raw_path = args.get("path") or args.get("file_path") or args.get("filename") or args.get("file")
    if not raw_path:
        return "Error: Missing required parameter 'path'. Provide the file path relative to workspace."
    content = args.get("content", "")
    path = _validate_path(workspace, raw_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return f"File written: {raw_path} ({len(content)} bytes)"


async def _search_files(workspace: Path, args: dict) -> str:
    pattern = args["pattern"]
    search_path = args.get("path", ".")
    include = args.get("include", "")
    _validate_path(workspace, search_path)

    cmd_parts = ["grep", "-rn", "--color=never"]
    if include:
        cmd_parts.extend(["--include", include])
    cmd_parts.extend([pattern, search_path])

    proc = await asyncio.create_subprocess_exec(
        *cmd_parts,
        cwd=str(workspace),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
    result = stdout.decode(errors="replace")
    return result[:50000] if result else "No matches found."


async def _list_files(workspace: Path, args: dict) -> str:
    target = _validate_path(workspace, args.get("path", "."))
    if not target.is_dir():
        return f"Error: Not a directory: {args.get('path', '.')}"
    entries = []
    for entry in sorted(target.iterdir()):
        prefix = "d " if entry.is_dir() else "f "
        entries.append(prefix + entry.name)
    return "\n".join(entries) if entries else "(empty directory)"


async def _git_operations(workspace: Path, args: dict) -> str:
    cmd = f"git {args['command']}"
    return await _run_command(workspace, {"command": cmd, "timeout": 60})


async def _create_pr(workspace: Path, args: dict) -> str:
    title = args["title"]
    body = args["body"]
    base = args.get("base", "main")
    head = args["head"]
    cmd = f'gh pr create --title "{title}" --body "{body}" --base {base} --head {head}'
    return await _run_command(workspace, {"command": cmd, "timeout": 60})


async def _update_issue(args: dict, tracker_client: Any, issue_id: str | None) -> str:
    if not tracker_client or not issue_id:
        return "Error: No tracker client or issue_id available"

    results = []
    if "status" in args and args["status"]:
        try:
            await tracker_client.update_issue(issue_id, status=args["status"])
            results.append(f"Status updated to: {args['status']}")
        except Exception as e:
            err_msg = str(e)
            if "Invalid transition" in err_msg:
                results.append(f"Status already compatible (skipped: {args['status']})")
            else:
                raise
    if "comment" in args and args["comment"]:
        await tracker_client.add_comment(issue_id, args["comment"], author="agent")
        results.append("Comment added")
    return "; ".join(results) if results else "No updates performed"


async def _run_tests(workspace: Path, args: dict) -> str:
    cmd = args.get("command", "npm test")
    timeout = args.get("timeout", 300)
    return await _run_command(workspace, {"command": cmd, "timeout": timeout})
