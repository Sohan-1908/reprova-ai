"""Goals and questions for the agents. The work itself is done by the worker; pages follow it."""

import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import service
from app.api.papers import FoundPaper
from app.api.workspaces import FoundWorkspace
from app.core import llm
from app.db.models import (
    AgentName,
    AgentRun,
    Conversation,
    Exchange,
    ExperimentPlan,
    ExperimentRun,
    Paper,
    PaperStatus,
    RunReport,
)
from app.db.session import get_db
from app.schemas.agents import (
    AgentRunRead,
    GoalAnswer,
    GoalCreate,
    GoalPlan,
    GoalRead,
    GoalReview,
)
from app.schemas.chat import AskRequest, ExchangeRead

router = APIRouter(tags=["agents"])
Db = Annotated[Session, Depends(get_db)]
LISTED_GOALS = 10


def need_ai() -> None:
    if not llm.provider().ready:
        raise HTTPException(503, "No Groq key is set. Add REPROVA_GROQ_API_KEY to .env and restart")


NeedsAi = Depends(need_ai)


@router.get("/agent-runs/{id}", response_model=AgentRunRead)
def get_agent_run(id: uuid.UUID, db: Db) -> AgentRun:
    work = db.get(AgentRun, id)
    if work is None:
        raise HTTPException(404, "Not found")
    return work


@router.post(
    "/papers/{paper_id}/questions",
    status_code=202,
    response_model=AgentRunRead,
    dependencies=[NeedsAi],
)
def ask_question(paper: FoundPaper, body: AskRequest, db: Db) -> AgentRun:
    """Hands the question to the research agent. Its result names the stored answer."""
    if paper.status is not PaperStatus.READY:
        raise HTTPException(409, "This paper is still being processed")
    if body.conversation_id:
        conversation = db.get(Conversation, body.conversation_id)
        if conversation is None or conversation.paper_id != paper.id:
            raise HTTPException(404, "Conversation not found")
    work = service.start(
        db,
        AgentName.RESEARCH,
        paper.workspace_id,
        body.question,
        paper_id=paper.id,
        conversation_id=body.conversation_id,
    )
    db.commit()
    return work


@router.get("/papers/{paper_id}/questions", response_model=list[AgentRunRead])
def open_questions(paper: FoundPaper, db: Db) -> Sequence[AgentRun]:
    """Questions that are being worked on, so that a page can pick them up again."""
    query = select(AgentRun).where(
        AgentRun.paper_id == paper.id,
        AgentRun.agent == AgentName.RESEARCH,
        AgentRun.status.in_(service.ACTIVE),
    )
    return db.scalars(query.order_by(AgentRun.created_at.desc())).all()


@router.post("/workspaces/{workspace_id}/goals", status_code=202, dependencies=[NeedsAi])
def set_goal(workspace: FoundWorkspace, body: GoalCreate, db: Db) -> GoalRead:
    """Hands the goal to the supervisor, which passes the work to the other agents."""
    work = service.start(db, AgentName.SUPERVISOR, workspace.id, body.goal)
    db.commit()
    return _goal(db, work)


@router.get("/workspaces/{workspace_id}/goals")
def list_goals(workspace: FoundWorkspace, db: Db) -> list[GoalRead]:
    query = (
        select(AgentRun)
        .where(AgentRun.workspace_id == workspace.id, AgentRun.agent == AgentName.SUPERVISOR)
        .order_by(AgentRun.created_at.desc())
        .limit(LISTED_GOALS)
    )
    return [_goal(db, work) for work in db.scalars(query)]


@router.delete("/agent-runs/{id}", status_code=204)
def delete_agent_run(id: uuid.UUID, db: Db) -> None:
    """Removes it from the list. What the agents made stays."""
    work = get_agent_run(id, db)
    if work.status in service.ACTIVE:
        raise HTTPException(409, "The agent is still working")
    db.delete(work)
    db.commit()


def _goal(db: Session, work: AgentRun) -> GoalRead:
    result = work.result or {}
    answers = []
    for item in result.get("answers", []):
        exchange = db.get(Exchange, uuid.UUID(item["exchange_id"]))
        paper = db.get(Paper, uuid.UUID(item["paper_id"]))
        if exchange and paper:
            answers.append(
                GoalAnswer(
                    paper_id=paper.id,
                    paper_title=paper.title,
                    exchange=ExchangeRead.model_validate(exchange),
                )
            )
    plan = review = None
    if id := result.get("plan_id"):
        found = db.get(ExperimentPlan, uuid.UUID(id))
        plan = found and GoalPlan(
            id=found.id,
            paper_title=db.get_one(Paper, found.paper_id).title,
            goal=found.goal,
            status=found.status,
        )
    if id := result.get("review_id"):
        critic = db.get(AgentRun, uuid.UUID(id))
        run = critic and db.get(ExperimentRun, critic.run_id)
        report = run and db.get(RunReport, run.id)
        review = report and GoalReview(
            run_id=run.id, name=run.name, status=critic.status, verdict=report.verdict
        )
    return GoalRead(
        **AgentRunRead.model_validate(work).model_dump(),
        note=result.get("note", ""),
        answers=answers,
        plan=plan,
        review=review,
    )
