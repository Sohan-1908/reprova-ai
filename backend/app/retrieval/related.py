"""Finds papers on arXiv that are close to one in the library. No LLM takes part.

arXiv gets a few words, which the user can see and change before anything is sent. What it finds,
and the papers with an arXiv ID that the paper cites, are ordered here, by how close their
abstracts are to the abstract of the paper.
"""

import logging
import re
import time
import uuid
from collections import Counter
from collections.abc import Collection
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import (
    Job,
    JobStatus,
    Paper,
    PaperChunk,
    PaperStatus,
    RelatedSearch,
    SearchStatus,
)
from app.db.session import get_sessionmaker
from app.ingestion import arxiv
from app.jobs import queue
from app.retrieval import models
from app.retrieval.search import words

log = logging.getLogger("reprova.related")

KEPT = 12
MAX_WORDS = 6
ENOUGH = 8  # with fewer, the search is repeated with one word less
MAX_CITED = 40
COMMON = set(
    "a an the of for and or to in on with by from via using use towards toward is are be we our "
    "this that these all you need it its as at into over under without not can do does how what "
    "why method methods approach approaches model models new novel paper study learning deep "
    "neural network networks based".split()
)
CITED = re.compile(r"(?:arxiv\s*:\s*|abs/)\s*(\d{4}\.\d{4,5})(?!\d)", re.IGNORECASE)


def suggest_words(paper: Paper) -> str:
    """Words of the title that the abstract repeats, the most frequent first."""
    title = [w for w in dict.fromkeys(words(paper.title or "")) if len(w) > 2 and w not in COMMON]
    counts = Counter(words(paper.abstract or ""))
    repeated = [word for word in title if counts[word]]
    chosen = repeated if len(repeated) >= 2 else title
    return " ".join(sorted(chosen, key=lambda word: -counts[word])[:4])


def start(db: Session, paper: Paper, text: str) -> RelatedSearch:
    """Queue a search with these words, in place of an earlier one. The caller commits."""
    db.refresh(paper, with_for_update=True)
    found = db.get(RelatedSearch, paper.id)
    if found and found.status is SearchStatus.WORKING:
        return found
    if found is None:
        found = RelatedSearch(paper_id=paper.id, found=[])
        db.add(found)
    found.words = " ".join(dict.fromkeys(words(text)[:MAX_WORDS]))
    found.status, found.error = SearchStatus.WORKING, None
    found.job_id = queue.enqueue(db, "find_related", {"paper_id": str(paper.id)}).id
    return found


def find_related(payload: dict[str, Any]) -> None:
    """Job handler. Safe to repeat: it replaces the result of an earlier attempt."""
    paper_id = uuid.UUID(payload["paper_id"])
    with get_sessionmaker()() as db:
        search = db.get(RelatedSearch, paper_id)
        if search is None or search.status is not SearchStatus.WORKING:
            return
        asked = search.words.split()
        paper = db.get_one(Paper, paper_id)
        itself = {arxiv.unversioned(paper.source_url or "")}
        about = f"{paper.title or ''}\n{paper.abstract or ''}"
        texts = db.scalars(select(PaperChunk.text).where(PaperChunk.paper_id == paper_id))
        cited = list(dict.fromkeys(id for text in texts for id in CITED.findall(text)))
    try:
        values = {"status": SearchStatus.DONE, "found": _find(asked, about, cited, itself)}
    except arxiv.ArxivError as exc:
        values = {"status": SearchStatus.FAILED, "error": str(exc)}
    _update(RelatedSearch.paper_id == paper_id, **values)


def _find(
    asked: list[str], about: str, cited: list[str], itself: Collection[str]
) -> list[dict[str, Any]]:
    found: dict[str, arxiv.ArxivPaper] = {}
    with httpx.Client(timeout=arxiv.SEARCH_TIMEOUT) as client:
        while asked:
            for item in arxiv.search(client, asked):
                found.setdefault(arxiv.unversioned(item.versioned_id), item)
            time.sleep(arxiv.PAUSE_SECONDS)
            if len(found) >= ENOUGH or len(asked) <= 2:
                break
            asked = asked[:-1]
        if cited:
            for item in arxiv.look_up(client, cited[:MAX_CITED]):
                found.setdefault(arxiv.unversioned(item.versioned_id), item)
    own_title = words(about.split("\n")[0])  # an uploaded copy does not know its ID on arXiv
    others = [
        (id, item)
        for id, item in found.items()
        if id not in itself and words(item.title) != own_title
    ]
    vectors = models.embed_passages([about, *(f"{p.title}\n{p.abstract}" for _, p in others)])
    ranked = sorted(
        zip(others, vectors[1:], strict=True), key=lambda pair: -float(vectors[0] @ pair[1])
    )
    return [
        {
            "arxiv_id": id,
            "title": item.title,
            "authors": item.authors,
            "abstract": item.abstract,
            "year": item.year,
            "cited": id in cited,
        }
        for (id, item), _ in ranked[:KEPT]
    ]


def in_library(db: Session, workspace_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """The papers of a workspace that came from arXiv, by their ID there."""
    papers = select(Paper.source_url, Paper.id).where(
        Paper.workspace_id == workspace_id,
        Paper.source_url.is_not(None),
        Paper.status != PaperStatus.FAILED,
    )
    return {arxiv.unversioned(url): id for url, id in db.execute(papers)}


def _update(which: Any, **values: Any) -> None:
    with get_sessionmaker()() as db:
        db.execute(
            update(RelatedSearch)
            .where(which, RelatedSearch.status == SearchStatus.WORKING)
            .values(**values)
        )
        db.commit()


def fail_lost_searches() -> None:
    """Close searches whose job kept dying with its worker."""
    lost = select(Job.id).where(Job.status == JobStatus.FAILED)
    error = "The search stopped unexpectedly. Try again."
    _update(RelatedSearch.job_id.in_(lost), status=SearchStatus.FAILED, error=error)
