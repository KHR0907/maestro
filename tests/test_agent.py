"""Tests for agent tools and workspace safety."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest

from src.agent.tools import _validate_path, execute_tool
from src.agent.workpad import Workpad


def test_validate_path_inside_workspace():
    workspace = Path("/tmp/test-workspace")
    result = _validate_path(workspace, "src/main.py")
    # On macOS, /tmp resolves to /private/tmp
    assert str(result).endswith("test-workspace/src/main.py")


def test_validate_path_outside_workspace():
    workspace = Path("/tmp/test-workspace")
    with pytest.raises(PermissionError):
        _validate_path(workspace, "../../etc/passwd")


def test_validate_path_absolute_outside():
    workspace = Path("/tmp/test-workspace")
    with pytest.raises(PermissionError):
        _validate_path(workspace, "/etc/passwd")


@pytest.mark.asyncio
async def test_run_command():
    with tempfile.TemporaryDirectory() as tmpdir:
        result = await execute_tool(
            "run_command", {"command": "echo hello"}, Path(tmpdir)
        )
        assert "hello" in result


@pytest.mark.asyncio
async def test_write_and_read_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        ws = Path(tmpdir)

        # Write
        result = await execute_tool(
            "write_file",
            {"path": "test.txt", "content": "hello world"},
            ws,
        )
        assert "written" in result.lower()

        # Read
        result = await execute_tool("read_file", {"path": "test.txt"}, ws)
        assert result == "hello world"


@pytest.mark.asyncio
async def test_read_nonexistent_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        result = await execute_tool(
            "read_file", {"path": "nope.txt"}, Path(tmpdir)
        )
        assert "not found" in result.lower()


@pytest.mark.asyncio
async def test_list_files():
    with tempfile.TemporaryDirectory() as tmpdir:
        ws = Path(tmpdir)
        (ws / "file1.py").write_text("x")
        (ws / "file2.py").write_text("y")
        (ws / "subdir").mkdir()

        result = await execute_tool("list_files", {"path": "."}, ws)
        assert "file1.py" in result
        assert "file2.py" in result
        assert "subdir" in result


@pytest.mark.asyncio
async def test_search_files():
    with tempfile.TemporaryDirectory() as tmpdir:
        ws = Path(tmpdir)
        (ws / "test.py").write_text("def hello():\n    pass\n")
        (ws / "other.py").write_text("def goodbye():\n    pass\n")

        result = await execute_tool(
            "search_files", {"pattern": "hello", "path": "."}, ws
        )
        assert "hello" in result


@pytest.mark.asyncio
async def test_git_operations():
    with tempfile.TemporaryDirectory() as tmpdir:
        ws = Path(tmpdir)
        # Init a git repo
        await execute_tool("run_command", {"command": "git init"}, ws)
        result = await execute_tool(
            "git_operations", {"command": "status"}, ws
        )
        assert "branch" in result.lower() or "nothing to commit" in result.lower() or "no commits" in result.lower()


@pytest.mark.asyncio
async def test_write_file_path_traversal():
    with tempfile.TemporaryDirectory() as tmpdir:
        result = await execute_tool(
            "write_file",
            {"path": "../../etc/evil.txt", "content": "bad"},
            Path(tmpdir),
        )
        assert "error" in result.lower()


@pytest.mark.asyncio
async def test_command_timeout():
    with tempfile.TemporaryDirectory() as tmpdir:
        result = await execute_tool(
            "run_command",
            {"command": "sleep 10", "timeout": 1},
            Path(tmpdir),
        )
        assert "timed out" in result.lower()


@pytest.mark.asyncio
async def test_unknown_tool():
    with tempfile.TemporaryDirectory() as tmpdir:
        result = await execute_tool("nonexistent_tool", {}, Path(tmpdir))
        assert "unknown" in result.lower()


def test_workpad_render():
    wp = Workpad(
        issue_identifier="PROJ-001",
        branch="agent/PROJ-001-fix",
        turn=5,
        max_turns=30,
    )
    wp.add_change("src/main.py", "Fixed login bug")
    wp.add_change("tests/test_main.py", "Added test")
    wp.set_test_results(passed=10, failed=0)
    wp.set_pr("https://github.com/org/repo/pull/1")

    rendered = wp.render()
    assert "PROJ-001" in rendered
    assert "agent/PROJ-001-fix" in rendered
    assert "src/main.py" in rendered
    assert "10 tests passed" in rendered
    assert "Pull Request" in rendered


def test_workpad_render_with_failures():
    wp = Workpad(issue_identifier="PROJ-002", turn=3, max_turns=30)
    wp.set_test_results(passed=8, failed=2)
    rendered = wp.render()
    assert "8 passed" in rendered
    assert "2 failed" in rendered
