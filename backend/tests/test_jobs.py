import threading
import time

from app.db.models import Job, JobStatus
from app.jobs import queue
from app.jobs.worker import run_one


def add(sessions, kind="ping", **kwargs):
    with sessions() as db:
        job = queue.enqueue(db, kind, **kwargs)
        db.commit()
        return job.id


def get(sessions, job_id):
    with sessions() as db:
        return db.get(Job, job_id)


def test_job_runs_with_its_payload(sessions):
    seen = []
    job_id = add(sessions, "work", payload={"n": 1})
    assert run_one(sessions, 60, {"work": seen.append})
    assert seen == [{"n": 1}]
    assert get(sessions, job_id).status is JobStatus.SUCCEEDED
    assert not run_one(sessions, 60)


def test_uncommitted_job_is_never_visible(sessions):
    with sessions() as db:
        queue.enqueue(db, "ping")
        db.rollback()
    assert not run_one(sessions, 60)


def test_failure_is_retried_then_recorded(sessions):
    def boom(payload):
        raise ValueError("bad paper")

    job_id = add(sessions, "work", max_attempts=2)
    run_one(sessions, 60, {"work": boom})
    assert get(sessions, job_id).status is JobStatus.QUEUED
    run_one(sessions, 60, {"work": boom})
    job = get(sessions, job_id)
    assert (job.status, job.attempts, job.error) == (JobStatus.FAILED, 2, "ValueError: bad paper")
    assert job.finished_at is not None


def test_unknown_kind_fails_without_retry(sessions):
    job_id = add(sessions, "nope")
    run_one(sessions, 60)
    assert get(sessions, job_id).status is JobStatus.FAILED


def test_two_workers_never_claim_the_same_job(sessions):
    ids = {add(sessions) for _ in range(20)}
    claimed, barrier = [], threading.Barrier(4)

    def work():
        barrier.wait()
        with sessions() as db:
            while job := queue.claim_next(db, 60):
                claimed.append(job.id)

    threads = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(claimed) == 20 and set(claimed) == ids


def test_crashed_worker_loses_the_job_to_a_new_one(sessions):
    job_id = add(sessions)
    with sessions() as db:
        old_attempt = queue.claim_next(db, -1).attempts  # lease already expired
        new_attempt = queue.claim_next(db, 60).attempts
        assert not queue.mark_succeeded(db, job_id, old_attempt)
        assert queue.mark_succeeded(db, job_id, new_attempt)


def test_crashed_single_attempt_job_is_failed_not_rerun(sessions):
    job_id = add(sessions, max_attempts=1)
    with sessions() as db:
        queue.claim_next(db, -1)
        assert queue.claim_next(db, 60) is None
    assert get(sessions, job_id).status is JobStatus.FAILED


def test_lease_is_renewed_while_a_long_job_runs(sessions):
    stolen = []

    def slow(payload):
        time.sleep(1.5)  # longer than the 0.9 s lease
        with sessions() as db:
            stolen.append(queue.claim_next(db, 60))

    job_id = add(sessions, "work")
    run_one(sessions, 0.9, {"work": slow})
    assert stolen == [None]
    assert get(sessions, job_id).status is JobStatus.SUCCEEDED
