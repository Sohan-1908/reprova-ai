import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import planner
from app.agents.service import LISTED_PAPERS, forget_paper, title_of
from app.core.config import get_settings
from app.db.models import (
    ExperimentPlan,
    Paper,
    PaperChunk,
    PaperSection,
    PaperStatus,
    RelatedSearch,
    Workspace,
)
from app.db.session import get_db
from app.experiments.service import remove_files, runs_in
from app.ingestion import service
from app.ingestion.arxiv import parse_arxiv_id
from app.retrieval import related
from app.retrieval.search import CANDIDATES, search, spread
from app.schemas.paper import (
    ArxivRequest,
    FoundPassage,
    PaperContent,
    PaperEdit,
    PaperRead,
    RelatedRead,
    RelatedRequest,
)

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


@router.get("/workspaces/{workspace_id}/passages")
def search_passages(
    workspace: InWorkspace, q: Annotated[str, Query(min_length=2, max_length=300)], db: Db
) -> list[FoundPassage]:
    """The passages of all papers that fit the words best. No LLM takes part."""
    papers = db.scalars(
        select(Paper)
        .where(Paper.workspace_id == workspace.id, Paper.status == PaperStatus.READY)
        .order_by(Paper.created_at.desc())
        .limit(LISTED_PAPERS)
    ).all()
    titles = {paper.id: title_of(paper) for paper in papers}
    found = search(db, list(titles), q, CANDIDATES) if titles else []
    return [
        FoundPassage(
            paper_id=passage.paper_id,
            paper_title=titles[passage.paper_id],
            chunk_id=passage.chunk_id,
            page=passage.regions[0]["page"],
            section=passage.heading,
            text=passage.text,
        )
        for passage in spread(found, 8, each=3)
    ]


@router.get("/papers/{paper_id}", response_model=PaperRead)
def get_paper(paper: FoundPaper) -> Paper:
    return paper


@router.patch("/papers/{paper_id}", response_model=PaperRead)
def edit_paper(paper: FoundPaper, body: PaperEdit, db: Db) -> Paper:
    paper.tags = list({tag.casefold(): tag for tag in reversed(body.tags)}.values())[::-1]
    db.commit()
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


@router.get("/papers/{paper_id}/related")
def get_related(paper: FoundPaper, db: Db) -> RelatedRead:
    """The latest search for related papers. Nothing is sent to arXiv before the user asks."""
    search = db.get(RelatedSearch, paper.id)
    if search is None:
        words = related.suggest_words(paper)
        return RelatedRead(words=words, status=None, error=None, found=[])
    here = related.in_library(db, paper.workspace_id)
    return RelatedRead(
        words=search.words,
        status=search.status,
        error=search.error,
        found=[item | {"paper_id": here.get(item["arxiv_id"])} for item in search.found],
    )


@router.post("/papers/{paper_id}/related", status_code=202)
def find_related(paper: FoundPaper, body: RelatedRequest, db: Db) -> RelatedRead:
    """Searches arXiv for these words, in the worker."""
    if paper.status is not PaperStatus.READY:
        raise HTTPException(409, "This paper is still being processed")
    if not related.words(body.words):
        raise HTTPException(422, "Enter a few words in Latin letters")
    related.start(db, paper, body.words)
    db.commit()
    return get_related(paper, db)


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
    forget_paper(db, paper)
    service.delete_paper(db, paper)
    remove_files(runs)
    planner.forget(plans)


@router.delete("/papers/{paper_id}", status_code=204)
def delete_paper(paper: FoundPaper, db: Db) -> None:
    remove_paper(db, paper)
