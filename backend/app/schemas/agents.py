import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints

from app.agents.loop import Step
from app.db.models import AgentName, AgentStatus, PlanStatus, SearchStatus, Verdict
from app.schemas.chat import ExchangeRead
from app.schemas.plan import FromTable


class GoalCreate(BaseModel):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class AgentRunRead(FromTable):
    id: uuid.UUID
    agent: AgentName
    goal: str
    status: AgentStatus
    steps: list[Step]
    result: dict[str, Any] | None  # what it made, by ID; see app/agents/service.py
    error: str | None
    paper_id: uuid.UUID | None
    run_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    comparison_id: uuid.UUID | None
    tokens: int
    created_at: datetime
    finished_at: datetime | None


class NamedPaper(BaseModel):
    id: uuid.UUID
    title: str


class GoalAnswer(BaseModel):
    papers: list[NamedPaper]  # those it was found in; none if there is no answer
    exchange: ExchangeRead


class GoalPlan(BaseModel):
    id: uuid.UUID
    paper_title: str | None
    goal: str
    status: PlanStatus


class GoalReview(BaseModel):
    run_id: uuid.UUID
    name: str
    status: AgentStatus
    verdict: Verdict


class GoalAnalysis(BaseModel):
    paper: NamedPaper
    status: AgentStatus


class GoalComparison(BaseModel):
    id: uuid.UUID
    title: str
    status: AgentStatus


class GoalRelated(BaseModel):
    paper: NamedPaper
    status: SearchStatus


class GoalRead(AgentRunRead):
    """A goal with what came of it, as far as it still exists."""

    note: str
    answers: list[GoalAnswer]
    plan: GoalPlan | None
    review: GoalReview | None
    analysis: GoalAnalysis | None
    comparison: GoalComparison | None
    related: GoalRelated | None


class AgentStats(BaseModel):
    """How the agents did in this installation, for the Evaluation page."""

    agent: AgentName
    runs: int
    done: int
    failed: int
    steps: float  # mean of the finished ones, like the values below
    refused: float  # share of the steps that a tool refused
    seconds: float  # median, with the time spent waiting for the provider's limits
    tokens: float | None  # None for work from before tokens were counted


class Decisions(BaseModel):
    plans_approved: int
    plans_rejected: int
    runs_approved: int
    changes_approved: int


class AgentUsage(BaseModel):
    agents: list[AgentStats]
    decisions: Decisions
