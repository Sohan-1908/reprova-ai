"""Turns an approved plan into checked code, and starts runs the user approves.

    write code -> write tests -> check in the sandbox -> [user reviews and approves a run]
                                   ^        | failed
                                   +-- fix -+

The approval of the plan allows writing and checking code. A run needs its own approval, which names
the hash of the exact code and data. A change that the critic proposes starts new code from the code
of its run, once the user approves the change; that code is checked and approved like any other.

Every step is stored before the next one starts, so a job that is repeated after a crash continues
where it stopped.
"""

import hashlib
import json
import logging
import shutil
import uuid
from itertools import takewhile
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agents import coder, critic
from app.agents.loop import Step, short
from app.core.config import get_settings
from app.core.llm import LlmError
from app.db.models import (
    Dataset,
    DatasetStatus,
    Decision,
    Evidence,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Job,
    JobStatus,
    ProjectStatus,
    RunArtifact,
    RunReport,
    RunStatus,
)
from app.db.session import get_sessionmaker
from app.experiments import checklist, datasets, sandbox, service
from app.experiments.fairness import read_facts
from app.jobs import queue
from app.planning import service as plans
from app.planning.service import InvalidEdit, PlanConflict, is_approved
from app.schemas.experiment import ExperimentSpec, ResourceLimits, label
from app.schemas.report import Explanation, ProposedChange, Report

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


def made_from(db: Session, run_id: uuid.UUID, change_hash: str) -> GeneratedProject | None:
    """The latest code that was made with this change of the critic."""
    query = select(GeneratedProject).where(
        GeneratedProject.change["run_id"].astext == str(run_id),
        GeneratedProject.change["change"]["content_hash"].astext == change_hash,
    )
    return db.scalar(query.order_by(GeneratedProject.created_at.desc()).limit(1))


def improve(db: Session, run: ExperimentRun, base: dict[str, str], seen: str) -> GeneratedProject:
    """The user's approval of a change the critic proposed. `base` is the code that ran.

    Starts new code with that change. It still needs its own approval to run.
    """
    report = db.get_one(RunReport, run.id)
    explanation = report.explanation and Explanation.model_validate(report.explanation)
    change = explanation and explanation.change
    if not change or change.content_hash != seen:
        raise PlanConflict("The critic's proposal has changed. Reload it and look again.")
    old = db.get_one(GeneratedProject, run.project_id)
    plan = db.get_one(ExperimentPlan, old.plan_id, with_for_update=True)
    if made := made_from(db, run.id, seen):
        return made  # approved twice
    if not is_approved(db, plan) or plan.content_hash != old.plan_hash:
        raise PlanConflict("The plan was changed after this run, so the change no longer fits it.")
    measured = Report.model_validate(report.content).measured_value
    dataset_id, choices, edited, model = old.dataset_id, old.choices, old.edited_files, old.model
    links = old.step_links
    if change.kind == "setting":
        _change_setting(db, plan, change)
        plan = db.get_one(ExperimentPlan, plan.id, with_for_update=True)
    spec = ExperimentSpec.model_validate(plan.spec)
    evidence = list(db.scalars(select(Evidence).where(Evidence.plan_id == plan.id)))
    choices = [*choices, f"Changed after an earlier run: {change.title}"]
    project = GeneratedProject(
        plan_id=plan.id,
        dataset_id=dataset_id,
        plan_hash=plan.content_hash,
        repairs_left=MAX_REPAIRS,
        files=coder.fixed_files(spec, evidence, choices) | base,
        choices=choices,
        step_links=links,
        edited_files=edited,
        model=model,
        change={
            "run_id": str(run.id),
            "measured": measured,
            "change": change.model_dump(mode="json"),
            "base": base,
            "applied": change.kind == "setting",  # code takes it from config.json
        },
    )
    if change.kind == "setting":
        project.steps = [_step("change_setting", f"{label(change.setting)}: {change.value}")]
    db.add(project)
    db.flush()
    applied = project.change["applied"]
    _queue(db, project, ProjectStatus.CHECKING if applied else ProjectStatus.WRITING)
    db.commit()
    return project


def _change_setting(db: Session, plan: ExperimentPlan, change: ProposedChange) -> None:
    """Changes the plan and approves it: the user approved exactly this value. Commits."""
    quote = change.evidence[0]
    reason = f"Changed after a run. The paper says on page {quote.page}: “{short(quote.quote)}”"
    spec = ExperimentSpec.model_validate(plan.spec)
    new = critic.with_setting(spec, change.setting, change.value, reason)
    plans.edit(db, plan, plan.content_hash, new)
    plans.decide(db, plan, new.content_hash(), Decision.APPROVED)


def _step(tool: str, outcome: str) -> dict[str, Any]:
    return Step(agent="coder", tool=tool, outcome=short(outcome)).model_dump()


def _lines(files: dict[str, str], *names: str) -> str:
    return ", ".join(f"{name} ({files[name].count(chr(10)) + 1} lines)" for name in names)


def edit(db: Session, project: GeneratedProject, seen: str, changes: dict[str, str]) -> None:
    """The user's own changes. They are checked, but the AI does not touch them."""
    _lock(db, project, ProjectStatus.REVIEW, ProjectStatus.FAILED)
    _same(db, project, seen)
    if not set(changes) <= set(coder.WRITTEN) or not set(coder.WRITTEN) <= set(project.files):
        raise InvalidEdit(f"Only {', '.join(coder.WRITTEN)} can be changed.")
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
    waiting = project.change and not project.change["applied"]
    unchecked = "tests.py" in project.files and project.check_result is None and not waiting
    project.repairs_left = max(project.repairs_left, 1)
    _queue(db, project, ProjectStatus.CHECKING if unchecked else ProjectStatus.WRITING)
    db.commit()


def start_run(
    db: Session, project: GeneratedProject, seen: str, limits: ResourceLimits
) -> ExperimentRun:
    """The user's approval of one run. `seen` is the code and data they were looking at."""
    _lock(db, project, ProjectStatus.REVIEW)
    dataset = _same(db, project, seen)
    plan = _runnable(db, project)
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


STOPPED = (RunStatus.CANCELLED, RunStatus.TIMED_OUT)


def resumable(db: Session, run: ExperimentRun) -> str | None:
    """The hash that an approval to continue this run names, or None if that is not possible.

    It covers the code and data that were approved before, and the checkpoint.
    """
    if run.status not in STOPPED or run.project_id is None:
        return None
    checkpoint = _checkpoint(db, run)
    project = db.get_one(GeneratedProject, run.project_id)
    plan = db.get_one(ExperimentPlan, project.plan_id)
    if (
        checkpoint is None
        or project.status is not ProjectStatus.REVIEW
        or content_hash(project, db.get_one(Dataset, project.dataset_id)) != run.approved_hash
        or not is_approved(db, plan)
        or plan.content_hash != project.plan_hash
    ):
        return None
    return hashlib.sha256(f"{run.approved_hash} {checkpoint.sha256}".encode()).hexdigest()


def _checkpoint(db: Session, run: ExperimentRun) -> RunArtifact | None:
    return db.scalar(
        select(RunArtifact).where(
            RunArtifact.run_id == run.id, RunArtifact.name == service.CHECKPOINT
        )
    )


def resume_run(db: Session, run: ExperimentRun, seen: str) -> ExperimentRun:
    """The user's approval to continue a stopped run, with the same code, data and limits."""
    project = db.get_one(GeneratedProject, run.project_id) if run.project_id else None
    if project is not None:
        db.refresh(project, with_for_update=True)
    if project is None or resumable(db, run) != seen:
        raise PlanConflict("This run cannot be continued. Its code or plan may have changed.")
    _runnable(db, project)
    checkpoint = _checkpoint(db, run)
    seconds = (run.finished_at - run.started_at).total_seconds() if run.started_at else 0
    new = service.queue_run(
        db,
        run.name,
        project.files,
        run.config,
        ResourceLimits.model_validate(run.limits),
        project_id=project.id,
        approved_hash=run.approved_hash,
        edited_files=run.edited_files,
        data=run.data,
        resumed={
            "run_id": str(run.id),
            "checkpoint": checkpoint.sha256,
            "seconds": seconds + (run.resumed or {}).get("seconds", 0),
        },
    )
    try:
        service.hand_over_checkpoint(run, new.id, checkpoint.sha256)
    except (OSError, ValueError) as exc:
        db.rollback()
        service.remove_files([new.id])
        raise PlanConflict("The checkpoint of this run is missing or was changed.") from exc
    db.commit()
    return new


def _runnable(db: Session, project: GeneratedProject) -> ExperimentPlan:
    """The approved plan of code that may start running now."""
    plan = db.get_one(ExperimentPlan, project.plan_id, with_for_update=True)
    if not is_approved(db, plan) or plan.content_hash != project.plan_hash:
        raise PlanConflict("The plan was changed after this code was written. Write new code.")
    active = select(ExperimentRun.id).where(
        ExperimentRun.project_id == project.id,
        ExperimentRun.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]),
    )
    if db.scalar(active.limit(1)):
        raise PlanConflict("This code is already running.")
    return plan


def build_project(payload: dict[str, Any]) -> None:
    """Job handler. Failures are recorded on the project, where the user can retry them."""
    project_id = uuid.UUID(payload["project_id"])
    try:
        while _advance(project_id):
            pass
    except ProjectDeleted:
        pass
    except (ProjectError, coder.CoderError, LlmError, sandbox.SandboxError) as exc:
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
        too_slow = (result["estimated_seconds"] or 0) > spec.limits.timeout_seconds
        fix = (too_slow or not result["passed"]) and project.repairs_left > 0
        # Code that works may ignore a setting. The last repair is kept, in case this breaks it.
        ignores = bool(coder.unused_settings(spec, project.files))
        fix = fix or (ignores and project.repairs_left > 1)
        done = ProjectStatus.REVIEW if result["passed"] else ProjectStatus.FAILED
        values = {
            "check_result": result,
            "status": ProjectStatus.WRITING if fix else done,
            "error": None if fix or result["passed"] else "The code did not pass its check.",
        }
        outcome = "passed" if result["passed"] else "did not pass"
        if result["problem"]:
            outcome += f"; {result['problem']}"
        step = _step("run_tests", outcome)
    elif "model.py" not in project.files:
        written = coder.write_code(spec, datasets.preview(dataset), rows)
        choices = [choice.strip() for choice in written.choices if choice.strip()]
        values = {
            "files": coder.fixed_files(spec, evidence, choices)
            | {"data.py": written.data_py, "model.py": written.model_py},
            "choices": choices,
            "step_links": checklist.valid_links(
                written.steps, [coder.without_result(spec, s) for s in spec.implementation_steps]
            ),
            "model": get_settings().llm_model,
        }
        step = _step("write_code", _lines(values["files"], "data.py", "model.py"))
    elif "tests.py" not in project.files:
        tests = coder.write_tests(spec, datasets.preview(dataset), project.files)
        values = {
            "files": project.files | {"tests.py": tests},
            "status": ProjectStatus.CHECKING,
        }
        step = _step("write_tests", _lines(values["files"], "tests.py"))
    elif project.change and not project.change["applied"]:
        revised, note = coder.revise(spec, project.files, project.change["change"], rows)
        values = {
            "files": project.files | revised,
            "change": project.change | {"applied": True},
            "status": ProjectStatus.CHECKING,
        }
        step = _step("change_code", note)
    else:
        problem = (project.check_result or {}).get("problem") or "Unknown problem"
        if tried := _tried(project.steps):
            problem += "\n\nThis was tried already, and did not solve it:\n" + "\n".join(tried)
        try:
            fixed, cause = coder.fix(spec, project.files, problem, rows)
            values = {
                "files": project.files | fixed,
                "check_result": None,
                "repairs_left": project.repairs_left - 1,
                "status": ProjectStatus.CHECKING,
            }
        except (coder.CoderError, LlmError) as exc:
            if not (project.check_result or {}).get("passed"):
                raise
            # The code works. The page shows what is left, and the user can ask for another try.
            values, cause = {"status": ProjectStatus.REVIEW}, f"Not done: {exc}"
        step = _step("repair_code", cause)

    with get_sessionmaker()() as db:
        project = _load(db, project_id, lock=True)
        if (project.status, project.files, project.check_result) != before:
            return False  # another job got here first
        for name, value in values.items():
            setattr(project, name, value)
        project.steps = [*project.steps, step]
        db.commit()
    return True


def _tried(steps: list[dict[str, Any]]) -> list[str]:
    """What the last repairs in a row did."""
    row = takewhile(lambda step: step["tool"] in ("repair_code", "run_tests"), reversed(steps))
    return [f"- {step['outcome']}" for step in row if step["tool"] == "repair_code"][::-1]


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
    seconds = read_facts(outcome.files.get("timing.json")).get("seconds") if passed else None
    estimate = None if seconds is None else seconds * factor
    problems = []
    if not passed:
        problems.append(f"{error}. End of the log:\n{text[-coder.PROBLEM_CHARS :]}")
    if estimate is not None and estimate > spec.limits.timeout_seconds:
        problems.append(
            f"Too slow: the trial suggests about {estimate:.0f} seconds on the full data, and the "
            f"limit is {spec.limits.timeout_seconds}. Make the slowest part much faster."
        )
    if unused := coder.unused_settings(spec, project.files):
        problems.append(
            f"data.py and model.py never read these settings: {', '.join(unused)}. Read each one "
            "and let it decide what the code does, so that another value would change the result. "
            "Raise a ValueError for values that the method cannot follow. Naming a setting without "
            "using it is not a correction."
        )
    return {
        "passed": passed,
        "problem": "\n\n".join(problems) or None,
        "log": text[-LOG_CHARS:],
        "estimated_seconds": estimate,
    }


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
