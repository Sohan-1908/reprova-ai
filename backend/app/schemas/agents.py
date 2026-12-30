import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints

from app.agents.loop import Step
from app.db.models import AgentName, AgentStatus, PlanStatus, Verdict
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
    created_at: datetime
    finished_at: datetime | None


class GoalAnswer(BaseModel):
    paper_id: uuid.UUID
    paper_title: str | None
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


class GoalRead(AgentRunRead):
    """A goal with what came of it, as far as it still exists."""

    note: str
    answers: list[GoalAnswer]
    plan: GoalPlan | None
    review: GoalReview | None
