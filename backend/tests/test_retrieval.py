import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import ChunkType, Paper, PaperChunk, PaperSource, Workspace
from app.retrieval import models
from app.retrieval.search import Mode, bm25, fuse, index_texts, search, words

TEXTS = [
    "Cats sleep for most of the day.",
    "The optimizer used a learning rate of 0.25 for five epochs.",
    "We thank our colleagues for their comments.",
]


def add_paper(db, texts):
    workspace = Workspace(name="w")
    db.add(workspace)
    db.flush()
    paper = Paper(workspace_id=workspace.id, source=PaperSource.UPLOAD)
    db.add(paper)
    db.flush()
    for position, (text, vector) in enumerate(
        zip(texts, models.embed_passages(texts), strict=True)
    ):
        db.add(
            PaperChunk(
                paper_id=paper.id,
                position=position,
                content_type=ChunkType.PARAGRAPH,
                text=text,
                page_start=position + 1,
                page_end=position + 1,
                regions=[{"page": position + 1, "start": 0}],
                embedding=vector,
            )
        )
    db.commit()
    return paper.id


def test_words_keep_numbers_whole():
    assert words("fastText, h = 10: 92.5%") == ["fasttext", "h", "10", "92.5"]


def test_bm25_prefers_rare_words_and_ignores_absent_ones():
    scores = bm25("learning rate for llamas", TEXTS)
    assert scores[1] > scores[2] > 0  # "for" alone counts for little
    assert bm25("zebra", TEXTS) == [0, 0, 0]
    assert bm25("anything", []) == []


def test_fusion_rewards_agreement():
    assert fuse([[1, 2, 3], [2, 4]])[0] == 2
    assert fuse([[], [7]]) == [7]


def test_heading_is_indexed():
    assert index_texts([("3 Setup", "Text"), (None, "Text")]) == ["3 Setup\nText", "Text"]


@pytest.mark.parametrize("mode", list(Mode))
def test_every_mode_finds_the_passage_in_the_right_paper(sessions, mode):
    with sessions() as db:
        paper_id = add_paper(db, TEXTS)
        add_paper(db, ["The learning rate was 0.99 in this other paper."])
        found = search(db, paper_id, "Which learning rate was used?", 2, mode)
        assert found[0].text == TEXTS[1]
        assert found[0].regions == [{"page": 2, "start": 0}]
        assert len(found) <= 2
        own = set(db.scalars(select(PaperChunk.id).where(PaperChunk.paper_id == paper_id)))
        assert {p.chunk_id for p in found} <= own


def test_paper_without_passages(sessions):
    with sessions() as db:
        assert search(db, uuid.uuid4(), "anything", 3) == []


@pytest.mark.real_models
def test_real_models_match_meaning():
    models.download()
    question = "How fast did it learn?"
    vectors = models.embed_passages(TEXTS)
    assert vectors[0].shape == (384,)
    similarity = [vector @ models.embed_query("feline rest") for vector in vectors]
    assert similarity[0] == max(similarity)
    scores = models.rerank(question, TEXTS)
    assert scores[1] == max(scores)
    # A batch pads short texts, which must not change their vectors.
    alone = models.embed_passages([TEXTS[0]])[0]
    assert abs(alone - vectors[0]).max() < 1e-4
    assert (get_settings().models_dir / "BAAI--bge-small-en-v1.5").is_dir()
