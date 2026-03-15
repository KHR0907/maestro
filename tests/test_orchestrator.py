"""Tests for orchestrator components."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from src.orchestrator.dispatcher import is_dispatch_eligible, select_candidates, sort_candidates
from src.orchestrator.workspace import WorkspaceManager, sanitize_workspace_key
from src.orchestrator.workflow import WorkflowLoader


# --- Workspace ---


def test_sanitize_workspace_key():
    assert sanitize_workspace_key("PROJ-001") == "PROJ-001"
    assert sanitize_workspace_key("My Project/v2") == "My_Project_v2"
    assert sanitize_workspace_key("issue#42 (test)") == "issue_42__test_"


@pytest.mark.asyncio
async def test_ensure_workspace_creates_dir():
    with tempfile.TemporaryDirectory() as tmpdir:
        mgr = WorkspaceManager(root=tmpdir)
        ws = await mgr.ensure_workspace("TEST-001")
        assert ws.path.exists()
        assert ws.created_now is True
        assert ws.key == "TEST-001"


@pytest.mark.asyncio
async def test_ensure_workspace_reuse():
    with tempfile.TemporaryDirectory() as tmpdir:
        mgr = WorkspaceManager(root=tmpdir)
        ws1 = await mgr.ensure_workspace("TEST-002")
        ws2 = await mgr.ensure_workspace("TEST-002")
        assert ws1.path == ws2.path
        assert ws1.created_now is True
        assert ws2.created_now is False


@pytest.mark.asyncio
async def test_cleanup_workspace():
    with tempfile.TemporaryDirectory() as tmpdir:
        mgr = WorkspaceManager(root=tmpdir)
        await mgr.ensure_workspace("TEST-003")
        assert (Path(tmpdir) / "TEST-003").exists()
        await mgr.cleanup_workspace("TEST-003")
        assert not (Path(tmpdir) / "TEST-003").exists()


@pytest.mark.asyncio
async def test_after_create_hook():
    with tempfile.TemporaryDirectory() as tmpdir:
        mgr = WorkspaceManager(
            root=tmpdir,
            hooks_config={"after_create": "touch hook_marker.txt"},
        )
        ws = await mgr.ensure_workspace("HOOK-001")
        assert (ws.path / "hook_marker.txt").exists()


@pytest.mark.asyncio
async def test_after_create_hook_failure():
    with tempfile.TemporaryDirectory() as tmpdir:
        mgr = WorkspaceManager(
            root=tmpdir,
            hooks_config={"after_create": "exit 1"},
        )
        with pytest.raises(RuntimeError):
            await mgr.ensure_workspace("HOOK-FAIL")
        # Workspace should be cleaned up on hook failure
        assert not (Path(tmpdir) / "HOOK-FAIL").exists()


# --- Workflow ---


def test_workflow_parse_with_frontmatter():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "WORKFLOW.md"
        path.write_text(
            "---\nagent:\n  max_turns: 20\n---\nYou are working on {{ issue.identifier }}."
        )
        loader = WorkflowLoader(path)
        wf = loader.load()
        assert wf.config["agent"]["max_turns"] == 20
        assert "{{ issue.identifier }}" in wf.prompt_template


def test_workflow_parse_no_frontmatter():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "WORKFLOW.md"
        path.write_text("Just a prompt template.")
        loader = WorkflowLoader(path)
        wf = loader.load()
        assert wf.config == {}
        assert wf.prompt_template == "Just a prompt template."


def test_workflow_render_prompt():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "WORKFLOW.md"
        path.write_text("---\n---\nWork on {{ issue.identifier }}: {{ issue.title }}")
        loader = WorkflowLoader(path)
        wf = loader.load()

        issue = {"identifier": "PROJ-001", "title": "Fix bug", "description": "details"}
        rendered = loader.render_prompt(wf, issue)
        assert "PROJ-001" in rendered
        assert "Fix bug" in rendered


def test_workflow_render_with_attempt():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "WORKFLOW.md"
        path.write_text("---\n---\n{% if attempt %}Retry #{{ attempt }}{% endif %}Work")
        loader = WorkflowLoader(path)
        wf = loader.load()

        rendered = loader.render_prompt(wf, {"identifier": "X", "title": "T"}, attempt=2)
        assert "Retry #2" in rendered


def test_workflow_missing_file_error():
    loader = WorkflowLoader("/nonexistent/WORKFLOW.md")
    with pytest.raises(FileNotFoundError):
        loader.load()


def test_workflow_hot_reload():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "WORKFLOW.md"
        path.write_text("---\nversion: 1\n---\nPrompt v1")
        loader = WorkflowLoader(path)
        wf1 = loader.load()
        assert wf1.config["version"] == 1

        # Update file
        path.write_text("---\nversion: 2\n---\nPrompt v2")
        wf2 = loader.load()
        assert wf2.config["version"] == 2
        assert "v2" in wf2.prompt_template


def test_workflow_bad_reload_keeps_last_good():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "WORKFLOW.md"
        path.write_text("---\nversion: 1\n---\nGood prompt")
        loader = WorkflowLoader(path)
        wf1 = loader.load()
        assert wf1.config["version"] == 1

        # Write invalid YAML
        path.write_text("---\n[invalid yaml\n---\nBad")
        wf2 = loader.load()
        # Should return last known good
        assert wf2.config["version"] == 1


# --- Dispatcher ---


def test_sort_candidates():
    issues = [
        {"id": "3", "identifier": "C", "priority": 3, "created_at": "2024-01-03"},
        {"id": "1", "identifier": "A", "priority": 1, "created_at": "2024-01-01"},
        {"id": "2", "identifier": "B", "priority": 1, "created_at": "2024-01-02"},
    ]
    sorted_issues = sort_candidates(issues)
    assert sorted_issues[0]["id"] == "1"  # priority 1, oldest
    assert sorted_issues[1]["id"] == "2"  # priority 1, newer
    assert sorted_issues[2]["id"] == "3"  # priority 3


def test_sort_null_priority_last():
    issues = [
        {"id": "1", "identifier": "A", "priority": None, "created_at": "2024-01-01"},
        {"id": "2", "identifier": "B", "priority": 2, "created_at": "2024-01-02"},
    ]
    sorted_issues = sort_candidates(issues)
    assert sorted_issues[0]["id"] == "2"
    assert sorted_issues[1]["id"] == "1"


def test_dispatch_eligible():
    issue = {
        "id": "1",
        "identifier": "PROJ-001",
        "title": "Test",
        "status": "todo",
    }
    assert is_dispatch_eligible(issue, running={}, claimed=set(), max_concurrent=5)


def test_dispatch_not_eligible_already_running():
    issue = {"id": "1", "identifier": "PROJ-001", "title": "Test", "status": "todo"}
    assert not is_dispatch_eligible(issue, running={"1": {}}, claimed=set(), max_concurrent=5)


def test_dispatch_not_eligible_max_concurrent():
    issue = {"id": "1", "identifier": "PROJ-001", "title": "Test", "status": "todo"}
    running = {"a": {}, "b": {}, "c": {}}
    assert not is_dispatch_eligible(issue, running=running, claimed=set(), max_concurrent=3)


def test_dispatch_not_eligible_terminal():
    issue = {"id": "1", "identifier": "PROJ-001", "title": "Test", "status": "done"}
    assert not is_dispatch_eligible(issue, running={}, claimed=set(), max_concurrent=5)


def test_dispatch_not_eligible_claimed():
    issue = {"id": "1", "identifier": "PROJ-001", "title": "Test", "status": "todo"}
    assert not is_dispatch_eligible(issue, running={}, claimed={"1"}, max_concurrent=5)


def test_select_candidates():
    issues = [
        {"id": "1", "identifier": "A", "title": "T1", "status": "todo", "priority": 2, "created_at": "2024-01-01"},
        {"id": "2", "identifier": "B", "title": "T2", "status": "todo", "priority": 1, "created_at": "2024-01-02"},
        {"id": "3", "identifier": "C", "title": "T3", "status": "done", "priority": 1, "created_at": "2024-01-03"},
    ]
    selected = select_candidates(issues, running={}, claimed=set(), max_concurrent=5)
    assert len(selected) == 2
    assert selected[0]["id"] == "2"  # higher priority
    assert selected[1]["id"] == "1"


def test_select_candidates_respects_concurrency():
    issues = [
        {"id": str(i), "identifier": f"I-{i}", "title": f"T{i}", "status": "todo", "priority": 3, "created_at": f"2024-01-0{i}"}
        for i in range(1, 6)
    ]
    selected = select_candidates(issues, running={"existing": {}}, claimed=set(), max_concurrent=3)
    assert len(selected) == 2  # 3 max - 1 running = 2 slots


def test_select_candidates_with_retry_cooldown():
    issues = [
        {"id": "1", "identifier": "A", "title": "T1", "status": "todo", "priority": 1, "created_at": "2024-01-01"},
        {"id": "2", "identifier": "B", "title": "T2", "status": "todo", "priority": 2, "created_at": "2024-01-02"},
    ]
    selected = select_candidates(
        issues, running={}, claimed=set(), max_concurrent=5, retry_cooldown={"1"}
    )
    assert len(selected) == 1
    assert selected[0]["id"] == "2"
