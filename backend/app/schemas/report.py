"""The reproducibility report of one run."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.db.models import RunStatus, Verdict
from app.experiments.fairness import Condition
from app.retrieval.quotes import Citation
from app.schemas.agents import AgentRunRead
from app.schemas.experiment import Provenance, ResourceLimits
from app.schemas.plan import EvidenceRead, FromTable


class ReportSetting(BaseModel):
    path: str
    label: str
    value: Any
    provenance: Provenance
    rationale: str | None
    evidence: list[EvidenceRead]


class Report(BaseModel):
    """Everything the verdict is based on, as it was when the run ended."""

    name: str
    paper_id: uuid.UUID
    paper_title: str | None
    paper_source: str | None

    verdict: Verdict
    reasons: list[str]  # why this verdict, in the order the rules were applied
    metric: str
    unit: str
    higher_is_better: bool
    reported_value: float
    evidence: list[EvidenceRead]
    measured_value: float | None
    difference: float | None  # measured minus reported
    relative_difference: float | None  # in percent of the reported value
    tolerance: float  # the one that was used
    planned_tolerance: float  # the one in the plan
    conditions: list[Condition] = []  # empty in reports from before Milestone 9

    settings: list[ReportSetting]
    unread_settings: list[str]
    choices: list[str]
    limitations: list[str]

    run_status: RunStatus
    run_error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    model: str | None
    edited_files: list[str]
    code_hash: str
    approved_hash: str | None
    data: dict[str, Any] | None
    limits: ResourceLimits
    environment: dict[str, Any] | None


class PossibleReason(BaseModel):
    text: str
    facts: list[str]  # the recorded facts it builds on, in words
    check: str


class ProposedChange(BaseModel):
    """What the critic wants to try next. Nothing happens until the user approves it."""

    content_hash: str  # of everything below; the approval names it
    kind: Literal["code", "setting"]
    title: str
    instruction: str
    because: str
    code: list[dict[str, str]]  # {file, text} of the lines to change, found in the code
    facts: list[str]  # recorded facts that the code does not follow
    evidence: list[Citation]  # confirmed quotes from the paper
    setting: str | None
    value: str | None
    old_value: str | None


class Explanation(BaseModel):
    """What the critic concluded."""

    model: str
    reasons: list[PossibleReason]
    removed: int  # reasons that did not name a recorded fact
    change: ProposedChange | None = None
    refused: str | None = None  # why a change it proposed was not accepted
    steps: list[dict[str, Any]] = []


class OtherRun(FromTable):
    id: uuid.UUID
    status: RunStatus
    verdict: Verdict | None
    measured_value: float | None
    created_at: datetime


class ReportRead(BaseModel):
    run_id: uuid.UUID
    project_id: uuid.UUID
    plan_id: uuid.UUID
    report: Report
    explanation: Explanation | None  # of the critic
    review: AgentRunRead | None  # the critic's latest work, while it runs and after
    improved_by: uuid.UUID | None  # the code that was made with the critic's change
    other_runs: list[OtherRun]  # of the same result, so that a lucky one does not stand alone


class Comparison(BaseModel):
    """The numbers of a report, without the rest."""

    metric: str
    unit: str
    reported_value: float
    measured_value: float | None
    tolerance: float


class RecentRun(BaseModel):
    id: uuid.UUID
    name: str
    status: RunStatus
    verdict: Verdict | None
    paper_title: str | None
    created_at: datetime
    comparison: Comparison | None  # once the run has a report
