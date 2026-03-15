"""SQLAlchemy models for the issue tracker."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.ext.asyncio import AsyncAttrs, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(AsyncAttrs, DeclarativeBase):
    pass


class IssueStatus(str, enum.Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    HUMAN_REVIEW = "human_review"
    MERGING = "merging"
    DONE = "done"
    REWORK = "rework"
    CANCELLED = "cancelled"


# FSM: valid transitions as {from_status: [to_statuses]}
VALID_TRANSITIONS: dict[IssueStatus, list[IssueStatus]] = {
    IssueStatus.TODO: [IssueStatus.IN_PROGRESS, IssueStatus.CANCELLED],
    IssueStatus.IN_PROGRESS: [IssueStatus.HUMAN_REVIEW, IssueStatus.CANCELLED],
    IssueStatus.HUMAN_REVIEW: [IssueStatus.MERGING, IssueStatus.REWORK],
    IssueStatus.REWORK: [IssueStatus.IN_PROGRESS],
    IssueStatus.MERGING: [IssueStatus.DONE],
    IssueStatus.DONE: [],
    IssueStatus.CANCELLED: [],
}

TERMINAL_STATUSES = {IssueStatus.DONE, IssueStatus.CANCELLED}
ACTIVE_STATUSES = {IssueStatus.TODO, IssueStatus.IN_PROGRESS, IssueStatus.REWORK}


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    repo_url: Mapped[str | None] = mapped_column(String(500))
    default_branch: Mapped[str] = mapped_column(String(100), default="main")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now()
    )
    issue_seq: Mapped[int] = mapped_column(Integer, default=0)

    issues: Mapped[list[Issue]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    identifier: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[IssueStatus] = mapped_column(
        Enum(IssueStatus), default=IssueStatus.TODO, nullable=False
    )
    priority: Mapped[int] = mapped_column(Integer, default=3)  # 0=none, 1=urgent...4=low
    assignee: Mapped[str | None] = mapped_column(String(100))
    labels: Mapped[list | None] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    project: Mapped[Project] = relationship(back_populates="issues")
    comments: Mapped[list[Comment]] = relationship(
        back_populates="issue", cascade="all, delete-orphan"
    )


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    issue_id: Mapped[str] = mapped_column(String(36), ForeignKey("issues.id"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str] = mapped_column(String(100), default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now()
    )

    issue: Mapped[Issue] = relationship(back_populates="comments")


# Database engine setup
DATABASE_URL = "sqlite+aiosqlite:///maestro.db"

engine = create_async_engine(DATABASE_URL, echo=False)
async_session = async_sessionmaker(engine, expire_on_commit=False)


async def init_db() -> None:
    """Create all tables."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_session():
    """Dependency for FastAPI endpoints."""
    async with async_session() as session:
        yield session
