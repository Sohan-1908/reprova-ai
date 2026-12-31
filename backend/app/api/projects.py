"""Generated code and its runs. Nothing here executes code: that is the worker's job."""

import codecs
import difflib
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import coder
from app.agents import service as agents
from app.api.access import SignedIn, find, may_use
from app.api.agents import NeedsAi
from app.api.plans import FoundPlan, attempt
from app.core.config import get_settings
from app.db.models import (
    Dataset,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Paper,
    RunArtifact,
    RunMetric,
    RunReport,
    RunStatus,
    Workspace,
)
from app.db.session import get_db
from app.experiments import checklist, projects, report, service
from app.planning.service import is_approved
from app.schemas.experiment import ExperimentSpec, ResourceLimits
from app.schemas.project import (
    ChangeApproval,
    ChangeRead,
    LogRead,
    ProjectCreate,
    ProjectEdit,
    ProjectRead,
    ProjectSummary,
    ResumeApproval,
    RunApproval,
    RunRead,
    RunSummary,
    UsagePoint,
)
from app.schemas.report import RecentRun, ReportRead

router = APIRouter(tags=["projects"])
Db = Annotated[Session, Depends(get_db)]
LOG_BLOCK = 256 * 1024


def find_project(project_id: uuid.UUID, user: SignedIn, db: Db) -> GeneratedProject:
    return find(db, user, GeneratedProject, project_id, "Code not found")


def find_run(run_id: uuid.UUID, user: SignedIn, db: Db) -> ExperimentRun:
    return find(db, user, ExperimentRun, run_id, "Run not found")


FoundProject = Annotated[GeneratedProject, Depends(find_project)]
FoundRun = Annotated[ExperimentRun, Depends(find_run)]


def _summary(db: Session, project: GeneratedProject, plan: ExperimentPlan) -> ProjectSummary:
    current = is_approved(db, plan) and plan.content_hash == project.plan_hash
    return ProjectSummary.model_validate({**project.__dict__, "outdated": not current})


def _change(db: Session, project: GeneratedProject) -> ChangeRead | None:
    if not project.change:
        return None
    stored, change = project.change, project.change["change"]
    diff = [
        line
        for name in coder.WRITTEN
        for line in difflib.unified_diff(
            stored["base"].get(name, "").splitlines(),
            project.files.get(name, "").splitlines(),
            f"{name} (earlier run)",
            f"{name} (this code)",
            lineterm="",
        )
    ]
    return ChangeRead(
        run_id=stored["run_id"] if db.get(ExperimentRun, uuid.UUID(stored["run_id"])) else None,
        measured=stored["measured"],
        kind=change["kind"],
        title=change["title"],
        because=change["because"],
        applied=stored["applied"],
        diff="\n".join(diff),
    )


def read(db: Session, project: GeneratedProject) -> ProjectRead:
    db.refresh(project)
    plan = db.get_one(ExperimentPlan, project.plan_id)
    spec = ExperimentSpec.model_validate(plan.spec)
    dataset = db.get_one(Dataset, project.dataset_id)
    settings = get_settings()
    runs = (
        select(ExperimentRun, RunReport.verdict)
        .outerjoin(RunReport)
        .where(ExperimentRun.project_id == project.id)
        .order_by(ExperimentRun.created_at.desc())
    )
    return ProjectRead.model_validate(
        {
            **_summary(db, project, plan).model_dump(),
            "name": spec.name,
            "paper_id": plan.paper_id,
            "model": project.model,
            "files": project.files,
            "editable": coder.WRITTEN,
            "choices": project.choices,
            "checklist": checklist.build(spec, project.files, project.step_links),
            "check": project.check_result,
            "repairs_left": project.repairs_left,
            "steps": project.steps,
            "change": _change(db, project),
            "content_hash": projects.content_hash(project, dataset),
            "mentions_result": coder.mentions_result(spec, project.files),
            "dataset": dataset,
            "limits": spec.limits,
            "max_limits": ResourceLimits(
                cpus=settings.sandbox_max_cpus,
                memory_mb=settings.sandbox_max_memory_mb,
                timeout_seconds=settings.sandbox_max_timeout_seconds,
            ),
            "runs": [{**run.__dict__, "verdict": verdict} for run, verdict in db.execute(runs)],
        }
    )


@router.post("/plans/{plan_id}/generate-project", status_code=201, dependencies=[NeedsAi])
def create_project(plan: FoundPlan, body: ProjectCreate, user: SignedIn, db: Db) -> ProjectRead:
    if not db.scalar(select(Dataset.id).where(Dataset.id == body.dataset_id, may_use(user))):
        raise HTTPException(404, "Dataset not found")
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


@router.get("/runs")
def list_recent_runs(user: SignedIn, db: Db) -> list[RecentRun]:
    query = (
        select(ExperimentRun, RunReport, Paper.title)
        .outerjoin(RunReport)
        .join(GeneratedProject, ExperimentRun.project_id == GeneratedProject.id)
        .join(ExperimentPlan)
        .join(Paper)
        .join(Workspace)
        .where(Workspace.owner_id == user.id)
        .order_by(ExperimentRun.created_at.desc())
        .limit(10)
    )
    return [
        RecentRun.model_validate(
            {
                **run.__dict__,
                "verdict": found and found.verdict,
                "comparison": found and found.content,
                "paper_title": title,
            }
        )
        for run, found, title in db.execute(query)
    ]


def _resumed(db: Session, stored: dict) -> dict:
    earlier = db.get(ExperimentRun, uuid.UUID(stored["run_id"]))
    return {"run_id": earlier and earlier.id, "seconds": stored["seconds"]}


@router.get("/runs/{run_id}")
def get_run(run: FoundRun, db: Db) -> RunRead:
    target = verdict = plan = None
    if run.project_id is not None:
        project = db.get_one(GeneratedProject, run.project_id)
        plan = db.get_one(ExperimentPlan, project.plan_id)
        spec = report.approved_plan(db, project).spec
        target = {name: spec["target"][name] for name in ("metric", "unit", "reported_value")}
        if run.status not in report.ACTIVE:
            verdict = report.ensure_report(db, run).verdict
            db.refresh(run)

    def rows(table):
        return db.scalars(select(table).where(table.run_id == run.id).order_by(table.name)).all()

    return RunRead.model_validate(
        {
            **run.__dict__,
            "target": target,
            "verdict": verdict,
            "plan_id": plan and plan.id,
            "paper_id": plan and plan.paper_id,
            "metrics": rows(RunMetric),
            # Opening a checkpoint runs code that it can contain, so it never leaves the server.
            "artifacts": [item for item in rows(RunArtifact) if item.name != service.CHECKPOINT],
            "resumed": run.resumed and _resumed(db, run.resumed),
            "resume_hash": projects.resumable(db, run),
        }
    )


def _improved_by(db: Session, run: ExperimentRun, stored: RunReport) -> uuid.UUID | None:
    change = (stored.explanation or {}).get("change")
    made = change and projects.made_from(db, run.id, change["content_hash"])
    return made.id if made else None


def _report(db: Session, run: ExperimentRun) -> ReportRead:
    if run.project_id is None:
        raise HTTPException(404, "This run does not belong to a paper")
    if run.status in report.ACTIVE:
        raise HTTPException(409, "The run has not finished yet")
    stored = report.ensure_report(db, run)
    return ReportRead(
        run_id=run.id,
        project_id=run.project_id,
        plan_id=db.get_one(GeneratedProject, run.project_id).plan_id,
        report=stored.content,
        explanation=stored.explanation,
        review=agents.latest_review(db, run.id),
        improved_by=_improved_by(db, run, stored),
        other_runs=report.other_runs(db, run),
    )


@router.get("/runs/{run_id}/report")
def get_report(run: FoundRun, db: Db) -> ReportRead:
    return _report(db, run)


@router.get("/runs/{run_id}/report.md", response_class=Response)
def export_report(run: FoundRun, db: Db) -> Response:
    found = _report(db, run)
    return Response(
        report.markdown(run.id, found.report, found.explanation, found.other_runs),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="reprova-report-{run.id}.md"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/runs/{run_id}/review", status_code=202, dependencies=[NeedsAi])
def review_run(run: FoundRun, db: Db) -> ReportRead:
    """Have the critic look into the difference. The verdict stays as it is."""
    if _report(db, run).report.measured_value is None:
        raise HTTPException(409, "There is no result to look into")
    agents.start_review(db, run)
    db.commit()
    return _report(db, run)


@router.post("/runs/{run_id}/change", status_code=201, dependencies=[NeedsAi])
def approve_change(run: FoundRun, body: ChangeApproval, db: Db) -> ProjectRead:
    """The user approves the critic's change: the coding agent makes it in a copy of the code."""
    _report(db, run)
    base = report.code_that_ran(run)
    return read(db, attempt(projects.improve, db, run, base, body.content_hash))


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


@router.get("/runs/{run_id}/usage")
def get_usage(run: FoundRun, after: Annotated[int, Query(ge=0)] = 0) -> list[UsagePoint]:
    """What the container used, measured every few seconds, without the first `after` points."""
    try:
        lines = service.usage_path(run.id).read_text("utf-8").split("\n")[after:-1]
    except FileNotFoundError:
        return []
    return [
        UsagePoint(seconds=seconds, cpus=cpus, memory_mb=memory)
        for seconds, cpus, memory in map(json.loads, lines)
    ]


@router.post("/runs/{run_id}/resume", status_code=201)
def resume_run(run: FoundRun, body: ResumeApproval, db: Db) -> RunSummary:
    """The user approves going on from the last checkpoint. It is a run of its own."""
    new = attempt(projects.resume_run, db, run, body.content_hash)
    return RunSummary.model_validate(new)


@router.post("/runs/{run_id}/cancel")
def cancel_run(run: FoundRun, db: Db) -> RunRead:
    service.request_cancel(db, run.id)
    db.refresh(run)
    return get_run(run, db)


@router.get("/runs/{run_id}/files/{name}", response_class=FileResponse)
def get_run_file(run: FoundRun, name: str, db: Db) -> FileResponse:
    query = select(RunArtifact).where(RunArtifact.run_id == run.id, RunArtifact.name == name)
    path = service.run_dir(run.id) / "artifacts" / name
    if name == service.CHECKPOINT or db.scalar(query) is None or not path.is_file():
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
