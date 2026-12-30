"""Finds the passages of one or more papers that are most relevant to a question."""

import math
import re
import uuid
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.db.models import PaperChunk, PaperSection
from app.retrieval import models

CANDIDATES = 20  # taken from each ranking, and given to the reranker
RRF_K = 60  # usual constant for reciprocal rank fusion


class Mode(StrEnum):
    DENSE = "dense"
    KEYWORD = "keyword"
    HYBRID = "hybrid"
    RERANKED = "reranked"


@dataclass(frozen=True)
class Passage:
    chunk_id: uuid.UUID
    heading: str | None
    text: str
    regions: list[dict[str, Any]]
    paper_id: uuid.UUID | None = None


def index_texts(passages: Sequence[tuple[str | None, str]]) -> list[str]:
    """What the models read for each (heading, text). The heading says what the text is about."""
    return [f"{heading}\n{text}" if heading else text for heading, text in passages]


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+|\d+(?:\.\d+)*", text.lower())


def bm25(query: str, texts: Sequence[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    documents = [Counter(words(text)) for text in texts]
    lengths = [document.total() for document in documents]
    average = sum(lengths) / max(len(lengths), 1) or 1
    scores = [0.0] * len(texts)
    for word in set(words(query)):
        containing = sum(word in document for document in documents)
        rarity = math.log(1 + (len(texts) - containing + 0.5) / (containing + 0.5))
        for i, document in enumerate(documents):
            count = document[word]
            scores[i] += (
                rarity * count * (k1 + 1) / (count + k1 * (1 - b + b * lengths[i] / average))
            )
    return scores


def fuse(rankings: Sequence[Sequence[int]]) -> list[int]:
    """Reciprocal rank fusion: items that several rankings place high come first."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0) + 1 / (RRF_K + rank)
    return sorted(scores, key=lambda item: -scores[item])


def _passages() -> Select:
    return (
        select(
            PaperChunk.id,
            PaperSection.heading,
            PaperChunk.text,
            PaperChunk.regions,
            PaperChunk.paper_id,
        )
        .outerjoin(PaperSection, PaperChunk.section_id == PaperSection.id)
        .order_by(PaperChunk.paper_id, PaperChunk.position)
    )


def load(db: Session, chunk_ids: Sequence[uuid.UUID]) -> list[Passage]:
    """Passages by ID, in the order of the paper."""
    return [Passage(*row) for row in db.execute(_passages().where(PaperChunk.id.in_(chunk_ids)))]


def search(
    db: Session,
    papers: uuid.UUID | Collection[uuid.UUID],
    query: str,
    limit: int,
    mode: Mode = Mode.RERANKED,
) -> list[Passage]:
    """The best passages of the paper, or of all these papers, most relevant first."""
    wanted = PaperChunk.paper_id.in_([papers] if isinstance(papers, uuid.UUID | str) else papers)
    rows = db.execute(_passages().where(wanted))
    passages = [Passage(*row) for row in rows]
    position = {passage.chunk_id: i for i, passage in enumerate(passages)}
    texts = index_texts([(p.heading, p.text) for p in passages])

    rankings = []
    if mode is not Mode.KEYWORD:
        distance = PaperChunk.embedding.cosine_distance(models.embed_query(query))
        nearest = (
            select(PaperChunk.id)
            .where(wanted, PaperChunk.embedding.is_not(None))
            .order_by(distance)
            .limit(CANDIDATES)
        )
        rankings.append([position[chunk_id] for chunk_id in db.scalars(nearest)])
    if mode is not Mode.DENSE:
        scores = bm25(query, texts)
        matching = sorted((i for i, s in enumerate(scores) if s > 0), key=lambda i: -scores[i])
        rankings.append(matching[:CANDIDATES])

    ranked = fuse(rankings)
    if mode is Mode.RERANKED:
        ranked = ranked[:CANDIDATES]
        relevance = models.rerank(query, [texts[i] for i in ranked])
        order = sorted(range(len(ranked)), key=lambda i: -relevance[i])
        ranked = [ranked[i] for i in order]
    return [passages[i] for i in ranked[:limit]]


def spread(ranked: Sequence[Passage], limit: int, each: int = 2) -> list[Passage]:
    """The best passages, with at most `each` from one paper while other papers have some."""
    counts: Counter[uuid.UUID | None] = Counter()
    first, rest = [], []
    for passage in ranked:
        counts[passage.paper_id] += 1
        (first if counts[passage.paper_id] <= each else rest).append(passage)
    return [*first, *rest][:limit]
