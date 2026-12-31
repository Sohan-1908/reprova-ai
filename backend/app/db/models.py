"""Tables needed by the milestones built so far. See docs/data-model.md for the planned rest."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 384  # BAAI/bge-small-en-v1.5; another size needs a migration and re-indexing


class PaperSource(StrEnum):
    UPLOAD = "upload"
    ARXIV = "arxiv"


class PaperStatus(StrEnum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    PARSING = "parsing"
    INDEXING = "indexing"
    READY = "ready"
    FAILED = "failed"


class ChunkType(StrEnum):
    ABSTRACT = "abstract"
    PARAGRAPH = "paragraph"
    CAPTION = "caption"
    TABLE = "table"
    REFERENCE = "reference"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"  # exited cleanly with valid metrics; says nothing about reproduction
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    OUT_OF_MEMORY = "out_of_memory"
    CANCELLED = "cancelled"


class PlanStatus(StrEnum):
    FINDING = "finding"  # the worker looks for the reported result
    CHOOSING = "choosing"  # waits for the user to choose the target
    DRAFTING = "drafting"  # the worker extracts settings and writes the plan
    REVIEW = "review"  # waits for the user to edit, approve or reject
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"


class Decision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class DatasetStatus(StrEnum):
    DOWNLOADING = "downloading"
    READY = "ready"
    FAILED = "failed"


class ProjectStatus(StrEnum):
    WRITING = "writing"  # the LLM writes the code, or fixes it after a failed check
    CHECKING = "checking"  # its tests and a trial run are executed in the sandbox
    REVIEW = "review"  # passed the check; waits for the user, who may start runs
    FAILED = "failed"


class Verdict(StrEnum):
    """Set by the rules in app/experiments/report.py, never by an LLM."""

    REPRODUCED = "reproduced"  # within the tolerance, under the conditions the report lists
    PARTIALLY_REPRODUCED = "partially_reproduced"  # within it, but part of the plan is unaccounted
    NOT_REPRODUCED = "not_reproduced"
    INCONCLUSIVE = "inconclusive"  # nothing was measured, or it cannot be trusted


class AgentName(StrEnum):
    SUPERVISOR = "supervisor"
    RESEARCH = "research"
    ANALYST = "analyst"
    COMPARER = "comparer"
    CRITIC = "critic"


class AgentStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class SearchStatus(StrEnum):
    WORKING = "working"
    DONE = "done"
    FAILED = "failed"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


def str_enum(enum: type[StrEnum], name: str) -> Enum:
    """Store enum values as text with a CHECK, which is easier to migrate than a PG enum."""
    return Enum(
        enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda members: [m.value for m in members],
    )


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: JSONB,
        list[dict[str, Any]]: JSONB,
    }


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(60), unique=True)  # in lower case
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UserSession(Base):
    """A browser that is signed in. Only the hash of its cookie is kept."""

    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Null if it is older than the first account, which then becomes its owner.
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Paper(Base):
    __tablename__ = "papers"
    __table_args__ = (UniqueConstraint("workspace_id", "content_hash"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    source: Mapped[PaperSource] = mapped_column(str_enum(PaperSource, "source"))
    source_url: Mapped[str | None] = mapped_column(Text)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"))
    file_name: Mapped[str | None] = mapped_column(Text)  # as uploaded, for display only
    content_hash: Mapped[str | None] = mapped_column(String(64))  # unknown until downloaded
    status: Mapped[PaperStatus] = mapped_column(
        str_enum(PaperStatus, "status"), default=PaperStatus.PENDING
    )
    error: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    authors: Mapped[list[str]] = mapped_column(default=list)
    abstract: Mapped[str | None] = mapped_column(Text)
    year: Mapped[int | None]
    page_count: Mapped[int | None]
    extraction_warnings: Mapped[list[str]] = mapped_column(default=list)
    tags: Mapped[list[str]] = mapped_column(default=list, server_default="[]")  # set by the user
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PaperSection(Base):
    __tablename__ = "paper_sections"
    __table_args__ = (
        UniqueConstraint("paper_id", "position"),
        CheckConstraint("page_start >= 1 AND page_end >= page_start", name="page_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("paper_sections.id", ondelete="CASCADE")
    )
    position: Mapped[int]
    heading: Mapped[str] = mapped_column(Text)
    page_start: Mapped[int]
    page_end: Mapped[int]


class PaperChunk(Base):
    __tablename__ = "paper_chunks"
    __table_args__ = (
        UniqueConstraint("paper_id", "position"),
        CheckConstraint("page_start >= 1 AND page_end >= page_start", name="page_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    section_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("paper_sections.id", ondelete="CASCADE")
    )
    position: Mapped[int]
    content_type: Mapped[ChunkType] = mapped_column(str_enum(ChunkType, "content_type"))
    text: Mapped[str] = mapped_column(Text)
    page_start: Mapped[int]
    page_end: Mapped[int]
    # [{page, x0, y0, x1, y1}], as fractions of the page from its top left corner
    regions: Mapped[list[dict[str, Any]]]
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIM))


class PaperProfile(Base):
    """What the analyst noted about a paper. Every entry has quotes that code found in it."""

    __tablename__ = "paper_profiles"

    paper_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True
    )
    entries: Mapped[list[dict[str, Any]]]  # app.schemas.profile.ProfileEntry
    steps: Mapped[list[dict[str, Any]]]
    model: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class RelatedSearch(Base):
    """The latest search on arXiv for papers close to this one."""

    __tablename__ = "related_searches"

    paper_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"))
    words: Mapped[str] = mapped_column(Text)  # sent to arXiv
    status: Mapped[SearchStatus] = mapped_column(str_enum(SearchStatus, "status"))
    error: Mapped[str | None] = mapped_column(Text)
    # {arxiv_id, title, authors, abstract, year, cited}, the closest first
    found: Mapped[list[dict[str, Any]]]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Comparison(Base):
    """Several papers side by side. A snapshot: later changes to a profile do not reach it."""

    __tablename__ = "comparisons"
    __table_args__ = (Index("ix_comparisons_workspace_id", "workspace_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    paper_ids: Mapped[list[str]]
    focus: Mapped[str | None] = mapped_column(Text)  # what the user wants to compare
    # app.schemas.profile.ComparedPaper and Point. No papers until all have a profile.
    papers: Mapped[list[dict[str, Any]]] = mapped_column(default=list)
    points: Mapped[list[dict[str, Any]]] = mapped_column(default=list)
    removed: Mapped[int] = mapped_column(default=0)  # points that rest on nothing in the papers
    model: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Conversation(Base):
    """A series of questions about one paper, or a question to all papers of a workspace.

    The first question serves as the title.
    """

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("(paper_id IS NULL) <> (workspace_id IS NULL)", name="one_subject"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    paper_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Exchange(Base):
    """A question and its checked answer. Questions that failed are not stored."""

    __tablename__ = "exchanges"
    __table_args__ = (Index("ix_exchanges_conversation_id", "conversation_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    question: Mapped[str] = mapped_column(Text)
    search_query: Mapped[str] = mapped_column(Text)  # the question as understood in context
    # [{text, citations: [{paper_id, chunk_id, page, section, quote}]}]. Empty without an answer.
    statements: Mapped[list[dict[str, Any]]]
    missing: Mapped[str | None] = mapped_column(Text)  # what the passages do not say
    removed: Mapped[int]  # statements dropped because no quote could be confirmed
    passages: Mapped[list[str]]  # chunk IDs given to the model, best first
    model: Mapped[str] = mapped_column(String(200))
    steps: Mapped[list[dict[str, Any]]] = mapped_column(default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class AgentRun(Base):
    """One piece of work by an agent. Its steps are stored while it works, so a page can follow."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_workspace_id", "workspace_id"),
        Index("ix_agent_runs_run_id", "run_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    agent: Mapped[AgentName] = mapped_column(str_enum(AgentName, "agent"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    # What it works on, besides the workspace.
    paper_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE")
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    comparison_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("comparisons.id", ondelete="CASCADE")
    )
    goal: Mapped[str] = mapped_column(Text)  # the question or goal, in the user's words
    status: Mapped[AgentStatus] = mapped_column(
        str_enum(AgentStatus, "status"), default=AgentStatus.QUEUED
    )
    steps: Mapped[list[dict[str, Any]]] = mapped_column(default=list)  # app.agents.loop.Step
    result: Mapped[dict[str, Any] | None]  # what it made, by ID; see app/agents/service.py
    tokens: Mapped[int] = mapped_column(default=0, server_default="0")  # read and written by LLMs
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class ExperimentPlan(Base):
    """A plan to reproduce one reported result. `spec` and `draft` are ExperimentSpec JSON."""

    __tablename__ = "experiment_plans"
    __table_args__ = (Index("ix_experiment_plans_paper_id", "paper_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"))
    goal: Mapped[str] = mapped_column(Text)  # the result to reproduce, in the user's words
    status: Mapped[PlanStatus] = mapped_column(
        str_enum(PlanStatus, "status"), default=PlanStatus.FINDING
    )
    error: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(200))
    draft: Mapped[dict[str, Any] | None]  # as extracted; tells later edits from paper values
    spec: Mapped[dict[str, Any] | None]  # as edited by the user
    content_hash: Mapped[str | None] = mapped_column(String(64))  # of `spec`
    # {path: {value, rationale}} proposed by the model for values the paper does not give
    suggestions: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # What the planning agent did, as app.agents.loop.Step
    steps: Mapped[list[dict[str, Any]]] = mapped_column(default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Evidence(Base):
    """A quote that was found in the paper by code. Never changed, so plans can refer to it."""

    __tablename__ = "evidence"
    __table_args__ = (Index("ix_evidence_plan_id", "plan_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_plans.id", ondelete="CASCADE")
    )
    # Lost if the paper is processed again; the quote and page remain.
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("paper_chunks.id", ondelete="SET NULL")
    )
    page: Mapped[int]
    section: Mapped[str | None] = mapped_column(Text)
    quote: Mapped[str] = mapped_column(Text)


class ReportedResult(Base):
    """A number the paper reports that matches the goal of a plan."""

    __tablename__ = "reported_results"
    __table_args__ = (
        UniqueConstraint("plan_id", "position"),
        Index(
            "uq_reported_results_chosen", "plan_id", unique=True, postgresql_where=text("chosen")
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_plans.id", ondelete="CASCADE")
    )
    position: Mapped[int]
    method: Mapped[str] = mapped_column(Text)
    dataset: Mapped[str] = mapped_column(Text)
    metric: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(Text)
    higher_is_better: Mapped[bool]
    value: Mapped[float]
    table_column: Mapped[str | None] = mapped_column(Text)  # header above the value, read by code
    evidence_ids: Mapped[list[str]]
    chosen: Mapped[bool] = mapped_column(default=False)


class Approval(Base):
    """A decision about one exact plan. It does not apply to a plan with another hash."""

    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_plan_id", "plan_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_plans.id", ondelete="CASCADE")
    )
    decision: Mapped[Decision] = mapped_column(str_enum(Decision, "decision"))
    content_hash: Mapped[str] = mapped_column(String(64))
    spec: Mapped[dict[str, Any]]  # what was decided on, kept when the plan is edited later
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class Dataset(Base):
    """Data files under storage/datasets/<id>. Never changed once ready."""

    __tablename__ = "datasets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"))
    name: Mapped[str] = mapped_column(String(200))
    catalog_key: Mapped[str | None] = mapped_column(String(64), unique=True)  # null for uploads
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # of an upload
    status: Mapped[DatasetStatus] = mapped_column(str_enum(DatasetStatus, "status"))
    error: Mapped[str | None] = mapped_column(Text)
    files: Mapped[list[dict[str, Any]]] = mapped_column(default=list)  # {name, size, sha256, rows}
    content_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class GeneratedProject(Base):
    """Code written for one approved plan and one dataset."""

    __tablename__ = "generated_projects"
    __table_args__ = (Index("ix_generated_projects_plan_id", "plan_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_plans.id", ondelete="CASCADE")
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"))
    plan_hash: Mapped[str] = mapped_column(String(64))  # the approved plan it was written for
    status: Mapped[ProjectStatus] = mapped_column(
        str_enum(ProjectStatus, "status"), default=ProjectStatus.WRITING
    )
    error: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(200))
    files: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {name: text}
    choices: Mapped[list[str]] = mapped_column(default=list)  # made by the LLM beyond the plan
    # {step, file, function}: where the LLM says it does each step of the plan
    step_links: Mapped[list[dict[str, Any]]] = mapped_column(default=list, server_default="[]")
    # {passed, problem, log, estimated_seconds} of the latest files; null until they are checked
    check_result: Mapped[dict[str, Any] | None]
    repairs_left: Mapped[int]
    # What the coding agent did, as app.agents.loop.Step
    steps: Mapped[list[dict[str, Any]]] = mapped_column(default=list, server_default="[]")
    # Set if this code improves on an earlier run: {run_id, measured, change, base, applied}
    change: Mapped[dict[str, Any] | None]
    edited_files: Mapped[list[str]] = mapped_column(
        default=list, server_default="[]"
    )  # by the user
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index(
            "ix_jobs_active",
            "created_at",
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[JobStatus] = mapped_column(
        str_enum(JobStatus, "status"), default=JobStatus.QUEUED
    )
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    lease_expires_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class ExperimentRun(Base):
    __tablename__ = "experiment_runs"
    __table_args__ = (Index("ix_experiment_runs_project_id", "project_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Null for the handwritten sample.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("generated_projects.id", ondelete="CASCADE")
    )
    approved_hash: Mapped[str | None] = mapped_column(String(64))  # code and data the user approved
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), unique=True)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[RunStatus] = mapped_column(
        str_enum(RunStatus, "status"), default=RunStatus.QUEUED
    )
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text)
    exit_code: Mapped[int | None]
    code_hash: Mapped[str] = mapped_column(String(64))
    edited_files: Mapped[list[str]] = mapped_column(default=list, server_default="[]")
    config: Mapped[dict[str, Any]]
    limits: Mapped[dict[str, Any]]
    data: Mapped[dict[str, Any] | None]  # {id, name, content_hash, files} of the dataset
    environment: Mapped[dict[str, Any] | None]
    # Set if this run continues a stopped one: {run_id, checkpoint (its hash), seconds before}
    resumed: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class RunReport(Base):
    """The verdict on a finished run and what it is based on. Written once, when the run ends."""

    __tablename__ = "run_reports"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE"), primary_key=True
    )
    verdict: Mapped[Verdict] = mapped_column(str_enum(Verdict, "verdict"))
    content: Mapped[dict[str, Any]]  # app.schemas.report.Report as JSON
    explanation: Mapped[dict[str, Any] | None]  # possible reasons from an LLM, if asked for
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class RunMetric(Base):
    __tablename__ = "run_metrics"
    __table_args__ = (UniqueConstraint("run_id", "name", "split"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experiment_runs.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    value: Mapped[float]
    unit: Mapped[str] = mapped_column(String(100))
    split: Mapped[str] = mapped_column(String(100))


class RunArtifact(Base):
    """A file under storage/runs/<run_id>/artifacts."""

    __tablename__ = "run_artifacts"
    __table_args__ = (UniqueConstraint("run_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experiment_runs.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
