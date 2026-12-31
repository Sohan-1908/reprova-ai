import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import planner
from app.api.access import SignedIn, find
from app.api.agents import NeedsAi
from app.api.papers import FoundPaper
from app.db.models import (
    Approval,
    Decision,
    Evidence,
    ExperimentPlan,
    PaperStatus,
    ReportedResult,
)
from app.db.session import get_db
from app.experiments.service import remove_files, runs_in
from app.planning import service
from app.planning.mentions import other_mentions
from app.schemas.experiment import ExperimentSpec, approval_blockers
from app.schemas.plan import (
    PlanCreate,
    PlanDecision,
    PlanEdit,
    PlanRead,
    PlanSummary,
    TargetChoice,
)

router = APIRouter(tags=["plans"])
Db = Annotated[Session, Depends(get_db)]


def find_plan(plan_id: uuid.UUID, user: SignedIn, db: Db) -> ExperimentPlan:
    return find(db, user, ExperimentPlan, plan_id, "Plan not found")


FoundPlan = Annotated[ExperimentPlan, Depends(find_plan)]


def read(db: Session, plan: ExperimentPlan) -> PlanRead:
    def rows(table, order):
        return db.scalars(select(table).where(table.plan_id == plan.id).order_by(order)).all()

    spec = plan.spec and ExperimentSpec.model_validate(plan.spec)
    evidence = rows(Evidence, Evidence.id)
    quotes = {item.id: item.quote for item in evidence}
    return PlanRead.model_validate(
        {
            **PlanSummary.model_validate(plan).model_dump(),
            "model": plan.model,
            "results": rows(ReportedResult, ReportedResult.position),
            "evidence": evidence,
            "draft": plan.draft,
            "spec": spec,
            "content_hash": plan.content_hash,
            "suggestions": plan.suggestions,
            "steps": plan.steps,
            "mentions": other_mentions(db, plan.paper_id, spec, quotes) if spec else {},
            "blockers": approval_blockers(spec) if spec else [],
            "approvals": rows(Approval, Approval.created_at),
        }
    )


@router.post(
    "/papers/{paper_id}/reproduction-plans",
    status_code=201,
    response_model=PlanSummary,
    dependencies=[NeedsAi],
)
def create_plan(paper: FoundPaper, body: PlanCreate, db: Db) -> ExperimentPlan:
    if paper.status is not PaperStatus.READY:
        raise HTTPException(409, "This paper is still being processed")
    return service.create(db, paper, body.goal)


@router.get("/papers/{paper_id}/reproduction-plans", response_model=list[PlanSummary])
def list_plans(paper: FoundPaper, db: Db) -> Sequence[ExperimentPlan]:
    query = select(ExperimentPlan).where(ExperimentPlan.paper_id == paper.id)
    return db.scalars(query.order_by(ExperimentPlan.created_at.desc())).all()


@router.get("/plans/{plan_id}")
def get_plan(plan: FoundPlan, db: Db) -> PlanRead:
    return read(db, plan)


def attempt(action, *args):
    try:
        return action(*args)
    except service.PlanConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except service.InvalidEdit as exc:
        raise HTTPException(422, str(exc)) from exc


def _change(db: Session, plan: ExperimentPlan, action, *args) -> PlanRead:
    attempt(action, db, plan, *args)
    return read(db, plan)


@router.post("/plans/{plan_id}/target")
def choose_target(plan: FoundPlan, body: TargetChoice, db: Db) -> PlanRead:
    return _change(db, plan, service.choose_target, body.result_id)


@router.patch("/plans/{plan_id}")
def edit_plan(plan: FoundPlan, body: PlanEdit, db: Db) -> PlanRead:
    """Editing a plan that was approved or rejected puts it back in review."""
    return _change(db, plan, service.edit, body.content_hash, body.spec)


@router.post("/plans/{plan_id}/approve")
def approve_plan(plan: FoundPlan, body: PlanDecision, db: Db) -> PlanRead:
    return _change(db, plan, service.decide, body.content_hash, Decision.APPROVED)


@router.post("/plans/{plan_id}/reject")
def reject_plan(plan: FoundPlan, body: PlanDecision, db: Db) -> PlanRead:
    return _change(db, plan, service.decide, body.content_hash, Decision.REJECTED)


@router.post("/plans/{plan_id}/retry")
def retry_plan(plan: FoundPlan, db: Db) -> PlanRead:
    return _change(db, plan, service.retry)


@router.delete("/plans/{plan_id}", status_code=204)
def delete_plan(plan: FoundPlan, db: Db) -> None:
    runs = runs_in(db, ExperimentPlan.id == plan.id)
    db.delete(plan)
    db.commit()
    remove_files(runs)
    planner.forget([plan.id])
