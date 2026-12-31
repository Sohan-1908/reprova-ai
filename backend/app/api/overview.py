"""What the start page shows: papers added lately, and what waits for a decision of the user."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.agents.service import title_of
from app.api.access import SignedIn
from app.db.models import (
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Paper,
    PaperStatus,
    PlanStatus,
    ProjectStatus,
    RunReport,
    Workspace,
)
from app.db.session import get_db
from app.experiments.projects import made_from

router = APIRouter(tags=["overview"])
Db = Annotated[Session, Depends(get_db)]
RECENT_PAPERS = 5
LOOKED_AT = 20  # latest items of each kind
Mine = ColumnElement[bool]  # the condition for workspaces of the user


class Decide(StrEnum):
    """What the user has to decide. The ID is that of the plan, code or run."""

    TARGET = "target"  # which number to reproduce
    PLAN = "plan"
    RUN = "run"  # code that passed its check and has never run
    CHANGE = "change"  # what the critic proposes


class Waiting(BaseModel):
    kind: Decide
    id: uuid.UUID
    title: str
    paper_title: str
    since: datetime


class RecentPaper(BaseModel):
    id: uuid.UUID
    title: str
    status: PaperStatus
    workspace_id: uuid.UUID
    workspace_name: str
    created_at: datetime


class Overview(BaseModel):
    waiting: list[Waiting]
    papers: list[RecentPaper]


@router.get("/overview")
def get_overview(user: SignedIn, db: Db) -> Overview:
    mine = Workspace.owner_id == user.id
    recent = db.execute(
        select(Paper, Workspace.name)
        .join(Workspace)
        .where(mine)
        .order_by(Paper.created_at.desc())
        .limit(RECENT_PAPERS)
    )
    papers = [
        RecentPaper(
            id=paper.id,
            title=title_of(paper),
            status=paper.status,
            workspace_id=paper.workspace_id,
            workspace_name=name,
            created_at=paper.created_at,
        )
        for paper, name in recent
    ]
    waiting = [*_plans(db, mine), *_code(db, mine), *_changes(db, mine)]
    return Overview(waiting=sorted(waiting, key=lambda w: w.since, reverse=True), papers=papers)


def _plans(db: Session, mine: Mine) -> list[Waiting]:
    kinds = {PlanStatus.CHOOSING: Decide.TARGET, PlanStatus.REVIEW: Decide.PLAN}
    query = (
        select(ExperimentPlan, Paper)
        .join(Paper)
        .join(Workspace)
        .where(mine, ExperimentPlan.status.in_(kinds))
        .order_by(ExperimentPlan.created_at.desc())
        .limit(LOOKED_AT)
    )
    return [
        Waiting(
            kind=kinds[plan.status],
            id=plan.id,
            title=plan.goal,
            paper_title=title_of(paper),
            since=plan.created_at,
        )
        for plan, paper in db.execute(query)
    ]


def _code(db: Session, mine: Mine) -> list[Waiting]:
    ran = select(ExperimentRun.id).where(ExperimentRun.project_id == GeneratedProject.id)
    query = (
        select(GeneratedProject, ExperimentPlan, Paper)
        .join(ExperimentPlan, GeneratedProject.plan_id == ExperimentPlan.id)
        .join(Paper)
        .join(Workspace)
        .where(
            mine,
            GeneratedProject.status == ProjectStatus.REVIEW,
            ExperimentPlan.status == PlanStatus.APPROVED,
            ExperimentPlan.content_hash == GeneratedProject.plan_hash,
            ~ran.exists(),
        )
        .order_by(GeneratedProject.created_at.desc())
        .limit(LOOKED_AT)
    )
    return [
        Waiting(
            kind=Decide.RUN,
            id=project.id,
            title=plan.goal,
            paper_title=title_of(paper),
            since=project.created_at,
        )
        for project, plan, paper in db.execute(query)
    ]


def _changes(db: Session, mine: Mine) -> list[Waiting]:
    query = (
        select(RunReport, ExperimentRun, Paper)
        .join(ExperimentRun, RunReport.run_id == ExperimentRun.id)
        .join(GeneratedProject, ExperimentRun.project_id == GeneratedProject.id)
        .join(ExperimentPlan, GeneratedProject.plan_id == ExperimentPlan.id)
        .join(Paper)
        .join(Workspace)
        .where(
            mine,
            RunReport.explanation["change"]["title"].astext.is_not(None),
            ExperimentPlan.status == PlanStatus.APPROVED,
            ExperimentPlan.content_hash == GeneratedProject.plan_hash,
        )
        .order_by(ExperimentRun.created_at.desc())
        .limit(LOOKED_AT)
    )
    return [
        Waiting(
            kind=Decide.CHANGE,
            id=run.id,
            title=report.explanation["change"]["title"],
            paper_title=title_of(paper),
            since=run.finished_at or run.created_at,
        )
        for report, run, paper in db.execute(query)
        if not made_from(db, run.id, report.explanation["change"]["content_hash"])
    ]
