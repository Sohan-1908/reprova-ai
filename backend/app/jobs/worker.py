"""Background worker process: python -m app.jobs.worker"""

import logging
import threading
import uuid
from collections.abc import Callable, Collection, Mapping
from typing import Any

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.agents.planner import advance_plan
from app.agents.service import fail_lost_agents, run_agent
from app.core.config import get_settings
from app.db.models import Job
from app.db.session import get_sessionmaker
from app.experiments.datasets import download_dataset, fail_lost_downloads
from app.experiments.projects import build_project, fail_lost_projects
from app.experiments.report import write_report
from app.experiments.service import execute_run, fail_lost_runs
from app.ingestion.service import fail_lost_papers, ingest_paper
from app.jobs import queue
from app.planning.service import fail_lost_plans
from app.retrieval.related import fail_lost_searches, find_related

log = logging.getLogger("reprova.worker")

Handler = Callable[[dict[str, Any]], None]


def ping(payload: dict[str, Any]) -> None:
    """No-op job used by the smoke test."""


def run_experiment(payload: dict[str, Any]) -> None:
    execute_run(payload)
    write_report(uuid.UUID(payload["run_id"]))


HANDLERS: dict[str, Handler] = {
    "ping": ping,
    "experiment_run": run_experiment,
    "ingest_paper": ingest_paper,
    "advance_plan": advance_plan,
    "download_dataset": download_dataset,
    "build_project": build_project,
    "agent_run": run_agent,
    "find_related": find_related,
}
RUNS = {"experiment_run"}
AGENTS = {"agent_run"}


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
    kinds: Collection[str] = (),
) -> bool:
    """Run at most one job, of the given kinds if any are named. Returns False if there was none."""
    with sessions() as db:
        job = queue.claim_next(db, lease_seconds, kinds)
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


def work(kinds: Collection[str], clean_up: Collection[Callable[[], None]]) -> None:
    settings = get_settings()
    sessions = get_sessionmaker()
    idle = threading.Event()
    while True:
        try:
            worked = run_one(sessions, settings.job_lease_seconds, kinds=kinds)
            for close_lost in clean_up:
                close_lost()
        except Exception:  # often the database is away for a moment
            log.exception("could not look for work")
            worked = False
        if not worked:
            idle.wait(settings.worker_poll_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # A run can take an hour and code a few minutes, so questions and goals do not wait for them.
    # The extra threads may die with the process at any time: their jobs are repeated, or closed.
    others = [
        fail_lost_papers,
        fail_lost_plans,
        fail_lost_downloads,
        fail_lost_projects,
        fail_lost_searches,
    ]
    for kinds, clean_up in (
        (HANDLERS.keys() - RUNS - AGENTS, others),
        (AGENTS, [fail_lost_agents]),
    ):
        threading.Thread(target=work, args=(kinds, clean_up), daemon=True).start()
    log.info("worker ready")
    try:
        work(RUNS, [fail_lost_runs])
    except KeyboardInterrupt:
        log.info("worker stopped")


if __name__ == "__main__":
    main()
