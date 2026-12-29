"""Creates, executes and records experiment runs."""

import hashlib
import json
import logging
import shutil
import uuid
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    ExperimentRun,
    Job,
    JobStatus,
    RunArtifact,
    RunMetric,
    RunStatus,
)
from app.db.session import get_sessionmaker
from app.experiments import sandbox
from app.jobs import queue
from app.schemas.experiment import ResourceLimits
from app.schemas.metrics import MetricsFile

log = logging.getLogger("reprova.experiments")


def run_dir(run_id: uuid.UUID) -> Path:
    return get_settings().storage_dir / "runs" / str(run_id)


def hash_code(code_dir: Path) -> str:
    """Hash every file's path and content. Links are refused: they could point anywhere."""
    lines = []
    root = code_dir.resolve()
    for path in code_dir.rglob("*"):
        if path.resolve() != root / path.relative_to(code_dir):  # symlinks and Windows junctions
            raise ValueError(f"Links are not allowed in experiment code: {path.name}")
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            lines.append([path.relative_to(code_dir).as_posix(), digest])
    return hashlib.sha256(json.dumps(sorted(lines)).encode()).hexdigest()


def create_run(
    db: Session, name: str, source: Path, config: dict[str, Any], limits: ResourceLimits
) -> ExperimentRun:
    """Snapshot the code and queue it, in the caller's transaction."""
    settings = get_settings()
    if (
        limits.cpus > settings.sandbox_max_cpus
        or limits.memory_mb > settings.sandbox_max_memory_mb
        or limits.timeout_seconds > settings.sandbox_max_timeout_seconds
    ):
        raise ValueError("The run asks for more resources than this installation allows")
    if not (source / "main.py").is_file():
        raise ValueError("Experiment code needs a main.py")
    hash_code(source)  # refuses links before anything is copied
    run_id = uuid.uuid4()
    code_dir = run_dir(run_id) / "code"
    shutil.copytree(source, code_dir, ignore=shutil.ignore_patterns("__pycache__"))
    (code_dir / "config.json").write_text(json.dumps(config, indent=2, allow_nan=False), "utf-8")
    for path in [code_dir, *code_dir.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)  # readable by the sandbox user on Linux

    job = queue.enqueue(db, "experiment_run", {"run_id": str(run_id)}, max_attempts=1)
    run = ExperimentRun(
        id=run_id,
        job_id=job.id,
        name=name,
        code_hash=hash_code(code_dir),
        config=config,
        limits=limits.model_dump(),
    )
    db.add(run)
    db.flush()
    return run


def request_cancel(db: Session, run_id: uuid.UUID) -> None:
    """Cancel a queued run now, or ask the worker to stop a running one. Commits."""
    db.execute(
        update(ExperimentRun).where(ExperimentRun.id == run_id).values(cancel_requested=True)
    )
    db.execute(
        update(ExperimentRun)
        .where(ExperimentRun.id == run_id, ExperimentRun.status == RunStatus.QUEUED)
        .values(status=RunStatus.CANCELLED, finished_at=func.now())
    )
    db.commit()


def _transition(db: Session, run_id: uuid.UUID, old: RunStatus, **values: Any) -> bool:
    """Change a run only if it is still in the expected state."""
    result = db.execute(
        update(ExperimentRun)
        .where(ExperimentRun.id == run_id, ExperimentRun.status == old)
        .values(**values)
    )
    return result.rowcount == 1


def execute_run(payload: dict[str, Any]) -> None:
    """Job handler: run one queued experiment and record what happened."""
    run_id = uuid.UUID(payload["run_id"])
    sessions = get_sessionmaker()
    with sessions() as db:
        started = _transition(
            db, run_id, RunStatus.QUEUED, status=RunStatus.RUNNING, started_at=func.now()
        )
        db.commit()
        if not started:
            log.info("run %s is no longer queued", run_id)
            return
        run = db.get_one(ExperimentRun, run_id)

    metrics: list[RunMetric] = []
    artifacts: list[RunArtifact] = []
    result: dict[str, Any]
    try:
        result, metrics, artifacts = _execute(run)
    except (sandbox.SandboxError, ValueError) as exc:
        log.warning("run %s failed: %s", run_id, exc)
        result = {"status": RunStatus.FAILED, "error": str(exc)}
    except BaseException as exc:  # includes Ctrl+C: never leave the run looking active
        with sessions() as db:
            _transition(
                db,
                run_id,
                RunStatus.RUNNING,
                status=RunStatus.FAILED,
                error=f"Worker error: {type(exc).__name__}",
                finished_at=func.now(),
            )
            db.commit()
        raise

    with sessions() as db:
        if _transition(db, run_id, RunStatus.RUNNING, finished_at=func.now(), **result):
            db.add_all([*metrics, *artifacts])
        db.commit()


def _execute(run: ExperimentRun) -> tuple[dict[str, Any], list[RunMetric], list[RunArtifact]]:
    directory = run_dir(run.id)
    code_dir = directory / "code"
    image = sandbox.ensure_image()
    environment = sandbox.describe_environment(image)
    sessions = get_sessionmaker()
    with sessions() as db:
        _transition(db, run.id, RunStatus.RUNNING, environment=environment)
        db.commit()

    def is_cancelled() -> bool:
        with sessions() as db:
            return bool(
                db.scalar(select(ExperimentRun.cancel_requested).where(ExperimentRun.id == run.id))
            )

    # Checked last, so the code that runs is the code that was approved.
    if hash_code(code_dir) != run.code_hash:
        raise ValueError("The code changed after the run was created, so it was not executed")
    outcome = sandbox.run_sandboxed(
        str(run.id),
        image,
        code_dir,
        ResourceLimits.model_validate(run.limits),
        directory / "log.txt",
        is_cancelled,
    )

    artifacts = []
    artifact_dir = directory / "artifacts"
    artifact_dir.mkdir()
    for name, content in outcome.files.items():
        (artifact_dir / name).write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        artifacts.append(RunArtifact(run_id=run.id, name=name, size=len(content), sha256=digest))

    status, error, metrics = _judge(run, outcome)
    return {"status": status, "error": error, "exit_code": outcome.exit_code}, metrics, artifacts


def _judge(
    run: ExperimentRun, outcome: sandbox.SandboxResult
) -> tuple[RunStatus, str | None, list[RunMetric]]:
    match outcome.outcome:
        case sandbox.Outcome.CANCELLED:
            return RunStatus.CANCELLED, None, []
        case sandbox.Outcome.TIMED_OUT:
            seconds = run.limits["timeout_seconds"]
            return RunStatus.TIMED_OUT, f"Stopped at the {seconds} second limit", []
        case sandbox.Outcome.OUT_OF_MEMORY:
            memory = run.limits["memory_mb"]
            return RunStatus.OUT_OF_MEMORY, f"Exceeded the {memory} MB memory limit", []
    if outcome.exit_code != 0:
        return RunStatus.FAILED, f"The experiment exited with code {outcome.exit_code}", []
    if "metrics.json" not in outcome.files:
        return RunStatus.FAILED, "The experiment did not write metrics.json", []
    try:
        parsed = MetricsFile.model_validate_json(outcome.files["metrics.json"])
    except ValidationError as exc:
        return RunStatus.FAILED, f"metrics.json is invalid: {exc}"[:2000], []
    metrics = [RunMetric(run_id=run.id, **metric.model_dump()) for metric in parsed.metrics]
    return RunStatus.COMPLETED, None, metrics


def fail_lost_runs() -> None:
    """Close runs whose job was abandoned by a dead worker, and remove their containers."""
    with get_sessionmaker()() as db:
        lost = db.scalars(
            update(ExperimentRun)
            .where(
                ExperimentRun.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]),
                ExperimentRun.job_id.in_(select(Job.id).where(Job.status == JobStatus.FAILED)),
            )
            .values(
                status=RunStatus.FAILED,
                error="The worker stopped before the run finished",
                finished_at=func.now(),
            )
            .returning(ExperimentRun.id)
        ).all()
        db.commit()
    for run_id in lost:
        log.warning("run %s was lost", run_id)
        try:
            sandbox.remove_container(str(run_id))
        except sandbox.SandboxError:
            log.exception("could not remove the container of lost run %s", run_id)
