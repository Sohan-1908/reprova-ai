import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import ExperimentPlan, Paper, PaperChunk, PaperSection, PaperStatus, Workspace
from app.db.session import get_db
from app.experiments.service import remove_files, runs_in
from app.ingestion import service
from app.ingestion.arxiv import parse_arxiv_id
from app.planning import workflow
from app.schemas.paper import ArxivRequest, PaperContent, PaperRead

router = APIRouter(tags=["papers"])
Db = Annotated[Session, Depends(get_db)]


def find_workspace(workspace_id: uuid.UUID, db: Db) -> Workspace:
    workspace = db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(404, "Workspace not found")
    return workspace


def find_paper(paper_id: uuid.UUID, db: Db) -> Paper:
    paper = db.get(Paper, paper_id)
    if paper is None:
        raise HTTPException(404, "Paper not found")
    return paper


InWorkspace = Annotated[Workspace, Depends(find_workspace)]
FoundPaper = Annotated[Paper, Depends(find_paper)]


@router.post("/workspaces/{workspace_id}/papers", status_code=201, response_model=PaperRead)
def upload_paper(workspace: InWorkspace, file: UploadFile, response: Response, db: Db) -> Paper:
    """Returns 200 with the existing paper if this file is already in the workspace."""
    limit = get_settings().max_pdf_mb
    content = file.file.read(limit * 1024 * 1024 + 1)
    if len(content) > limit * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {limit} MB")
    if not service.looks_like_pdf(content):
        raise HTTPException(415, "This file is not a PDF")
    paper, created = service.add_upload(db, workspace.id, content, file.filename)
    if not created:
        response.status_code = status.HTTP_200_OK
    return paper


@router.post(
    "/workspaces/{workspace_id}/papers/from-arxiv", status_code=201, response_model=PaperRead
)
def add_arxiv_paper(workspace: InWorkspace, body: ArxivRequest, response: Response, db: Db):
    """Returns 200 with the existing paper if this link is already in the workspace."""
    arxiv_id = parse_arxiv_id(body.url)
    if arxiv_id is None:
        raise HTTPException(422, "Enter an arXiv link or ID, such as 1607.01759")
    paper, created = service.add_arxiv(db, workspace.id, arxiv_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return paper


@router.get("/workspaces/{workspace_id}/papers", response_model=list[PaperRead])
def list_papers(workspace: InWorkspace, db: Db) -> Sequence[Paper]:
    query = select(Paper).where(Paper.workspace_id == workspace.id)
    return db.scalars(query.order_by(Paper.created_at.desc())).all()


@router.get("/papers/{paper_id}", response_model=PaperRead)
def get_paper(paper: FoundPaper) -> Paper:
    return paper


@router.get("/papers/{paper_id}/content")
def get_content(paper: FoundPaper, db: Db) -> PaperContent:
    sections = select(PaperSection).where(PaperSection.paper_id == paper.id)
    chunks = select(PaperChunk).where(PaperChunk.paper_id == paper.id)
    return PaperContent.model_validate(
        {
            "sections": db.scalars(sections.order_by(PaperSection.position)).all(),
            "chunks": db.scalars(chunks.order_by(PaperChunk.position)).all(),
        }
    )


@router.get("/papers/{paper_id}/file", response_class=FileResponse)
def get_file(paper: FoundPaper) -> FileResponse:
    path = service.pdf_path(paper.id)
    if paper.content_hash is None or not path.is_file():
        raise HTTPException(404, "The PDF is not available")
    return FileResponse(
        path, media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff"}
    )


@router.post("/papers/{paper_id}/retry", response_model=PaperRead)
def retry_paper(paper: FoundPaper, db: Db) -> Paper:
    db.refresh(paper, with_for_update=True)
    if paper.status is not PaperStatus.FAILED:
        raise HTTPException(409, "Only a failed paper can be retried")
    service.queue_ingestion(db, paper)
    db.commit()
    return paper


def remove_paper(db: Session, paper: Paper) -> None:
    """Delete a paper with its plans, code, runs, files and saved workflow steps."""
    plans = db.scalars(select(ExperimentPlan.id).where(ExperimentPlan.paper_id == paper.id)).all()
    runs = runs_in(db, ExperimentPlan.paper_id == paper.id)
    service.delete_paper(db, paper)
    remove_files(runs)
    workflow.forget(plans)


@router.delete("/papers/{paper_id}", status_code=204)
def delete_paper(paper: FoundPaper, db: Db) -> None:
    remove_paper(db, paper)
