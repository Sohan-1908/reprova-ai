"""Goals and questions for the agents. The work itself is done by the worker; pages follow it."""

import uuid
from collections.abc import Sequence
from statistics import mean, median
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import service
from app.api.access import SignedIn, find
from app.api.papers import FoundPaper
from app.api.workspaces import FoundWorkspace
from app.core import llm
from app.db.models import (
    AgentName,
    AgentRun,
    AgentStatus,
    Approval,
    Comparison,
    Conversation,
    Decision,
    Exchange,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Paper,
    PaperProfile,
    PaperStatus,
    RelatedSearch,
    RunReport,
    Workspace,
)
from app.db.session import get_db
from app.schemas.agents import (
    AgentRunRead,
    AgentStats,
    AgentUsage,
    Decisions,
    GoalAnalysis,
    GoalAnswer,
    GoalComparison,
    GoalCreate,
    GoalPlan,
    GoalRead,
    GoalRelated,
    GoalReview,
    NamedPaper,
)
from app.schemas.chat import AskRequest, ExchangeRead
from app.schemas.profile import (
    AnalysisRead,
    ComparisonCreate,
    ComparisonRead,
    ComparisonSummary,
    ProfileRead,
)

router = APIRouter(tags=["agents"])
Db = Annotated[Session, Depends(get_db)]
LISTED_GOALS = 10
COUNTED = 200  # latest pieces of work of each agent that count for its numbers


def need_ai() -> None:
    if not llm.provider().ready:
        raise HTTPException(503, "No Groq key is set. Add REPROVA_GROQ_API_KEY to .env and restart")


NeedsAi = Depends(need_ai)


@router.get("/agent-runs/{id}", response_model=AgentRunRead)
def get_agent_run(id: uuid.UUID, user: SignedIn, db: Db) -> AgentRun:
    return find(db, user, AgentRun, id, "Not found")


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
def delete_agent_run(id: uuid.UUID, user: SignedIn, db: Db) -> None:
    """Removes it from the list. What the agents made stays."""
    work = get_agent_run(id, user, db)
    if work.status in service.ACTIVE:
        raise HTTPException(409, "The agent is still working")
    db.delete(work)
    db.commit()


def _goal(db: Session, work: AgentRun) -> GoalRead:
    result = work.result or {}
    answers = []
    for item in result.get("answers", []):
        exchange = db.get(Exchange, uuid.UUID(item["exchange_id"]))
        # Milestone 7 stored one paper for each answer.
        ids = item["paper_ids"] if "paper_ids" in item else [item["paper_id"]]
        papers = [paper for id in ids if (paper := db.get(Paper, uuid.UUID(id)))]
        if exchange:
            answers.append(
                GoalAnswer(
                    papers=[_named(paper) for paper in papers],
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
    analysis = comparison = None
    if id := result.get("analysis_id"):
        if (analyst := db.get(AgentRun, uuid.UUID(id))) and analyst.paper_id:
            paper = db.get_one(Paper, analyst.paper_id)
            analysis = GoalAnalysis(paper=_named(paper), status=analyst.status)
    if id := result.get("comparison_id"):
        if made := db.get(Comparison, uuid.UUID(id)):
            status = service.latest(db, AgentRun.comparison_id == made.id)
            comparison = GoalComparison(id=made.id, title=status.goal, status=status.status)
    related = None
    if id := result.get("related_id"):
        if search := db.get(RelatedSearch, uuid.UUID(id)):
            paper = db.get_one(Paper, search.paper_id)
            related = GoalRelated(paper=_named(paper), status=search.status)
    return GoalRead(
        **AgentRunRead.model_validate(work).model_dump(),
        note=result.get("note", ""),
        answers=answers,
        plan=plan,
        review=review,
        analysis=analysis,
        comparison=comparison,
        related=related,
    )


def _named(paper: Paper) -> NamedPaper:
    return NamedPaper(id=paper.id, title=service.title_of(paper))


@router.get("/agent-usage")
def agent_usage(user: SignedIn, db: Db) -> AgentUsage:
    """How often the agents finish, and what it takes. Counted from their latest work."""
    mine = Workspace.owner_id == user.id
    agents = []
    for name in AgentName:
        works = db.scalars(
            select(AgentRun)
            .join(Workspace, AgentRun.workspace_id == Workspace.id)
            .where(mine, AgentRun.agent == name, AgentRun.finished_at.is_not(None))
            .order_by(AgentRun.created_at.desc())
            .limit(COUNTED)
        ).all()
        if not works:
            continue
        done = [work for work in works if work.status is AgentStatus.DONE]
        counted = done or works
        own = [[s for s in work.steps if s["agent"] == name] for work in works]
        steps = [step for work in own for step in work]
        tokens = [work.tokens for work in counted if work.tokens]
        agents.append(
            AgentStats(
                agent=name,
                runs=len(works),
                done=len(done),
                failed=len(works) - len(done),
                steps=mean(len([s for s in w.steps if s["agent"] == name]) for w in counted),
                refused=sum((s["outcome"] or "").startswith("Refused") for s in steps)
                / max(len(steps), 1),
                seconds=median((w.finished_at - w.created_at).total_seconds() for w in counted),
                tokens=mean(tokens) if tokens else None,
            )
        )
    plans = dict(
        db.execute(
            select(Approval.decision, func.count())
            .join(ExperimentPlan, Approval.plan_id == ExperimentPlan.id)
            .join(Paper)
            .join(Workspace)
            .where(mine)
            .group_by(Approval.decision)
        ).all()
    )
    projects = select(GeneratedProject.id).join(ExperimentPlan).join(Paper).join(Workspace)
    return AgentUsage(
        agents=agents,
        decisions=Decisions(
            plans_approved=plans.get(Decision.APPROVED, 0),
            plans_rejected=plans.get(Decision.REJECTED, 0),
            runs_approved=db.scalar(
                select(func.count(ExperimentRun.id)).where(
                    ExperimentRun.approved_hash.is_not(None),
                    ExperimentRun.project_id.in_(projects.where(mine)),
                )
            ),
            changes_approved=db.scalar(
                select(func.count(GeneratedProject.id)).where(
                    GeneratedProject.change.is_not(None),
                    GeneratedProject.id.in_(projects.where(mine)),
                )
            ),
        ),
    )


@router.post(
    "/papers/{paper_id}/analysis",
    status_code=202,
    response_model=AgentRunRead,
    dependencies=[NeedsAi],
)
def analyse_paper(paper: FoundPaper, db: Db) -> AgentRun:
    """Hands the paper to the analyst, who writes its profile. An earlier one stays until then."""
    if paper.status is not PaperStatus.READY:
        raise HTTPException(409, "This paper is still being processed")
    work = service.start_analysis(db, paper)
    db.commit()
    return work


@router.get("/papers/{paper_id}/analysis")
def get_analysis(paper: FoundPaper, db: Db) -> AnalysisRead:
    work = service.latest(db, AgentRun.paper_id == paper.id, AgentRun.agent == AgentName.ANALYST)
    profile = db.get(PaperProfile, paper.id)
    return AnalysisRead(
        profile=profile and ProfileRead.model_validate(profile),
        work=work and AgentRunRead.model_validate(work),
    )


@router.post("/workspaces/{workspace_id}/comparisons", status_code=202, dependencies=[NeedsAi])
def compare_papers(workspace: FoundWorkspace, body: ComparisonCreate, db: Db) -> ComparisonRead:
    """Puts papers side by side. Papers without a profile get one first."""
    papers = []
    for id in dict.fromkeys(body.paper_ids):
        paper = db.get(Paper, id)
        if paper is None or paper.workspace_id != workspace.id:
            raise HTTPException(404, "Paper not found")
        if paper.status is not PaperStatus.READY:
            raise HTTPException(409, "One of the papers is still being processed")
        papers.append(paper)
    if len(papers) < 2:
        raise HTTPException(422, "Choose at least two different papers")
    made = service.start_comparison(db, papers, body.focus)
    db.commit()
    return _comparison(db, made)


@router.get("/workspaces/{workspace_id}/comparisons")
def list_comparisons(workspace: FoundWorkspace, db: Db) -> list[ComparisonSummary]:
    query = select(Comparison).where(Comparison.workspace_id == workspace.id)
    found = db.scalars(query.order_by(Comparison.created_at.desc())).all()
    return [ComparisonSummary.model_validate(_comparison(db, made)) for made in found]


def find_comparison(id: uuid.UUID, user: SignedIn, db: Db) -> Comparison:
    return find(db, user, Comparison, id, "Comparison not found")


FoundComparison = Annotated[Comparison, Depends(find_comparison)]


@router.get("/comparisons/{id}")
def get_comparison(made: FoundComparison, db: Db) -> ComparisonRead:
    return _comparison(db, made)


@router.delete("/comparisons/{id}", status_code=204)
def delete_comparison(made: FoundComparison, db: Db) -> None:
    work = service.latest(db, AgentRun.comparison_id == made.id)
    if work.status in service.ACTIVE:
        raise HTTPException(409, "The papers are still being compared")
    db.delete(made)
    db.commit()


def _comparison(db: Session, made: Comparison) -> ComparisonRead:
    work = service.latest(db, AgentRun.comparison_id == made.id)
    return ComparisonRead(
        id=made.id,
        workspace_id=made.workspace_id,
        title=work.goal,
        focus=made.focus,
        status=work.status,
        created_at=made.created_at,
        papers=made.papers,
        points=made.points,
        removed=made.removed,
        model=made.model,
        work=AgentRunRead.model_validate(work),
    )
