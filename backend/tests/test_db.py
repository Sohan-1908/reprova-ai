import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.models import (
    ChunkType,
    Job,
    Paper,
    PaperChunk,
    PaperSource,
    PaperStatus,
    Workspace,
)


def add_paper(db, workspace, content_hash="a" * 64):
    paper = Paper(
        workspace_id=workspace.id,
        source=PaperSource.UPLOAD,
        content_hash=content_hash,
    )
    db.add(paper)
    db.flush()
    return paper


def test_migrations_match_the_models(database, alembic_config):
    command.check(alembic_config)


def test_papers_from_before_chat_are_processed_again(sessions, alembic_config):
    with sessions() as db:
        workspace = Workspace(name="w")
        db.add(workspace)
        db.flush()
        ready = add_paper(db, workspace)
        ready.status = PaperStatus.READY
        failed = add_paper(db, workspace, "b" * 64)
        failed.status = PaperStatus.FAILED
        db.commit()
    command.downgrade(alembic_config, "0003")
    command.upgrade(alembic_config, "head")
    with sessions() as db:
        [job] = db.scalars(select(Job))
        assert (job.kind, job.payload) == ("ingest_paper", {"paper_id": str(ready.id)})
        found = db.execute(text("SELECT id, status, job_id FROM papers")).all()
        assert set(found) == {(ready.id, "pending", job.id), (failed.id, "failed", None)}


def test_vector_search_orders_by_distance(sessions):
    with sessions() as db:
        workspace = Workspace(name="w")
        db.add(workspace)
        db.flush()
        paper = add_paper(db, workspace)
        for position, value in enumerate([1.0, 0.0]):
            db.add(
                PaperChunk(
                    paper_id=paper.id,
                    position=position,
                    content_type=ChunkType.PARAGRAPH,
                    text=f"chunk {position}",
                    page_start=1,
                    page_end=1,
                    regions=[],
                    embedding=[value, 1.0] + [0.0] * 382,
                )
            )
        db.commit()
        query = [0.0, 1.0] + [0.0] * 382
        nearest = db.scalars(
            select(PaperChunk.text).order_by(PaperChunk.embedding.cosine_distance(query))
        ).all()
    assert nearest == ["chunk 1", "chunk 0"]


def test_same_file_twice_in_a_workspace_is_rejected(sessions):
    with sessions() as db:
        workspace = Workspace(name="w")
        db.add(workspace)
        db.flush()
        add_paper(db, workspace)
        with pytest.raises(IntegrityError):
            add_paper(db, workspace)
