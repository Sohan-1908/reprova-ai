"""What is known about a paper, and several papers side by side. Everything has checked quotes."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.agents.loop import Step
from app.db.models import AgentStatus
from app.retrieval.quotes import CheckedStatement
from app.schemas.agents import AgentRunRead
from app.schemas.plan import FromTable

MAX_COMPARED = 4  # papers; more do not fit into one request or on a screen


class Aspect(StrEnum):
    """What the analyst looks for, in the order of the page."""

    PROBLEM = "problem"
    CONTRIBUTIONS = "contributions"
    METHOD = "method"
    DATASETS = "datasets"
    BASELINES = "baselines"
    METRICS = "metrics"
    TRAINING = "training"
    RESULTS = "results"
    LIMITATIONS = "limitations"


class ProfileEntry(CheckedStatement):
    aspect: Aspect


class ProfileRead(FromTable):
    entries: list[ProfileEntry]
    steps: list[Step]
    model: str
    created_at: datetime


class AnalysisRead(BaseModel):
    profile: ProfileRead | None
    work: AgentRunRead | None  # the analyst's latest work


class ComparisonCreate(BaseModel):
    paper_ids: Annotated[list[uuid.UUID], Field(min_length=2, max_length=MAX_COMPARED)]
    focus: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
        | None
    ) = None


class ComparedPaper(BaseModel):
    id: uuid.UUID
    title: str
    year: int | None
    entries: list[ProfileEntry]


class EntryRef(BaseModel):
    paper_id: uuid.UUID
    entry: int  # position in the entries of that paper


class Point(BaseModel):
    """One thing that the papers have in common or differ in. The entries hold the quotes."""

    kind: Literal["agree", "differ"]
    text: str
    entries: list[EntryRef]


class ComparisonSummary(FromTable):
    id: uuid.UUID
    title: str
    focus: str | None
    status: AgentStatus
    created_at: datetime


class ComparisonRead(ComparisonSummary):
    workspace_id: uuid.UUID
    papers: list[ComparedPaper]
    points: list[Point]
    removed: int
    model: str | None
    work: AgentRunRead | None
