"""Tests for the issue tracker API."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health(client: AsyncClient):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_create_and_list_projects(client: AsyncClient):
    # Create
    resp = await client.post(
        "/api/v1/projects",
        json={"name": "Test Project", "slug": "test-proj", "repo_url": "https://github.com/test/repo"},
    )
    assert resp.status_code == 201
    project = resp.json()
    assert project["name"] == "Test Project"
    assert project["slug"] == "test-proj"
    project_id = project["id"]

    # List
    resp = await client.get("/api/v1/projects")
    assert resp.status_code == 200
    projects = resp.json()
    assert len(projects) == 1
    assert projects[0]["id"] == project_id

    # Get by slug
    resp = await client.get("/api/v1/projects/test-proj")
    assert resp.status_code == 200
    assert resp.json()["id"] == project_id


@pytest.mark.asyncio
async def test_duplicate_project_slug(client: AsyncClient):
    await client.post(
        "/api/v1/projects", json={"name": "P1", "slug": "dupe"}
    )
    resp = await client.post(
        "/api/v1/projects", json={"name": "P2", "slug": "dupe"}
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_create_and_get_issue(client: AsyncClient):
    # Create project first
    resp = await client.post(
        "/api/v1/projects", json={"name": "Proj", "slug": "proj"}
    )
    project_id = resp.json()["id"]

    # Create issue
    resp = await client.post(
        "/api/v1/issues",
        json={
            "project_id": project_id,
            "title": "Fix login bug",
            "description": "Login fails on mobile",
            "priority": 1,
            "labels": ["bug"],
        },
    )
    assert resp.status_code == 201
    issue = resp.json()
    assert issue["title"] == "Fix login bug"
    assert issue["status"] == "todo"
    assert issue["identifier"] == "PROJ-001"
    assert issue["priority"] == 1
    issue_id = issue["id"]

    # Get issue
    resp = await client.get(f"/api/v1/issues/{issue_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == issue_id


@pytest.mark.asyncio
async def test_issue_identifier_autoincrement(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "Inc", "slug": "inc"}
    )
    project_id = resp.json()["id"]

    # Create 3 issues
    for i in range(3):
        resp = await client.post(
            "/api/v1/issues",
            json={"project_id": project_id, "title": f"Issue {i+1}"},
        )
        assert resp.status_code == 201

    resp = await client.get("/api/v1/projects/inc/issues")
    issues = resp.json()
    identifiers = [i["identifier"] for i in issues]
    assert "INC-001" in identifiers
    assert "INC-002" in identifiers
    assert "INC-003" in identifiers


@pytest.mark.asyncio
async def test_issue_fsm_valid_transitions(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "FSM", "slug": "fsm"}
    )
    project_id = resp.json()["id"]

    resp = await client.post(
        "/api/v1/issues",
        json={"project_id": project_id, "title": "FSM test"},
    )
    issue_id = resp.json()["id"]
    assert resp.json()["status"] == "todo"

    # todo -> in_progress
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}", json={"status": "in_progress"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"

    # in_progress -> human_review
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}", json={"status": "human_review"}
    )
    assert resp.status_code == 200

    # human_review -> merging
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}", json={"status": "merging"}
    )
    assert resp.status_code == 200

    # merging -> done
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}", json={"status": "done"}
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_issue_fsm_invalid_transition(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "Bad", "slug": "bad"}
    )
    project_id = resp.json()["id"]

    resp = await client.post(
        "/api/v1/issues",
        json={"project_id": project_id, "title": "Bad transition"},
    )
    issue_id = resp.json()["id"]

    # todo -> done (invalid)
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}", json={"status": "done"}
    )
    assert resp.status_code == 400

    # todo -> merging (invalid)
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}", json={"status": "merging"}
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_issue_rework_cycle(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "Rework", "slug": "rework"}
    )
    project_id = resp.json()["id"]

    resp = await client.post(
        "/api/v1/issues",
        json={"project_id": project_id, "title": "Rework test"},
    )
    issue_id = resp.json()["id"]

    # todo -> in_progress -> human_review -> rework -> in_progress
    await client.patch(f"/api/v1/issues/{issue_id}", json={"status": "in_progress"})
    await client.patch(f"/api/v1/issues/{issue_id}", json={"status": "human_review"})
    await client.patch(f"/api/v1/issues/{issue_id}", json={"status": "rework"})
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}", json={"status": "in_progress"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"


@pytest.mark.asyncio
async def test_comments(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "Cmt", "slug": "cmt"}
    )
    project_id = resp.json()["id"]

    resp = await client.post(
        "/api/v1/issues",
        json={"project_id": project_id, "title": "With comments"},
    )
    issue_id = resp.json()["id"]

    # Add comments
    resp = await client.post(
        f"/api/v1/issues/{issue_id}/comments",
        json={"body": "Starting work", "author": "agent"},
    )
    assert resp.status_code == 201
    assert resp.json()["body"] == "Starting work"

    resp = await client.post(
        f"/api/v1/issues/{issue_id}/comments",
        json={"body": "Done!", "author": "agent"},
    )
    assert resp.status_code == 201

    # List comments
    resp = await client.get(f"/api/v1/issues/{issue_id}/comments")
    assert resp.status_code == 200
    comments = resp.json()
    assert len(comments) == 2


@pytest.mark.asyncio
async def test_poll_endpoint(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "Poll", "slug": "poll"}
    )
    project_id = resp.json()["id"]

    # Create issues with different statuses
    for i in range(3):
        await client.post(
            "/api/v1/issues",
            json={"project_id": project_id, "title": f"Todo {i+1}"},
        )

    # Move one to in_progress
    resp = await client.get("/api/v1/projects/poll/issues")
    issues = resp.json()
    await client.patch(
        f"/api/v1/issues/{issues[0]['id']}", json={"status": "in_progress"}
    )

    # Poll for todo issues
    resp = await client.get("/api/v1/poll?project=poll&status=todo")
    assert resp.status_code == 200
    todo_issues = resp.json()
    assert len(todo_issues) == 2

    # Poll for in_progress
    resp = await client.get("/api/v1/poll?project=poll&status=in_progress")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


@pytest.mark.asyncio
async def test_delete_issue(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "Del", "slug": "del"}
    )
    project_id = resp.json()["id"]

    resp = await client.post(
        "/api/v1/issues",
        json={"project_id": project_id, "title": "Delete me"},
    )
    issue_id = resp.json()["id"]

    resp = await client.delete(f"/api/v1/issues/{issue_id}")
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/issues/{issue_id}")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_update_issue_fields(client: AsyncClient):
    resp = await client.post(
        "/api/v1/projects", json={"name": "Upd", "slug": "upd"}
    )
    project_id = resp.json()["id"]

    resp = await client.post(
        "/api/v1/issues",
        json={"project_id": project_id, "title": "Original", "priority": 3},
    )
    issue_id = resp.json()["id"]

    # Update title and priority
    resp = await client.patch(
        f"/api/v1/issues/{issue_id}",
        json={"title": "Updated", "priority": 1},
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Updated"
    assert resp.json()["priority"] == 1
