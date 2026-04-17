"""Pydantic schemas for the issue tracker API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from src.tracker.models import IssueStatus


# --- Project ---

class ProjectCreate(BaseModel):
    name: str = Field(..., max_length=255)
    slug: str = Field(..., max_length=100, pattern=r"^[a-z0-9-]+$")
    repo_url: str | None = None
    default_branch: str = "main"


class ProjectUpdate(BaseModel):
    name: str | None = None
    repo_url: str | None = None
    default_branch: str | None = None


class ProjectResponse(BaseModel):
    id: str
    name: str
    slug: str
    repo_url: str | None
    default_branch: str
    created_at: datetime

    model_config = {"from_attributes": True}


# --- Issue ---

class IssueCreate(BaseModel):
    project_id: str
    title: str = Field(..., max_length=500)
    description: str | None = None
    priority: int = Field(default=3, ge=0, le=4)
    assignee: str | None = None
    labels: list[str] = Field(default_factory=list)


class IssueUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    status: IssueStatus | None = None
    priority: int | None = Field(default=None, ge=0, le=4)
    assignee: str | None = None
    labels: list[str] | None = None


class IssueResponse(BaseModel):
    id: str
    project_id: str
    identifier: str
    title: str
    description: str | None
    status: IssueStatus
    priority: int
    assignee: str | None
    labels: list[str] | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# --- Comment ---

class CommentCreate(BaseModel):
    body: str
    author: str = "system"


class CommentResponse(BaseModel):
    id: str
    issue_id: str
    body: str
    author: str
    created_at: datetime

    model_config = {"from_attributes": True}
