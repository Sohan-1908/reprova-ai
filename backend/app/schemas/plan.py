import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.agents.loop import Step
from app.db.models import Decision, PlanStatus
from app.planning.mentions import Mention
from app.schemas.experiment import ExperimentSpec


class PlanCreate(BaseModel):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class TargetChoice(BaseModel):
    result_id: uuid.UUID


class PlanEdit(BaseModel):
    content_hash: str  # of the plan that was edited
    spec: ExperimentSpec


class PlanDecision(BaseModel):
    content_hash: str  # of the plan that was shown


class FromTable(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PlanSummary(FromTable):
    id: uuid.UUID
    paper_id: uuid.UUID
    goal: str
    status: PlanStatus
    error: str | None
    created_at: datetime


class EvidenceRead(FromTable):
    id: uuid.UUID
    chunk_id: uuid.UUID | None
    page: int
    section: str | None
    quote: str


class ResultRead(FromTable):
    id: uuid.UUID
    method: str
    dataset: str
    metric: str
    unit: str
    higher_is_better: bool
    value: float
    table_column: str | None
    evidence_ids: list[uuid.UUID]
    chosen: bool


class ApprovalRead(FromTable):
    decision: Decision
    content_hash: str
    created_at: datetime


class PlanRead(PlanSummary):
    model: str | None
    results: list[ResultRead]
    evidence: list[EvidenceRead]
    draft: ExperimentSpec | None
    spec: ExperimentSpec | None
    content_hash: str | None
    suggestions: dict[str, dict[str, Any]]
    mentions: dict[str, list[Mention]]  # where the paper gives another value, by setting
    blockers: list[str]
    steps: list[Step]  # what the planning agent did
    approvals: list[ApprovalRead]
