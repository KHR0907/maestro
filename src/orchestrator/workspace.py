"""Workspace manager — per-issue workspace isolation."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


def sanitize_workspace_key(identifier: str) -> str:
    """Replace characters not in [A-Za-z0-9._-] with underscore."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", identifier)


@dataclass
class WorkspaceInfo:
    path: Path
    key: str
    created_now: bool


class WorkspaceManager:
    """Manages per-issue workspace directories."""

    def __init__(
        self,
        root: str | Path,
        hooks_config: dict | None = None,
        hook_timeout_ms: int = 60000,
    ):
        self.root = Path(root).resolve()
        self.hooks = hooks_config or {}
        self.hook_timeout_ms = hook_timeout_ms

    async def ensure_workspace(
        self,
        issue_identifier: str,
        repo_url: str | None = None,
        default_branch: str = "main",
    ) -> WorkspaceInfo:
        """Create or reuse a workspace for an issue.

        If repo_url is provided and the workspace is new, the repo is cloned
        automatically and a feature branch is created.
        """
        key = sanitize_workspace_key(issue_identifier)
        workspace_path = self.root / key

        # Safety: verify path is under root
        resolved = workspace_path.resolve()
        if not str(resolved).startswith(str(self.root)):
            raise ValueError(
                f"Workspace path escapes root: {resolved} not under {self.root}"
            )

        created_now = not workspace_path.exists()
        workspace_path.mkdir(parents=True, exist_ok=True)

        if created_now:
            logger.info("Created workspace: %s", workspace_path)

            # Auto-clone repo if repo_url is provided
            if repo_url:
                try:
                    await self._clone_repo(workspace_path, repo_url, default_branch, issue_identifier)
                except Exception as e:
                    logger.warning("Clone failed, continuing with empty workspace: %s", e)

            after_create = self.hooks.get("after_create")
            if after_create:
                try:
                    await self._run_hook("after_create", after_create, workspace_path)
                except Exception as e:
                    # Fatal: remove partially created workspace
                    logger.error("after_create hook failed, removing workspace: %s", e)
                    shutil.rmtree(workspace_path, ignore_errors=True)
                    raise

        return WorkspaceInfo(path=workspace_path, key=key, created_now=created_now)

    async def _clone_repo(
        self,
        workspace_path: Path,
        repo_url: str,
        default_branch: str,
        issue_identifier: str,
    ) -> None:
        """Clone a repository into the workspace and create a feature branch."""
        timeout_s = self.hook_timeout_ms / 1000.0
        branch_name = f"agent/{sanitize_workspace_key(issue_identifier)}-fix"

        # Clone into the workspace directory (clone into '.' since dir already exists)
        clone_cmd = f"git clone --branch {default_branch} --single-branch {repo_url} ."
        logger.info("Cloning %s (%s) into %s", repo_url, default_branch, workspace_path)

        proc = await asyncio.create_subprocess_shell(
            clone_cmd,
            cwd=str(workspace_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
            if proc.returncode != 0:
                error_msg = stderr.decode(errors="replace") if stderr else "unknown error"
                logger.error("Git clone failed: %s", error_msg)
                raise RuntimeError(f"Git clone failed (exit {proc.returncode}): {error_msg}")
            logger.info("Clone completed successfully")
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"Git clone timed out after {timeout_s}s")

        # Create feature branch
        branch_cmd = f"git checkout -b {branch_name}"
        proc = await asyncio.create_subprocess_shell(
            branch_cmd,
            cwd=str(workspace_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            await asyncio.wait_for(proc.communicate(), timeout=30)
            logger.info("Created branch: %s", branch_name)
        except Exception as e:
            logger.warning("Failed to create branch %s: %s", branch_name, e)

    async def run_before_run_hook(self, workspace_path: Path) -> None:
        """Run before_run hook if configured."""
        hook = self.hooks.get("before_run")
        if hook:
            await self._run_hook("before_run", hook, workspace_path)

    async def run_after_run_hook(self, workspace_path: Path) -> None:
        """Run after_run hook if configured (failure ignored)."""
        hook = self.hooks.get("after_run")
        if hook:
            try:
                await self._run_hook("after_run", hook, workspace_path)
            except Exception as e:
                logger.warning("after_run hook failed (ignored): %s", e)

    async def cleanup_workspace(self, issue_identifier: str) -> None:
        """Remove a workspace for a terminal issue."""
        key = sanitize_workspace_key(issue_identifier)
        workspace_path = self.root / key

        if not workspace_path.exists():
            return

        # Run before_remove hook
        hook = self.hooks.get("before_remove")
        if hook:
            try:
                await self._run_hook("before_remove", hook, workspace_path)
            except Exception as e:
                logger.warning("before_remove hook failed (ignored): %s", e)

        logger.info("Cleaning up workspace: %s", workspace_path)
        shutil.rmtree(workspace_path, ignore_errors=True)

    async def _run_hook(self, name: str, script: str, cwd: Path) -> None:
        """Execute a hook script in the workspace directory."""
        logger.info("Running %s hook in %s", name, cwd)
        timeout_s = self.hook_timeout_ms / 1000.0

        proc = await asyncio.create_subprocess_shell(
            script,
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
            if proc.returncode != 0:
                error_msg = stderr.decode(errors="replace") if stderr else "unknown error"
                raise RuntimeError(
                    f"{name} hook failed (exit {proc.returncode}): {error_msg}"
                )
            logger.info("%s hook completed successfully", name)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"{name} hook timed out after {timeout_s}s")
