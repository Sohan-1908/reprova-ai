"""What the user does with a plan: start it, choose its target, edit it and decide on it.

The tables hold the state that users see and change. The workflow only reads their decisions.
"""

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    Approval,
    Decision,
    ExperimentPlan,
    Job,
    JobStatus,
    Paper,
    PlanStatus,
    ReportedResult,
)
from app.db.session import get_sessionmaker
from app.jobs import queue
from app.schemas.experiment import (
    ExperimentSpec,
    Provenance,
    approval_blockers,
    sourced_fields,
)

WORKING = [PlanStatus.FINDING, PlanStatus.DRAFTING]
EDITABLE = [PlanStatus.REVIEW, PlanStatus.APPROVED, PlanStatus.REJECTED]


class PlanConflict(Exception):
    """The plan is not in a state that allows this. The message is shown to the user."""


class InvalidEdit(Exception):
    """The edited plan breaks a rule. The message is shown to the user."""


def lock(db: Session, plan: ExperimentPlan, *allowed: PlanStatus) -> None:
    db.refresh(plan, with_for_update=True)
    if plan.status not in allowed:
        raise PlanConflict(f"This cannot be done while the plan is {plan.status}.")


def _advance(db: Session, plan: ExperimentPlan) -> None:
    # Safe to repeat: finished steps are kept in the workflow's checkpoints.
    plan.job_id = queue.enqueue(db, "advance_plan", {"plan_id": str(plan.id)}).id


def create(db: Session, paper: Paper, goal: str) -> ExperimentPlan:
    plan = ExperimentPlan(paper_id=paper.id, goal=goal)
    db.add(plan)
    db.flush()
    _advance(db, plan)
    db.commit()
    db.refresh(plan)
    return plan


def choose_target(db: Session, plan: ExperimentPlan, result_id: uuid.UUID) -> None:
    lock(db, plan, PlanStatus.CHOOSING)
    result = db.get(ReportedResult, result_id)
    if result is None or result.plan_id != plan.id:
        raise InvalidEdit("This result does not belong to the plan.")
    result.chosen = True
    plan.status = PlanStatus.DRAFTING
    _advance(db, plan)
    db.commit()


def retry(db: Session, plan: ExperimentPlan) -> None:
    lock(db, plan, PlanStatus.FAILED)
    chosen = select(ReportedResult.id).where(
        ReportedResult.plan_id == plan.id, ReportedResult.chosen
    )
    plan.status = PlanStatus.DRAFTING if db.scalar(chosen) else PlanStatus.FINDING
    plan.error = None
    _advance(db, plan)
    db.commit()


def _same_plan(plan: ExperimentPlan, content_hash: str) -> None:
    if plan.content_hash != content_hash:
        raise PlanConflict("The plan was changed somewhere else. Reload it and look again.")


def check_edit(draft: ExperimentSpec, new: ExperimentSpec) -> None:
    """The user may change any choice, but not what the paper says."""
    original = sourced_fields(draft)
    known = set(draft.target.evidence_ids)
    known.update(id for field in original.values() for id in field.evidence_ids)
    for path, field in sourced_fields(new).items():
        if field.provenance is Provenance.REPORTED and field != original.get(path):
            raise InvalidEdit(f"{path} differs from the paper. Mark it as assumed, with a reason.")
        if not known.issuperset(field.evidence_ids):
            raise InvalidEdit(f"{path} refers to unknown evidence.")
    free = {"tolerance", "protocol"}
    if new.target.model_dump(exclude=free) != draft.target.model_dump(exclude=free):
        raise InvalidEdit("The target result cannot be changed. Start another plan instead.")
    if new.paper_id != draft.paper_id:
        raise InvalidEdit("The plan belongs to another paper.")

    settings = get_settings()
    for value, limit, name in (
        (new.limits.cpus, settings.sandbox_max_cpus, "CPUs"),
        (new.limits.memory_mb, settings.sandbox_max_memory_mb, "MB of memory"),
        (new.limits.timeout_seconds, settings.sandbox_max_timeout_seconds, "seconds"),
    ):
        if value > limit:
            raise InvalidEdit(f"The sandbox allows at most {limit:g} {name}.")


def edit(db: Session, plan: ExperimentPlan, content_hash: str, new: ExperimentSpec) -> None:
    lock(db, plan, *EDITABLE)
    _same_plan(plan, content_hash)
    check_edit(ExperimentSpec.model_validate(plan.draft), new)
    if new.content_hash() == plan.content_hash:
        db.rollback()
        return
    store_spec(plan, new)
    plan.status = PlanStatus.REVIEW  # an earlier decision was about another plan
    db.commit()


def store_spec(plan: ExperimentPlan, spec: ExperimentSpec) -> None:
    plan.spec = spec.model_dump(mode="json")
    plan.content_hash = spec.content_hash()


def decide(db: Session, plan: ExperimentPlan, content_hash: str, decision: Decision) -> None:
    """`content_hash` is the plan the user was looking at."""
    lock(db, plan, PlanStatus.REVIEW)
    _same_plan(plan, content_hash)
    spec = ExperimentSpec.model_validate(plan.spec)
    if decision is Decision.APPROVED and (blockers := approval_blockers(spec)):
        raise PlanConflict(" ".join(blockers))
    db.add(
        Approval(
            plan_id=plan.id,
            decision=decision,
            content_hash=spec.content_hash(),  # recomputed, not copied
            spec=spec.model_dump(mode="json"),
        )
    )
    plan.status = PlanStatus(decision.value)
    if decision is Decision.APPROVED:
        _advance(db, plan)
    db.commit()


def is_approved(db: Session, plan: ExperimentPlan) -> bool:
    """Whether this exact plan was approved. Checked again before anything acts on it."""
    if plan.status is not PlanStatus.APPROVED or plan.spec is None:
        return False
    latest = db.scalar(
        select(Approval)
        .where(Approval.plan_id == plan.id)
        .order_by(Approval.created_at.desc())
        .limit(1)
    )
    current = ExperimentSpec.model_validate(plan.spec).content_hash()
    return (
        latest is not None
        and latest.decision is Decision.APPROVED
        and latest.content_hash == current
    )


def set_failed(plan_id: uuid.UUID, error: str) -> None:
    _fail(ExperimentPlan.id == plan_id, error)


def fail_lost_plans() -> None:
    """Close plans whose job kept dying with its worker."""
    lost = select(Job.id).where(Job.status == JobStatus.FAILED)
    _fail(ExperimentPlan.job_id.in_(lost), "Planning stopped unexpectedly.")


def _fail(which: Any, error: str) -> None:
    with get_sessionmaker()() as db:
        db.execute(
            update(ExperimentPlan)
            .where(which, ExperimentPlan.status.in_(WORKING))
            .values(status=PlanStatus.FAILED, error=error)
        )
        db.commit()
