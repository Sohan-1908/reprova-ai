"""Turns an approved plan into checked code, and starts runs the user approves.

    write code -> write tests -> check in the sandbox -> [user reviews and approves a run]
                                   ^        | failed
                                   +-- fix -+

The approval of the plan allows writing and checking code. A run needs its own approval, which names
the hash of the exact code and data. Every step is stored before the next one starts, so a job that
is repeated after a crash continues where it stopped.
"""

import hashlib
import json
import logging
import shutil
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.llm import LlmError
from app.db.models import (
    Dataset,
    DatasetStatus,
    Evidence,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Job,
    JobStatus,
    ProjectStatus,
    RunStatus,
)
from app.db.session import get_sessionmaker
from app.experiments import codegen, datasets, sandbox, service
from app.jobs import queue
from app.planning.service import InvalidEdit, PlanConflict, is_approved
from app.schemas.experiment import ExperimentSpec, ResourceLimits

log = logging.getLogger("reprova.projects")

WORKING = [ProjectStatus.WRITING, ProjectStatus.CHECKING]
MAX_REPAIRS = 3
CHECK_SECONDS = 300
LOG_CHARS = 20_000


class ProjectError(Exception):
    """The project cannot continue. The message is shown to the user."""


class ProjectDeleted(Exception):
    pass


def content_hash(project: GeneratedProject, dataset: Dataset) -> str:
    """Identifies the exact code and data that an approval applies to."""
    content = {"files": project.files, "data": dataset.content_hash}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def _queue(db: Session, project: GeneratedProject, status: ProjectStatus) -> None:
    project.status, project.error = status, None
    project.job_id = queue.enqueue(db, "build_project", {"project_id": str(project.id)}).id


def _lock(db: Session, project: GeneratedProject, *allowed: ProjectStatus) -> None:
    db.refresh(project, with_for_update=True)
    if project.status not in allowed:
        raise PlanConflict(f"This cannot be done while the code is in the state {project.status}.")


def _same(db: Session, project: GeneratedProject, seen: str) -> Dataset:
    dataset = db.get_one(Dataset, project.dataset_id)
    if content_hash(project, dataset) != seen:
        raise PlanConflict("The code was changed somewhere else. Reload it and look again.")
    return dataset


def create(db: Session, plan: ExperimentPlan, dataset_id: uuid.UUID) -> GeneratedProject:
    db.refresh(plan, with_for_update=True)
    if not is_approved(db, plan):
        raise PlanConflict("Approve the plan first.")
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.status is not DatasetStatus.READY:
        raise InvalidEdit("This dataset is not ready.")
    project = GeneratedProject(
        plan_id=plan.id,
        dataset_id=dataset.id,
        plan_hash=plan.content_hash,
        repairs_left=MAX_REPAIRS,
    )
    db.add(project)
    db.flush()
    _queue(db, project, ProjectStatus.WRITING)
    db.commit()
    return project


def edit(db: Session, project: GeneratedProject, seen: str, changes: dict[str, str]) -> None:
    """The user's own changes. They are checked, but the AI does not touch them."""
    _lock(db, project, ProjectStatus.REVIEW, ProjectStatus.FAILED)
    _same(db, project, seen)
    if not set(changes) <= set(codegen.WRITTEN) or not set(codegen.WRITTEN) <= set(project.files):
        raise InvalidEdit(f"Only {', '.join(codegen.WRITTEN)} can be changed.")
    if any(not text.strip() or "\0" in text for text in changes.values()):
        raise InvalidEdit("A file cannot be empty.")
    project.files = project.files | {
        name: text.replace("\r\n", "\n") for name, text in changes.items()
    }
    project.edited_files = sorted({*project.edited_files, *changes})
    project.check_result = None
    project.repairs_left = 0
    _queue(db, project, ProjectStatus.CHECKING)
    db.commit()


def retry(db: Session, project: GeneratedProject) -> None:
    """Continue after a failure, or let the AI work on a problem that the check found."""
    _lock(db, project, ProjectStatus.FAILED, ProjectStatus.REVIEW)
    if project.status is ProjectStatus.REVIEW and not project.check_result["problem"]:
        raise PlanConflict("The check found nothing to fix.")
    unchecked = "tests.py" in project.files and project.check_result is None
    project.repairs_left = max(project.repairs_left, 1)
    _queue(db, project, ProjectStatus.CHECKING if unchecked else ProjectStatus.WRITING)
    db.commit()


def start_run(
    db: Session, project: GeneratedProject, seen: str, limits: ResourceLimits
) -> ExperimentRun:
    """The user's approval of one run. `seen` is the code and data they were looking at."""
    _lock(db, project, ProjectStatus.REVIEW)
    dataset = _same(db, project, seen)
    plan = db.get_one(ExperimentPlan, project.plan_id, with_for_update=True)
    if not is_approved(db, plan) or plan.content_hash != project.plan_hash:
        raise PlanConflict("The plan was changed after this code was written. Write new code.")
    active = select(ExperimentRun.id).where(
        ExperimentRun.project_id == project.id,
        ExperimentRun.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]),
    )
    if db.scalar(active.limit(1)):
        raise PlanConflict("This code is already running.")
    try:
        run = service.queue_run(
            db,
            plan.spec["name"],
            project.files,
            json.loads(project.files["config.json"]),
            limits,
            project_id=project.id,
            approved_hash=seen,
            edited_files=project.edited_files,
            data={
                "id": str(dataset.id),
                "name": dataset.name,
                "content_hash": dataset.content_hash,
                "files": dataset.files,
            },
        )
    except ValueError as exc:
        raise InvalidEdit(f"{exc}.") from exc
    db.commit()
    return run


def build_project(payload: dict[str, Any]) -> None:
    """Job handler. Failures are recorded on the project, where the user can retry them."""
    project_id = uuid.UUID(payload["project_id"])
    try:
        while _advance(project_id):
            pass
    except ProjectDeleted:
        pass
    except (ProjectError, codegen.CodegenError, LlmError, sandbox.SandboxError) as exc:
        _fail(GeneratedProject.id == project_id, str(exc))
    except Exception:
        log.exception("could not build project %s", project_id)
        _fail(GeneratedProject.id == project_id, "Unexpected error. See the worker log.")


def _load(db: Session, project_id: uuid.UUID, *, lock: bool = False) -> GeneratedProject:
    project = db.get(GeneratedProject, project_id, with_for_update=lock)
    if project is None:
        raise ProjectDeleted
    return project


def _advance(project_id: uuid.UUID) -> bool:
    """Do the next step and store it. Returns False when it is the user's turn."""
    with get_sessionmaker()() as db:
        project = _load(db, project_id)
        if project.status not in WORKING:
            return False
        plan = db.get_one(ExperimentPlan, project.plan_id)
        if not is_approved(db, plan) or plan.content_hash != project.plan_hash:
            raise ProjectError("The plan was changed, so this code is no longer needed.")
        spec = ExperimentSpec.model_validate(plan.spec)
        dataset = db.get_one(Dataset, project.dataset_id)
        evidence = list(db.scalars(select(Evidence).where(Evidence.plan_id == plan.id)))

    rows = sum(file["rows"] for file in dataset.files)
    before = (project.status, project.files, project.check_result)
    values: dict[str, Any]
    if project.status is ProjectStatus.CHECKING:
        result = _check(project, dataset, spec)
        # Fixes are costly, so smaller problems wait until the user asks.
        too_slow = (result["estimated_seconds"] or 0) > spec.limits.timeout_seconds
        fix = (too_slow or not result["passed"]) and project.repairs_left > 0
        done = ProjectStatus.REVIEW if result["passed"] else ProjectStatus.FAILED
        values = {
            "check_result": result,
            "status": ProjectStatus.WRITING if fix else done,
            "error": None if fix or result["passed"] else "The code did not pass its check.",
        }
    elif "model.py" not in project.files:
        written = codegen.write_code(spec, datasets.preview(dataset), rows)
        choices = [choice.strip() for choice in written.choices if choice.strip()]
        values = {
            "files": codegen.fixed_files(spec, evidence, choices)
            | {"data.py": written.data_py, "model.py": written.model_py},
            "choices": choices,
            "model": get_settings().llm_model,
        }
    elif "tests.py" not in project.files:
        tests = codegen.write_tests(spec, datasets.preview(dataset), project.files)
        values = {
            "files": project.files | {"tests.py": tests},
            "status": ProjectStatus.CHECKING,
        }
    else:
        problem = (project.check_result or {}).get("problem") or "Unknown problem"
        fixed = codegen.fix(spec, project.files, problem, rows)
        values = {
            "files": project.files | fixed,
            "check_result": None,
            "repairs_left": project.repairs_left - 1,
            "status": ProjectStatus.CHECKING,
        }

    with get_sessionmaker()() as db:
        project = _load(db, project_id, lock=True)
        if (project.status, project.files, project.check_result) != before:
            return False  # another job got here first
        for name, value in values.items():
            setattr(project, name, value)
        db.commit()
    return True


def work_dir(project_id: uuid.UUID) -> Path:
    return get_settings().storage_dir / "projects" / str(project_id)


def _check(project: GeneratedProject, dataset: Dataset, spec: ExperimentSpec) -> dict[str, Any]:
    """Run the tests and a trial on part of the data. The plan's approval covers this."""

    def is_deleted() -> bool:
        with get_sessionmaker()() as db:
            return db.get(GeneratedProject, project.id) is None

    name = f"check-{project.id}"
    root = work_dir(project.id)
    limits = spec.limits.model_copy(
        update={"timeout_seconds": min(CHECK_SECONDS, spec.limits.timeout_seconds)}
    )
    image = sandbox.ensure_image()
    sandbox.remove_container(name)  # left over if a worker died here
    shutil.rmtree(root, ignore_errors=True)
    try:
        service.write_files(root / "code", project.files)
        factor = datasets.write_sample(dataset, root / "data")
        datasets.make_readable(root / "data")
        outcome = sandbox.run_sandboxed(
            name,
            image,
            root / "code",
            limits,
            root / "log.txt",
            is_deleted,
            data_dir=root / "data",
            script="check.py",
        )
        text = (root / "log.txt").read_text("utf-8", errors="replace").replace("\0", "")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    if outcome.outcome is sandbox.Outcome.CANCELLED:
        raise ProjectDeleted

    status, error, _ = service.judge(limits, outcome)
    passed = status is RunStatus.COMPLETED
    seconds = _seconds(outcome.files.get("timing.json")) if passed else None
    estimate = None if seconds is None else seconds * factor
    problems = []
    if not passed:
        problems.append(f"{error}. End of the log:\n{text[-codegen.PROBLEM_CHARS :]}")
    if estimate is not None and estimate > spec.limits.timeout_seconds:
        problems.append(
            f"Too slow: the trial suggests about {estimate:.0f} seconds on the full data, and the "
            f"limit is {spec.limits.timeout_seconds}. Make the slowest part much faster."
        )
    if unused := codegen.unused_settings(spec, project.files):
        problems.append(f"data.py and model.py never read these settings: {', '.join(unused)}")
    return {
        "passed": passed,
        "problem": "\n\n".join(problems) or None,
        "log": text[-LOG_CHARS:],
        "estimated_seconds": estimate,
    }


def _seconds(content: bytes | None) -> float | None:
    """The code could have written anything here."""
    try:
        seconds = json.loads(content or b"")["seconds"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    valid = isinstance(seconds, int | float) and 0 <= seconds < 10**6
    return float(seconds) if valid else None


def _fail(which: Any, error: str) -> None:
    with get_sessionmaker()() as db:
        db.execute(
            update(GeneratedProject)
            .where(which, GeneratedProject.status.in_(WORKING))
            .values(status=ProjectStatus.FAILED, error=error)
        )
        db.commit()


def fail_lost_projects() -> None:
    """Close projects whose job kept dying with its worker."""
    lost = select(Job.id).where(Job.status == JobStatus.FAILED)
    _fail(GeneratedProject.job_id.in_(lost), "Writing the code stopped unexpectedly.")
