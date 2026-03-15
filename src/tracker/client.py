"""HTTP client for the Maestro tracker API.

Used by the orchestrator to interact with the tracker service.
"""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)


class TrackerClient:
    """Async HTTP client for the self-hosted issue tracker."""

    def __init__(self, base_url: str, api_token: str = ""):
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            headers = {}
            if self.api_token:
                headers["Authorization"] = f"Bearer {self.api_token}"
            self._session = aiohttp.ClientSession(
                base_url=self.base_url, headers=headers
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _request(
        self, method: str, path: str, **kwargs: Any
    ) -> dict | list | None:
        session = await self._get_session()
        async with session.request(method, path, **kwargs) as resp:
            if resp.status == 204:
                return None
            if resp.status >= 400:
                text = await resp.text()
                logger.error("Tracker API error: %s %s -> %d: %s", method, path, resp.status, text)
                raise TrackerAPIError(resp.status, text)
            return await resp.json()

    # --- Projects ---

    async def list_projects(self) -> list[dict]:
        return await self._request("GET", "/api/v1/projects")

    async def create_project(self, name: str, slug: str, repo_url: str | None = None) -> dict:
        return await self._request(
            "POST",
            "/api/v1/projects",
            json={"name": name, "slug": slug, "repo_url": repo_url},
        )

    async def get_project(self, slug: str) -> dict:
        return await self._request("GET", f"/api/v1/projects/{slug}")

    # --- Issues ---

    async def create_issue(
        self,
        project_id: str,
        title: str,
        description: str | None = None,
        priority: int = 3,
        labels: list[str] | None = None,
    ) -> dict:
        return await self._request(
            "POST",
            "/api/v1/issues",
            json={
                "project_id": project_id,
                "title": title,
                "description": description,
                "priority": priority,
                "labels": labels or [],
            },
        )

    async def get_issue(self, issue_id: str) -> dict:
        return await self._request("GET", f"/api/v1/issues/{issue_id}")

    async def update_issue(self, issue_id: str, **fields: Any) -> dict:
        return await self._request("PATCH", f"/api/v1/issues/{issue_id}", json=fields)

    async def delete_issue(self, issue_id: str) -> None:
        await self._request("DELETE", f"/api/v1/issues/{issue_id}")

    # --- Comments ---

    async def list_comments(self, issue_id: str) -> list[dict]:
        return await self._request("GET", f"/api/v1/issues/{issue_id}/comments")

    async def add_comment(self, issue_id: str, body: str, author: str = "agent") -> dict:
        return await self._request(
            "POST",
            f"/api/v1/issues/{issue_id}/comments",
            json={"body": body, "author": author},
        )

    # --- Polling ---

    async def poll(self, project_slug: str, status: str = "todo") -> list[dict]:
        return await self._request(
            "GET", "/api/v1/poll", params={"project": project_slug, "status": status}
        )

    async def fetch_issues_by_ids(self, issue_ids: list[str]) -> list[dict]:
        """Fetch current state of specific issues (for reconciliation)."""
        results = []
        for issue_id in issue_ids:
            try:
                issue = await self.get_issue(issue_id)
                results.append(issue)
            except TrackerAPIError:
                logger.warning("Failed to fetch issue %s during reconciliation", issue_id)
        return results


class TrackerAPIError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(f"Tracker API error {status}: {message}")
