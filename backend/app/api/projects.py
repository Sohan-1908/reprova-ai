"""Generated code and its runs. Nothing here executes code: that is the worker's job."""

import codecs
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.plans import FoundPlan, attempt
from app.core import llm
from app.core.config import get_settings
from app.db.models import (
    Dataset,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    RunArtifact,
    RunMetric,
    RunStatus,
)
from app.db.session import get_db
from app.experiments import codegen, projects, service
from app.planning.service import is_approved
from app.schemas.experiment import ExperimentSpec, ResourceLimits
from app.schemas.project import (
    LogRead,
    ProjectCreate,
    ProjectEdit,
    ProjectRead,
    ProjectSummary,
    RunApproval,
    RunRead,
    RunSummary,
)

router = APIRouter(tags=["projects"])
Db = Annotated[Session, Depends(get_db)]
LOG_BLOCK = 256 * 1024


def find_project(project_id: uuid.UUID, db: Db) -> GeneratedProject:
    project = db.get(GeneratedProject, project_id)
    if project is None:
        raise HTTPException(404, "Code not found")
    return project


def find_run(run_id: uuid.UUID, db: Db) -> ExperimentRun:
    run = db.get(ExperimentRun, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run


FoundProject = Annotated[GeneratedProject, Depends(find_project)]
FoundRun = Annotated[ExperimentRun, Depends(find_run)]


def _summary(db: Session, project: GeneratedProject, plan: ExperimentPlan) -> ProjectSummary:
    current = is_approved(db, plan) and plan.content_hash == project.plan_hash
    return ProjectSummary.model_validate({**project.__dict__, "outdated": not current})


def read(db: Session, project: GeneratedProject) -> ProjectRead:
    db.refresh(project)
    plan = db.get_one(ExperimentPlan, project.plan_id)
    spec = ExperimentSpec.model_validate(plan.spec)
    dataset = db.get_one(Dataset, project.dataset_id)
    settings = get_settings()
    runs = select(ExperimentRun).where(ExperimentRun.project_id == project.id)
    return ProjectRead.model_validate(
        {
            **_summary(db, project, plan).model_dump(),
            "name": spec.name,
            "model": project.model,
            "files": project.files,
            "editable": codegen.WRITTEN,
            "choices": project.choices,
            "check": project.check_result,
            "repairs_left": project.repairs_left,
            "content_hash": projects.content_hash(project, dataset),
            "mentions_result": codegen.mentions_result(spec, project.files),
            "dataset": dataset,
            "limits": spec.limits,
            "max_limits": ResourceLimits(
                cpus=settings.sandbox_max_cpus,
                memory_mb=settings.sandbox_max_memory_mb,
                timeout_seconds=settings.sandbox_max_timeout_seconds,
            ),
            "runs": db.scalars(runs.order_by(ExperimentRun.created_at.desc())).all(),
        }
    )


@router.post("/plans/{plan_id}/generate-project", status_code=201)
def create_project(plan: FoundPlan, body: ProjectCreate, db: Db) -> ProjectRead:
    if not llm.provider().ready:
        raise HTTPException(503, "No Groq key is set. Add REPROVA_GROQ_API_KEY to .env and restart")
    return read(db, attempt(projects.create, db, plan, body.dataset_id))


@router.get("/plans/{plan_id}/projects")
def list_projects(plan: FoundPlan, db: Db) -> list[ProjectSummary]:
    query = select(GeneratedProject).where(GeneratedProject.plan_id == plan.id)
    found = db.scalars(query.order_by(GeneratedProject.created_at.desc())).all()
    return [_summary(db, project, plan) for project in found]


@router.get("/projects/{project_id}")
def get_project(project: FoundProject, db: Db) -> ProjectRead:
    return read(db, project)


@router.patch("/projects/{project_id}")
def edit_project(project: FoundProject, body: ProjectEdit, db: Db) -> ProjectRead:
    """Changed code is checked again, and needs a new approval to run."""
    attempt(projects.edit, db, project, body.content_hash, body.files)
    return read(db, project)


@router.post("/projects/{project_id}/retry")
def retry_project(project: FoundProject, db: Db) -> ProjectRead:
    attempt(projects.retry, db, project)
    return read(db, project)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project: FoundProject, db: Db) -> None:
    runs = service.runs_in(db, GeneratedProject.id == project.id)
    db.delete(project)
    db.commit()
    service.remove_files(runs)


@router.post("/projects/{project_id}/runs", status_code=201)
def approve_run(project: FoundProject, body: RunApproval, db: Db) -> RunSummary:
    run = attempt(projects.start_run, db, project, body.content_hash, body.limits)
    return RunSummary.model_validate(run)


@router.get("/runs/{run_id}")
def get_run(run: FoundRun, db: Db) -> RunRead:
    target = None
    if run.project_id is not None:
        spec = db.scalar(
            select(ExperimentPlan.spec)
            .join(GeneratedProject)
            .where(GeneratedProject.id == run.project_id)
        )
        target = {name: spec["target"][name] for name in ("metric", "unit", "reported_value")}

    def rows(table):
        return db.scalars(select(table).where(table.run_id == run.id).order_by(table.name)).all()

    return RunRead.model_validate(
        {
            **run.__dict__,
            "target": target,
            "metrics": rows(RunMetric),
            "artifacts": rows(RunArtifact),
        }
    )


@router.get("/runs/{run_id}/log")
def get_log(run: FoundRun, offset: int = 0) -> LogRead:
    """The log from a byte offset on, so that a page can follow a run."""
    try:
        with open(service.run_dir(run.id) / "log.txt", "rb") as file:
            file.seek(max(offset, 0))
            data = file.read(LOG_BLOCK)
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            text = decoder.decode(data)  # a character cut in half is left for the next call
            return LogRead(text=text, offset=file.tell() - len(decoder.getstate()[0]))
    except FileNotFoundError:
        return LogRead(text="", offset=0)


@router.post("/runs/{run_id}/cancel")
def cancel_run(run: FoundRun, db: Db) -> RunRead:
    service.request_cancel(db, run.id)
    db.refresh(run)
    return get_run(run, db)


@router.get("/runs/{run_id}/files/{name}", response_class=FileResponse)
def get_run_file(run: FoundRun, name: str, db: Db) -> FileResponse:
    query = select(RunArtifact).where(RunArtifact.run_id == run.id, RunArtifact.name == name)
    path = service.run_dir(run.id) / "artifacts" / name
    if db.scalar(query) is None or not path.is_file():
        raise HTTPException(404, "File not found")
    # Generated code chose the content, so a browser must save it and never display it.
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=name,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(run: FoundRun, db: Db) -> None:
    if run.status in (RunStatus.QUEUED, RunStatus.RUNNING):
        raise HTTPException(409, "Cancel the run first.")
    db.delete(run)
    db.commit()
    service.remove_files([run.id])
