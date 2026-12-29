import pytest
from alembic import command
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import ChunkType, Paper, PaperChunk, PaperSource, Workspace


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
