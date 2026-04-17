"""FastAPI router for the issue tracker."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.tracker.models import (
    Comment,
    Issue,
    IssueStatus,
    Project,
    VALID_TRANSITIONS,
    get_session,
)
from src.tracker.schemas import (
    CommentCreate,
    CommentResponse,
    IssueCreate,
    IssueResponse,
    IssueUpdate,
    ProjectCreate,
    ProjectResponse,
    ProjectUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["tracker"])


# --- Projects ---


@router.get("/projects", response_model=list[ProjectResponse])
async def list_projects(session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Project).order_by(Project.created_at.desc()))
    return result.scalars().all()


@router.post("/projects", response_model=ProjectResponse, status_code=201)
async def create_project(
    data: ProjectCreate, session: AsyncSession = Depends(get_session)
):
    existing = await session.execute(select(Project).where(Project.slug == data.slug))
    if existing.scalar_one_or_none():
        raise HTTPException(400, f"Project with slug '{data.slug}' already exists")

    project = Project(**data.model_dump())
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return project


@router.get("/projects/{slug}", response_model=ProjectResponse)
async def get_project(slug: str, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Project).where(Project.slug == slug))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")
    return project


@router.patch("/projects/{slug}", response_model=ProjectResponse)
async def update_project(slug: str, data: ProjectUpdate, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Project).where(Project.slug == slug))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    await session.commit()
    await session.refresh(project)
    return project


@router.get("/projects/{slug}/issues", response_model=list[IssueResponse])
async def list_project_issues(
    slug: str,
    status: IssueStatus | None = None,
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(select(Project).where(Project.slug == slug))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    query = select(Issue).where(Issue.project_id == project.id)
    if status:
        query = query.where(Issue.status == status)
    query = query.order_by(Issue.priority.asc(), Issue.created_at.asc())
    result = await session.execute(query)
    return result.scalars().all()


# --- Issues ---


@router.post("/issues", response_model=IssueResponse, status_code=201)
async def create_issue(data: IssueCreate, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Project).where(Project.id == data.project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    # Auto-generate identifier
    project.issue_seq += 1
    identifier = f"{project.slug.upper()}-{project.issue_seq:03d}"

    issue = Issue(
        project_id=data.project_id,
        identifier=identifier,
        title=data.title,
        description=data.description,
        priority=data.priority,
        assignee=data.assignee,
        labels=data.labels,
    )
    session.add(issue)
    await session.commit()
    await session.refresh(issue)
    return issue


@router.get("/issues/{issue_id}", response_model=IssueResponse)
async def get_issue(issue_id: str, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(404, "Issue not found")
    return issue


@router.patch("/issues/{issue_id}", response_model=IssueResponse)
async def update_issue(
    issue_id: str, data: IssueUpdate, session: AsyncSession = Depends(get_session)
):
    result = await session.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(404, "Issue not found")

    update_data = data.model_dump(exclude_unset=True)

    # Enforce FSM transitions
    if "status" in update_data:
        new_status = update_data["status"]
        allowed = VALID_TRANSITIONS.get(issue.status, [])
        if new_status not in allowed:
            raise HTTPException(
                400,
                f"Invalid transition: {issue.status.value} -> {new_status.value}. "
                f"Allowed: {[s.value for s in allowed]}",
            )

    for key, value in update_data.items():
        setattr(issue, key, value)

    await session.commit()
    await session.refresh(issue)
    return issue


@router.delete("/issues/{issue_id}", status_code=204)
async def delete_issue(issue_id: str, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(404, "Issue not found")
    await session.delete(issue)
    await session.commit()


# --- Comments ---


@router.get("/issues/{issue_id}/comments", response_model=list[CommentResponse])
async def list_comments(issue_id: str, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Issue).where(Issue.id == issue_id))
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Issue not found")

    result = await session.execute(
        select(Comment).where(Comment.issue_id == issue_id).order_by(Comment.created_at.asc())
    )
    return result.scalars().all()


@router.post(
    "/issues/{issue_id}/comments", response_model=CommentResponse, status_code=201
)
async def create_comment(
    issue_id: str,
    data: CommentCreate,
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(select(Issue).where(Issue.id == issue_id))
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Issue not found")

    comment = Comment(issue_id=issue_id, body=data.body, author=data.author)
    session.add(comment)
    await session.commit()
    await session.refresh(comment)
    return comment


# --- Polling ---


@router.get("/poll", response_model=list[IssueResponse])
async def poll_issues(
    project: str = Query(..., description="Project slug"),
    status: IssueStatus = Query(IssueStatus.TODO, description="Issue status to poll"),
    session: AsyncSession = Depends(get_session),
):
    """Polling endpoint for the orchestrator."""
    result = await session.execute(select(Project).where(Project.slug == project))
    proj = result.scalar_one_or_none()
    if not proj:
        raise HTTPException(404, "Project not found")

    result = await session.execute(
        select(Issue)
        .where(Issue.project_id == proj.id, Issue.status == status)
        .order_by(Issue.priority.asc(), Issue.created_at.asc())
    )
    return result.scalars().all()
