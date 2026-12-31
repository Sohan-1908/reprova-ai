import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints

from app.agents.coder import MAX_FILE_CHARS
from app.agents.loop import Step
from app.db.models import DatasetStatus, ProjectStatus, RunStatus, Verdict
from app.experiments.checklist import Checklist
from app.schemas.experiment import ResourceLimits
from app.schemas.plan import FromTable


class CatalogFileRead(FromTable):
    name: str
    size: int


class CatalogRead(FromTable):
    key: str
    name: str
    description: str
    terms: str
    files: list[CatalogFileRead]
    source: str  # where the files are downloaded from


class DatasetRead(FromTable):
    id: uuid.UUID
    name: str
    catalog_key: str | None
    status: DatasetStatus
    error: str | None
    files: list[dict[str, Any]]


class ProjectCreate(BaseModel):
    dataset_id: uuid.UUID


class ProjectEdit(BaseModel):
    content_hash: str  # of the code that was edited
    files: dict[str, Annotated[str, StringConstraints(max_length=MAX_FILE_CHARS)]]


class ChangeApproval(BaseModel):
    content_hash: str  # of the critic's change that was shown


class RunApproval(BaseModel):
    content_hash: str  # of the code and data that were shown
    limits: ResourceLimits


class ProjectSummary(FromTable):
    id: uuid.UUID
    plan_id: uuid.UUID
    status: ProjectStatus
    error: str | None
    outdated: bool  # the plan was changed since, so this code can no longer be run
    created_at: datetime


class RunSummary(FromTable):
    id: uuid.UUID
    status: RunStatus
    verdict: Verdict | None = None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class CheckRead(BaseModel):
    passed: bool
    problem: str | None
    log: str
    estimated_seconds: float | None


class ChangeRead(BaseModel):
    """The change from an earlier run that this code started with."""

    run_id: uuid.UUID | None  # none if that run was deleted
    measured: float
    kind: str
    title: str
    because: str
    applied: bool
    diff: str  # from the code of that run to this code


class ProjectRead(ProjectSummary):
    name: str
    paper_id: uuid.UUID
    model: str | None
    files: dict[str, str]
    editable: list[str]
    choices: list[str]
    checklist: Checklist  # from the plan to the places in the code
    check: CheckRead | None
    repairs_left: int
    steps: list[Step]  # what the coding agent did
    change: ChangeRead | None
    content_hash: str
    mentions_result: list[str]  # files that contain the number they should measure
    dataset: DatasetRead
    limits: ResourceLimits  # from the plan
    max_limits: ResourceLimits
    runs: list[RunSummary]


class MetricRead(FromTable):
    name: str
    value: float
    unit: str
    split: str


class ArtifactRead(FromTable):
    name: str
    size: int
    sha256: str


class Target(BaseModel):
    metric: str
    unit: str
    reported_value: float


class ResumeApproval(BaseModel):
    content_hash: str  # of the code, data and checkpoint


class ResumedRead(BaseModel):
    run_id: uuid.UUID | None  # none if that run was deleted
    seconds: float  # before this run


class RunRead(RunSummary):
    name: str
    project_id: uuid.UUID | None
    plan_id: uuid.UUID | None
    paper_id: uuid.UUID | None
    cancel_requested: bool
    exit_code: int | None
    code_hash: str
    approved_hash: str | None
    config: dict[str, Any]
    limits: ResourceLimits
    data: dict[str, Any] | None
    environment: dict[str, Any] | None
    target: Target | None
    metrics: list[MetricRead]
    artifacts: list[ArtifactRead]
    resumed: ResumedRead | None  # the earlier run that this one continued
    resume_hash: str | None  # what an approval to continue this run names, if that is possible


class UsagePoint(BaseModel):
    seconds: float  # since the start of the run
    cpus: float
    memory_mb: float


class LogRead(BaseModel):
    text: str
    offset: int  # where to continue reading
