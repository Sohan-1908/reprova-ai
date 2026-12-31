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
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Job,
    JobStatus,
    RunArtifact,
    RunMetric,
    RunStatus,
)
from app.db.session import get_sessionmaker
from app.experiments import datasets, sandbox
from app.jobs import queue
from app.schemas.experiment import ResourceLimits
from app.schemas.metrics import Metric, MetricsFile

log = logging.getLogger("reprova.experiments")

CHECKPOINT = "checkpoint.pkl"  # written by sandbox/template/progress.py; only ever opened there


def run_dir(run_id: uuid.UUID) -> Path:
    return get_settings().storage_dir / "runs" / str(run_id)


def usage_path(run_id: uuid.UUID) -> Path:
    """One JSON list per line: seconds since the start, CPUs, MB of memory."""
    return run_dir(run_id) / "usage.jsonl"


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


def config_text(config: dict[str, Any]) -> str:
    return json.dumps(config, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def write_files(folder: Path, files: dict[str, str]) -> None:
    folder.mkdir(parents=True)
    for name, text in files.items():
        (folder / name).write_text(text, "utf-8", newline="\n")
    datasets.make_readable(folder)


def create_run(
    db: Session, name: str, source: Path, config: dict[str, Any], limits: ResourceLimits
) -> ExperimentRun:
    """Queue handwritten code, in the caller's transaction."""
    if not (source / "main.py").is_file():
        raise ValueError("Experiment code needs a main.py")
    hash_code(source)  # refuses links before anything is copied
    files = {
        path.relative_to(source).as_posix(): path.read_text("utf-8")
        for path in source.iterdir()
        if path.is_file()
    }
    return queue_run(db, name, files | {"config.json": config_text(config)}, config, limits)


def queue_run(
    db: Session,
    name: str,
    files: dict[str, str],
    config: dict[str, Any],
    limits: ResourceLimits,
    **links: Any,
) -> ExperimentRun:
    """Snapshot the code and queue it, in the caller's transaction."""
    settings = get_settings()
    if (
        limits.cpus > settings.sandbox_max_cpus
        or limits.memory_mb > settings.sandbox_max_memory_mb
        or limits.timeout_seconds > settings.sandbox_max_timeout_seconds
    ):
        raise ValueError("The run asks for more resources than this installation allows")
    run_id = uuid.uuid4()
    code_dir = run_dir(run_id) / "code"
    write_files(code_dir, files)

    job = queue.enqueue(db, "experiment_run", {"run_id": str(run_id)}, max_attempts=1)
    run = ExperimentRun(
        id=run_id,
        job_id=job.id,
        name=name,
        code_hash=hash_code(code_dir),
        config=config,
        limits=limits.model_dump(),
        **links,
    )
    db.add(run)
    db.flush()
    return run


def hand_over_checkpoint(old: ExperimentRun, new_id: uuid.UUID, expected: str) -> None:
    """Copy the checkpoint of a stopped run into the folder of the run that continues it."""
    content = (run_dir(old.id) / "artifacts" / CHECKPOINT).read_bytes()
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError("The checkpoint of the earlier run was changed")
    folder = run_dir(new_id) / "checkpoint"
    folder.mkdir(parents=True)
    (folder / CHECKPOINT).write_bytes(content)
    datasets.make_readable(folder)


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


def runs_in(db: Session, *conditions: Any) -> list[uuid.UUID]:
    """Runs of the projects or plans that match, to remove their files after deleting them."""
    query = select(ExperimentRun.id).join(GeneratedProject).join(ExperimentPlan)
    return list(db.scalars(query.where(*conditions)))


def remove_files(run_ids: list[uuid.UUID]) -> None:
    """For deleted runs. The worker stops one that is running and then removes what is left."""
    for run_id in run_ids:
        shutil.rmtree(run_dir(run_id), ignore_errors=True)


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
        deleted = db.get(ExperimentRun, run_id) is None
    if deleted:
        remove_files([run_id])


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
            query = select(ExperimentRun.cancel_requested).where(ExperimentRun.id == run.id)
            return db.scalar(query) is not False  # also when the run was deleted

    data_dir = None
    if run.data is not None:
        datasets.verify(run.data["id"], run.data["files"])
        data_dir = datasets.folder(run.data["id"])
    checkpoint_dir = None
    if run.resumed is not None:
        checkpoint_dir = directory / "checkpoint"
        content = (checkpoint_dir / CHECKPOINT).read_bytes()
        if hashlib.sha256(content).hexdigest() != run.resumed["checkpoint"]:
            raise ValueError("The checkpoint changed after the approval, so nothing was executed")
    # Checked last, so the code that runs is the code that was approved.
    if hash_code(code_dir) != run.code_hash:
        raise ValueError("The code changed after the run was created, so it was not executed")
    limits = ResourceLimits.model_validate(run.limits)

    def record(usage: sandbox.Usage) -> None:
        with open(usage_path(run.id), "a", encoding="utf-8", newline="\n") as file:
            row = [usage.seconds, round(usage.cpus, 3), round(usage.memory_mb, 1)]
            file.write(json.dumps(row) + "\n")

    outcome = sandbox.run_sandboxed(
        str(run.id),
        image,
        code_dir,
        limits,
        directory / "log.txt",
        is_cancelled,
        data_dir=data_dir,
        checkpoint_dir=checkpoint_dir,
        on_usage=record,
    )

    artifacts = []
    artifact_dir = directory / "artifacts"
    artifact_dir.mkdir(parents=True)
    for name, content in outcome.files.items():
        (artifact_dir / name).write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        artifacts.append(RunArtifact(run_id=run.id, name=name, size=len(content), sha256=digest))

    status, error, found = judge(limits, outcome)
    metrics = [RunMetric(run_id=run.id, **metric.model_dump()) for metric in found]
    return {"status": status, "error": error, "exit_code": outcome.exit_code}, metrics, artifacts


def judge(
    limits: ResourceLimits, outcome: sandbox.SandboxResult
) -> tuple[RunStatus, str | None, list[Metric]]:
    match outcome.outcome:
        case sandbox.Outcome.CANCELLED:
            return RunStatus.CANCELLED, None, []
        case sandbox.Outcome.TIMED_OUT:
            error = f"Stopped at the {limits.timeout_seconds} second limit"
            return RunStatus.TIMED_OUT, error, []
        case sandbox.Outcome.OUT_OF_MEMORY:
            error = f"Exceeded the {limits.memory_mb} MB memory limit"
            return RunStatus.OUT_OF_MEMORY, error, []
    if outcome.exit_code != 0:
        return RunStatus.FAILED, f"The experiment exited with code {outcome.exit_code}", []
    if "metrics.json" not in outcome.files:
        return RunStatus.FAILED, "The experiment did not write metrics.json", []
    try:
        parsed = MetricsFile.model_validate_json(outcome.files["metrics.json"])
    except ValidationError as exc:
        return RunStatus.FAILED, f"metrics.json is invalid: {exc}"[:2000], []
    return RunStatus.COMPLETED, None, parsed.metrics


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
