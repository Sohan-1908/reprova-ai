"""Starts agents, runs them in the worker, and stores what they did.

Agent runs are jobs with one attempt: an agent that died halfway may already have started a plan,
so its work is not repeated by itself. The user can ask again.

`AgentRun.result` holds:
    research    {conversation_id, exchange_id}
    supervisor  {note, answers: [{paper_id, conversation_id, exchange_id}], plan_id, review_id},
                also after a failure, with what was done until then
    critic      nothing; its conclusion is stored with the report of the run
"""

import logging
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents import critic, research
from app.agents.loop import Refused, Step, Watcher
from app.agents.supervisor import Hands, PaperItem, RunItem, Supervisor
from app.core import llm
from app.core.config import get_settings
from app.db.models import (
    AgentName,
    AgentRun,
    AgentStatus,
    Conversation,
    Exchange,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Job,
    JobStatus,
    Paper,
    PaperStatus,
    RunReport,
)
from app.db.session import get_sessionmaker
from app.experiments import report as reports
from app.experiments.service import run_dir
from app.jobs import queue
from app.planning import service as plans
from app.schemas.experiment import ExperimentSpec
from app.schemas.report import Report

log = logging.getLogger("reprova.agents")

ACTIVE = [AgentStatus.QUEUED, AgentStatus.RUNNING]
MAX_WAIT = 150  # seconds in all for the provider's limits, for each request
LISTED_RUNS = 8  # finished runs that the supervisor is told about


class AgentError(Exception):
    """The agent cannot do this. The message is shown to the user."""


def start(
    db: Session,
    agent: AgentName,
    workspace_id: uuid.UUID,
    goal: str,
    *,
    paper_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
) -> AgentRun:
    """Queue the work. The caller commits."""
    work = AgentRun(
        agent=agent,
        workspace_id=workspace_id,
        goal=goal,
        paper_id=paper_id,
        run_id=run_id,
        conversation_id=conversation_id,
    )
    db.add(work)
    db.flush()
    job = queue.enqueue(db, "agent_run", {"agent_run_id": str(work.id)}, max_attempts=1)
    work.job_id = job.id
    return work


def start_review(db: Session, run: ExperimentRun) -> AgentRun:
    """Queue the critic for a run, or return its work if it is already on it. The caller commits."""
    db.refresh(run, with_for_update=True)
    active = select(AgentRun).where(AgentRun.run_id == run.id, AgentRun.status.in_(ACTIVE))
    if work := db.scalar(active.limit(1)):
        return work
    paper = paper_of(db, run)
    return start(
        db, AgentName.CRITIC, paper.workspace_id, run.name, paper_id=paper.id, run_id=run.id
    )


def latest_review(db: Session, run_id: uuid.UUID) -> AgentRun | None:
    query = select(AgentRun).where(AgentRun.run_id == run_id)
    return db.scalar(query.order_by(AgentRun.created_at.desc()).limit(1))


def paper_of(db: Session, run: ExperimentRun) -> Paper:
    project = db.get_one(GeneratedProject, run.project_id)
    return db.get_one(Paper, db.get_one(ExperimentPlan, project.plan_id).paper_id)


def run_agent(payload: dict[str, Any]) -> None:
    """Job handler. Failures are recorded on the agent run."""
    id = uuid.UUID(payload["agent_run_id"])
    with get_sessionmaker()() as db:
        work = db.get(AgentRun, id)
        if work is None or work.status is not AgentStatus.QUEUED:
            return
        work.status = AgentStatus.RUNNING
        db.commit()
        db.refresh(work)
        db.expunge(work)

    def watch(steps: list[Step]) -> None:
        with get_sessionmaker()() as db:
            found = [step.model_dump() for step in steps]
            db.execute(update(AgentRun).where(AgentRun.id == id).values(steps=found))
            db.commit()

    result: dict[str, Any] = {}
    error = None
    try:
        WORK[work.agent](work, watch, result)
    except (llm.LlmError, AgentError) as exc:
        error = str(exc)
    except IntegrityError:
        error = "What the agent worked on was deleted meanwhile."
    except Exception:
        log.exception("agent run %s failed", id)
        error = "Unexpected error. See the worker log."
    status = AgentStatus.FAILED if error else AgentStatus.DONE
    _finish(AgentRun.id == id, status=status, error=error, result=result)


def _finish(which: Any, **values: Any) -> None:
    with get_sessionmaker()() as db:
        db.execute(
            update(AgentRun)
            .where(which, AgentRun.status.in_(ACTIVE))
            .values(finished_at=func.now(), **values)
        )
        db.commit()


def fail_lost_agents() -> None:
    """Close work whose worker died."""
    lost = select(Job.id).where(Job.status == JobStatus.FAILED)
    _finish(
        AgentRun.job_id.in_(lost),
        status=AgentStatus.FAILED,
        error="The agent stopped unexpectedly. Ask again.",
    )


def exchanges(db: Session, conversation_id: uuid.UUID) -> Sequence[Exchange]:
    query = select(Exchange).where(Exchange.conversation_id == conversation_id)
    return db.scalars(query.order_by(Exchange.created_at)).all()


def _research(work: AgentRun, watch: Watcher, result: dict[str, Any]) -> None:
    ids, _ = _answer(work.paper_id, work.goal, work.conversation_id, watch)
    result.update(ids)


def _answer(
    paper_id: uuid.UUID, question: str, conversation_id: uuid.UUID | None, watch: Watcher
) -> tuple[dict[str, Any], research.Findings]:
    """Have the research agent answer, and store the answer in a conversation."""
    with get_sessionmaker()() as db:
        title = db.get_one(Paper, paper_id).title
        history = [
            (e.question, " ".join(s["text"] for s in e.statements) or "No answer was found.")
            for e in (exchanges(db, conversation_id) if conversation_id else [])
        ]
    found = research.ask(paper_id, title, question, history, watch, MAX_WAIT)
    with get_sessionmaker()() as db:
        if conversation_id is None:
            conversation = Conversation(paper_id=paper_id, title=question)
            db.add(conversation)
            db.flush()
            conversation_id = conversation.id
        exchange = Exchange(
            conversation_id=conversation_id,
            question=question,
            search_query=found.query,
            statements=[s.model_dump(mode="json") for s in found.statements],
            missing=found.missing,
            removed=len(found.removed),
            passages=[str(p.chunk_id) for p in found.passages],
            model=get_settings().llm_model,
            steps=[step.model_dump() for step in found.steps],
        )
        db.add(exchange)
        db.commit()
        ids = {"conversation_id": str(conversation_id), "exchange_id": str(exchange.id)}
        return ids, found


def _critic(work: AgentRun, watch: Watcher, result: dict[str, Any]) -> None:
    with get_sessionmaker()() as db:
        run = db.get_one(ExperimentRun, work.run_id)
        report = Report.model_validate(reports.ensure_report(db, run).content)
        project = db.get_one(GeneratedProject, run.project_id)
        spec = ExperimentSpec.model_validate(reports.approved_plan(db, project).spec)
        files = reports.code_that_ran(run)
        earlier = _earlier_changes(db, project)
    try:
        text = (run_dir(work.run_id) / "log.txt").read_text("utf-8", errors="replace")
    except FileNotFoundError:
        text = ""
    found = critic.review(report, spec, files, text, earlier, watch, MAX_WAIT)
    with get_sessionmaker()() as db:
        stored = db.get(RunReport, work.run_id, with_for_update=True)
        if stored is None:
            raise AgentError("The run was deleted meanwhile.")
        stored.explanation = found.model_dump(mode="json")
        db.commit()


def _earlier_changes(db: Session, project: GeneratedProject) -> list[str]:
    """The changes that led to this code, oldest first."""
    changes: list[str] = []
    while project.change:
        changes.insert(0, project.change["change"]["title"])
        run = db.get(ExperimentRun, uuid.UUID(project.change["run_id"]))
        if run is None:
            break
        project = db.get_one(GeneratedProject, run.project_id)
    return changes


def _supervise(work: AgentRun, watch: Watcher, result: dict[str, Any]) -> None:
    result.update(note="", answers=[], plan_id=None, review_id=None)
    with get_sessionmaker()() as db:
        papers = db.scalars(
            select(Paper)
            .where(Paper.workspace_id == work.workspace_id)
            .order_by(Paper.created_at.desc())
        ).all()
        runs = db.execute(
            select(ExperimentRun, RunReport)
            .join(RunReport)
            .join(GeneratedProject, ExperimentRun.project_id == GeneratedProject.id)
            .join(ExperimentPlan)
            .join(Paper)
            .where(Paper.workspace_id == work.workspace_id)
            .order_by(ExperimentRun.created_at.desc())
            .limit(LISTED_RUNS)
        ).all()
        run_ids = [run.id for run, _ in runs]
        listed_runs = [RunItem(_describe(run, found)) for run, found in runs]
        listed_papers = [
            PaperItem(
                paper.title or paper.file_name or "Untitled", paper.status is PaperStatus.READY
            )
            for paper in papers
        ]
        paper_ids = [paper.id for paper in papers]

    def ask(index: int, question: str, theirs: Watcher) -> str:
        ids, found = _answer(paper_ids[index], question, None, theirs)
        result["answers"].append({"paper_id": str(paper_ids[index]), **ids})
        if not found.statements:
            return "the paper does not seem to answer this"
        return "answered, and shown to the user: " + " ".join(s.text for s in found.statements)

    def plan(index: int, goal: str) -> str:
        with get_sessionmaker()() as db:
            made = plans.create(db, db.get_one(Paper, paper_ids[index]), goal)
            result["plan_id"] = str(made.id)
        return "the planning agent is looking for the reported number; the user picks it next"

    def review(index: int) -> str:
        with get_sessionmaker()() as db:
            run = db.get_one(ExperimentRun, run_ids[index])
            if db.get_one(RunReport, run.id).content["measured_value"] is None:
                raise Refused("this run measured nothing, so there is nothing to compare")
            started = start_review(db, run)
            result["review_id"] = str(started.id)
            db.commit()
        return "the critic is looking into it; its findings will be in the report of the run"

    supervisor = Supervisor(
        work.goal, listed_papers, listed_runs, Hands(ask, plan, review), watch, MAX_WAIT
    )
    supervisor.run()
    watch(supervisor.trail)
    result["note"] = supervisor.note


def _describe(run: ExperimentRun, found: RunReport) -> str:
    content = found.content
    measured = content["measured_value"]
    outcome = "measured nothing" if measured is None else f"measured {reports.number(measured)}"
    return (
        f"{content['metric']} of {content['name']}, {outcome}, the paper reports "
        f"{reports.number(content['reported_value'])} {content['unit']}; "
        f"{found.verdict.replace('_', ' ')}; {run.created_at:%Y-%m-%d %H:%M}"
    )


WORK = {
    AgentName.RESEARCH: _research,
    AgentName.CRITIC: _critic,
    AgentName.SUPERVISOR: _supervise,
}
