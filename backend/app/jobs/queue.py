"""A small durable job queue on Postgres.

A claimed job is held under a lease. If its worker dies, the lease expires and the job is
retried until max_attempts is used up. `attempts` doubles as a fencing token: a worker that
lost its lease can no longer extend or finish the job. Delivery is therefore at-least-once;
work that must not repeat (experiment runs) has to be enqueued with max_attempts=1.
"""

import uuid
from collections.abc import Collection
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, true, update
from sqlalchemy.orm import Session

from app.db.models import Job, JobStatus


def enqueue(
    db: Session, kind: str, payload: dict[str, Any] | None = None, *, max_attempts: int = 3
) -> Job:
    """Add a job to the caller's transaction, so it only exists if the caller commits."""
    job = Job(kind=kind, payload=payload or {}, max_attempts=max_attempts)
    db.add(job)
    db.flush()
    return job


def claim_next(db: Session, lease_seconds: float, kinds: Collection[str] = ()) -> Job | None:
    """Claim the oldest available job, of the given kinds if any are named, and commit."""
    expired = and_(Job.status == JobStatus.RUNNING, Job.lease_expires_at < func.now())
    db.execute(
        update(Job)
        .where(expired, Job.attempts >= Job.max_attempts)
        .values(
            status=JobStatus.FAILED,
            error="Worker stopped before the job finished",
            lease_expires_at=None,
            finished_at=func.now(),
        )
    )
    job = db.scalar(
        select(Job)
        .where(or_(Job.status == JobStatus.QUEUED, expired), Job.attempts < Job.max_attempts)
        .where(Job.kind.in_(kinds) if kinds else true())
        .order_by(Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is not None:
        job.status = JobStatus.RUNNING
        job.attempts += 1
        job.lease_expires_at = func.now() + timedelta(seconds=lease_seconds)
    db.commit()
    return job


def _update_owned(db: Session, job_id: uuid.UUID, attempt: int, **values: Any) -> bool:
    result = db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.RUNNING, Job.attempts == attempt)
        .values(**values)
    )
    db.commit()
    return result.rowcount == 1


def extend_lease(db: Session, job_id: uuid.UUID, attempt: int, lease_seconds: float) -> bool:
    return _update_owned(
        db, job_id, attempt, lease_expires_at=func.now() + timedelta(seconds=lease_seconds)
    )


def mark_succeeded(db: Session, job_id: uuid.UUID, attempt: int) -> bool:
    return _update_owned(
        db,
        job_id,
        attempt,
        status=JobStatus.SUCCEEDED,
        error=None,
        lease_expires_at=None,
        finished_at=func.now(),
    )


def mark_failed(db: Session, job_id: uuid.UUID, attempt: int, error: str, *, retry: bool) -> bool:
    return _update_owned(
        db,
        job_id,
        attempt,
        status=JobStatus.QUEUED if retry else JobStatus.FAILED,
        error=error,
        lease_expires_at=None,
        finished_at=None if retry else func.now(),
    )
