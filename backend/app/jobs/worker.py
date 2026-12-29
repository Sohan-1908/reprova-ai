"""Background worker process: python -m app.jobs.worker"""

import logging
import threading
from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.models import Job
from app.db.session import get_sessionmaker
from app.experiments.service import execute_run, fail_lost_runs
from app.ingestion.service import fail_lost_papers, ingest_paper
from app.jobs import queue
from app.planning.service import fail_lost_plans
from app.planning.workflow import advance_plan

log = logging.getLogger("reprova.worker")

Handler = Callable[[dict[str, Any]], None]


def ping(payload: dict[str, Any]) -> None:
    """No-op job used by the smoke test."""


HANDLERS: dict[str, Handler] = {
    "ping": ping,
    "experiment_run": execute_run,
    "ingest_paper": ingest_paper,
    "advance_plan": advance_plan,
}


def _renew_lease(
    sessions: sessionmaker[Session], job: Job, lease_seconds: float, done: threading.Event
) -> None:
    while not done.wait(lease_seconds / 3):
        try:
            with sessions() as db:
                if not queue.extend_lease(db, job.id, job.attempts, lease_seconds):
                    log.warning("lost lease job=%s", job.id)
                    return
        except OperationalError:
            log.warning("could not renew lease job=%s; will retry", job.id)


def run_one(
    sessions: sessionmaker[Session],
    lease_seconds: float,
    handlers: Mapping[str, Handler] = HANDLERS,
) -> bool:
    """Run at most one job. Returns False when there was nothing to do."""
    with sessions() as db:
        job = queue.claim_next(db, lease_seconds)
    if job is None:
        return False

    log.info("start job=%s kind=%s attempt=%s", job.id, job.kind, job.attempts)
    handler = handlers.get(job.kind)
    if handler is None:
        with sessions() as db:
            queue.mark_failed(
                db, job.id, job.attempts, f"Unknown job kind: {job.kind}", retry=False
            )
        return True

    done = threading.Event()
    renewer = threading.Thread(
        target=_renew_lease, args=(sessions, job, lease_seconds, done), daemon=True
    )
    renewer.start()
    error: str | None = None
    try:
        handler(job.payload)
    except Exception as exc:
        log.exception("failed job=%s", job.id)
        error = f"{type(exc).__name__}: {exc}"
    finally:
        done.set()
        renewer.join()

    with sessions() as db:
        if error is None:
            queue.mark_succeeded(db, job.id, job.attempts)
        else:
            retry = job.attempts < job.max_attempts
            queue.mark_failed(db, job.id, job.attempts, error, retry=retry)
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    sessions = get_sessionmaker()
    idle = threading.Event()
    log.info("worker ready")
    try:
        while True:
            try:
                worked = run_one(sessions, settings.job_lease_seconds)
                fail_lost_runs()
                fail_lost_papers()
                fail_lost_plans()
            except OperationalError:
                log.exception("database unavailable")
                worked = False
            if not worked:
                idle.wait(settings.worker_poll_seconds)
    except KeyboardInterrupt:
        log.info("worker stopped")


if __name__ == "__main__":
    main()
