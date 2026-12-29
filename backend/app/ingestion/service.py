"""Adds papers to a workspace and processes them in the worker."""

import hashlib
import logging
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT, get_settings
from app.db.models import (
    Job,
    JobStatus,
    Paper,
    PaperChunk,
    PaperSection,
    PaperSource,
    PaperStatus,
)
from app.db.session import get_sessionmaker
from app.ingestion import arxiv
from app.ingestion.pdf import ParsedPaper
from app.jobs import queue
from app.retrieval import models, search

log = logging.getLogger("reprova.ingestion")

ACTIVE = [
    PaperStatus.PENDING,
    PaperStatus.DOWNLOADING,
    PaperStatus.PARSING,
    PaperStatus.INDEXING,
]


class IngestionError(Exception):
    """Processing failed. The message is shown to the user."""


def paper_dir(paper_id: uuid.UUID) -> Path:
    return get_settings().storage_dir / "papers" / str(paper_id)


def pdf_path(paper_id: uuid.UUID) -> Path:
    return paper_dir(paper_id) / "paper.pdf"


def looks_like_pdf(content: bytes) -> bool:
    return b"%PDF-" in content[:1024]


def queue_ingestion(db: Session, paper: Paper) -> None:
    # Safe to repeat after a crash: ingestion replaces whatever an earlier attempt stored.
    paper.job_id = queue.enqueue(db, "ingest_paper", {"paper_id": str(paper.id)}).id
    paper.status = PaperStatus.PENDING
    paper.error = None


def add_upload(
    db: Session, workspace_id: uuid.UUID, content: bytes, file_name: str | None
) -> tuple[Paper, bool]:
    """Returns the paper and whether it is new. Commits."""
    content_hash = hashlib.sha256(content).hexdigest()
    same = select(Paper).where(
        Paper.workspace_id == workspace_id, Paper.content_hash == content_hash
    )
    if existing := db.scalar(same):
        return existing, False

    paper = Paper(
        id=uuid.uuid4(),
        workspace_id=workspace_id,
        source=PaperSource.UPLOAD,
        file_name=file_name,
        content_hash=content_hash,
    )
    paper_dir(paper.id).mkdir(parents=True)
    pdf_path(paper.id).write_bytes(content)
    db.add(paper)
    try:
        db.flush()
        queue_ingestion(db, paper)
        db.commit()
    except IntegrityError:  # the same file was uploaded twice at once
        db.rollback()
        shutil.rmtree(paper_dir(paper.id), ignore_errors=True)
        if existing := db.scalar(same):
            return existing, False
        raise
    return paper, True


def add_arxiv(db: Session, workspace_id: uuid.UUID, arxiv_id: str) -> tuple[Paper, bool]:
    """Returns the paper and whether it is new. Commits."""
    url = arxiv.abstract_url(arxiv_id)
    existing = db.scalar(
        select(Paper)
        .where(
            Paper.workspace_id == workspace_id,
            or_(Paper.source_url == url, Paper.source_url.startswith(f"{url}v", autoescape=True)),
        )
        .limit(1)
    )
    if existing:
        return existing, False
    paper = Paper(workspace_id=workspace_id, source=PaperSource.ARXIV, source_url=url)
    db.add(paper)
    db.flush()
    queue_ingestion(db, paper)
    db.commit()
    return paper, True


def delete_paper(db: Session, paper: Paper) -> None:
    db.delete(paper)
    db.commit()
    shutil.rmtree(paper_dir(paper.id), ignore_errors=True)


def ingest_paper(payload: dict[str, Any]) -> None:
    """Job handler. Failures are recorded on the paper, where the user can retry them."""
    paper_id = uuid.UUID(payload["paper_id"])
    try:
        _ingest(paper_id)
    except (IngestionError, arxiv.ArxivError) as exc:
        _set(paper_id, status=PaperStatus.FAILED, error=str(exc))
    except Exception:
        log.exception("could not process paper %s", paper_id)
        _set(paper_id, status=PaperStatus.FAILED, error="Unexpected error. See the worker log.")

    with get_sessionmaker()() as db:
        if db.get(Paper, paper_id) is None:  # deleted while it was being processed
            shutil.rmtree(paper_dir(paper_id), ignore_errors=True)


def _set(paper_id: uuid.UUID, **values: Any) -> None:
    with get_sessionmaker()() as db:
        db.execute(update(Paper).where(Paper.id == paper_id).values(**values))
        db.commit()


def _ingest(paper_id: uuid.UUID) -> None:
    with get_sessionmaker()() as db:
        paper = db.get(Paper, paper_id)
    if paper is None:
        return
    if paper.source is PaperSource.ARXIV and paper.content_hash is None:
        _download(paper)
    _set(paper_id, status=PaperStatus.PARSING)
    parsed = parse_in_subprocess(pdf_path(paper_id))
    _set(paper_id, status=PaperStatus.INDEXING)
    _store(paper, parsed, _embed(parsed))


def _download(paper: Paper) -> None:
    _set(paper.id, status=PaperStatus.DOWNLOADING)
    arxiv_id = arxiv.parse_arxiv_id(paper.source_url or "")
    if arxiv_id is None:
        raise IngestionError("The arXiv link is not valid.")
    target = pdf_path(paper.id)
    target.parent.mkdir(parents=True, exist_ok=True)
    found = arxiv.fetch(arxiv_id, target, get_settings().max_pdf_mb * 1024 * 1024)
    content = target.read_bytes()
    if not looks_like_pdf(content):
        raise IngestionError("arXiv did not return a PDF for this paper.")
    try:
        _set(
            paper.id,
            content_hash=hashlib.sha256(content).hexdigest(),
            source_url=arxiv.abstract_url(found.versioned_id),
            title=found.title,
            authors=found.authors,
            abstract=found.abstract,
            year=found.year,
        )
    except IntegrityError as exc:
        raise IngestionError("This paper is already in the workspace.") from exc


def parse_in_subprocess(path: Path) -> ParsedPaper:
    try:
        result = subprocess.run(
            [sys.executable, "-m", "app.ingestion.pdf", str(path.resolve())],
            cwd=REPO_ROOT / "backend",
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=get_settings().pdf_parse_timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise IngestionError("Reading this PDF took too long.") from exc
    if result.returncode == 3:
        raise IngestionError(result.stderr.strip().splitlines()[-1])
    if result.returncode != 0:
        log.error("PDF parser failed (%s): %s", result.returncode, result.stderr[-2000:])
        raise IngestionError("This PDF could not be processed.")
    return ParsedPaper.model_validate_json(result.stdout)


def _embed(parsed: ParsedPaper) -> list[Any]:
    try:
        models.download()
    except OSError as exc:
        log.exception("could not download the search models")
        raise IngestionError("The search models could not be downloaded. Try again later.") from exc
    headings = [s.heading for s in parsed.sections]
    passages = [(None if c.section is None else headings[c.section], c.text) for c in parsed.chunks]
    return models.embed_passages(search.index_texts(passages))


def _store(paper: Paper, parsed: ParsedPaper, embeddings: list[Any]) -> None:
    with get_sessionmaker()() as db:
        current = db.get(Paper, paper.id, with_for_update=True)
        if current is None:
            return
        db.execute(delete(PaperChunk).where(PaperChunk.paper_id == paper.id))
        db.execute(delete(PaperSection).where(PaperSection.paper_id == paper.id))

        section_ids = [uuid.uuid4() for _ in parsed.sections]
        db.add_all(
            PaperSection(
                id=section_ids[position],
                paper_id=paper.id,
                parent_id=None if section.parent is None else section_ids[section.parent],
                position=position,
                heading=section.heading,
                page_start=section.page_start,
                page_end=section.page_end,
            )
            for position, section in enumerate(parsed.sections)
        )
        db.flush()
        for position, (chunk, vector) in enumerate(zip(parsed.chunks, embeddings, strict=True)):
            pages = [region.page for region in chunk.regions]
            db.add(
                PaperChunk(
                    paper_id=paper.id,
                    section_id=None if chunk.section is None else section_ids[chunk.section],
                    position=position,
                    content_type=chunk.content_type,
                    text=chunk.text,
                    page_start=min(pages),
                    page_end=max(pages),
                    regions=[region.model_dump() for region in chunk.regions],
                    embedding=vector,
                )
            )
        # arXiv's own metadata is more reliable than text read from the page.
        current.title = current.title or parsed.title
        current.abstract = current.abstract or parsed.abstract
        current.page_count = parsed.page_count
        current.extraction_warnings = parsed.warnings
        current.status = PaperStatus.READY
        db.commit()


def fail_lost_papers() -> None:
    """Close papers whose job kept dying with its worker."""
    with get_sessionmaker()() as db:
        db.execute(
            update(Paper)
            .where(
                Paper.status.in_(ACTIVE),
                Paper.job_id.in_(select(Job.id).where(Job.status == JobStatus.FAILED)),
            )
            .values(status=PaperStatus.FAILED, error="Processing stopped unexpectedly.")
        )
        db.commit()
