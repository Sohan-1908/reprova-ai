"""Shows passages to a model, and checks that what it quotes really comes from them."""

import re
import unicodedata
import uuid
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field

from app.retrieval.search import Passage

MIN_CHARS = 8  # shorter quotes, such as a lone number, would match by accident


class Quote(BaseModel):
    passage: int = Field(description="Number of the passage")
    text: str = Field(description="Words copied exactly from that passage")


class Citation(BaseModel):
    chunk_id: uuid.UUID
    page: int
    section: str | None
    quote: str
    paper_id: uuid.UUID | None = None  # missing in answers from before Milestone 8


class CheckedStatement(BaseModel):
    text: str
    citations: list[Citation]


def format_passages(
    passages: Sequence[Passage],
    numbers: Sequence[int] | None = None,
    papers: Sequence[uuid.UUID] = (),
) -> str:
    """`papers` gives the order in which papers are numbered, if there are several."""
    blocks = []
    for number, passage in zip(numbers or range(1, len(passages) + 1), passages, strict=True):
        heading = (passage.heading or "").replace('"', "")
        # A passage cannot close its own tag. Spacing is ignored when quotes are checked.
        text = passage.text.replace("</passage", "< /passage")
        paper = f' paper="{papers.index(passage.paper_id) + 1}"' if papers else ""
        blocks.append(f'<passage number="{number}"{paper} section="{heading}">\n{text}\n</passage>')
    return "\n\n".join(blocks)


def cite(quotes: Sequence[Quote], passages: Sequence[Passage]) -> list[Citation]:
    """The quotes that are really in the passage they name."""
    citations = []
    for quote in quotes:
        if not 1 <= quote.passage <= len(passages):
            continue
        passage = passages[quote.passage - 1]
        if page := page_of(passage.text, passage.regions, quote.text):
            citations.append(
                Citation(
                    chunk_id=passage.chunk_id,
                    page=page,
                    section=passage.heading,
                    quote=quote.text,
                    paper_id=passage.paper_id,
                )
            )
    return citations


def fold(text: str) -> str:
    """Drop differences that do not change what was said: case, spacing and character variants."""
    text = re.sub("(?<=[0-9])(?=[\u2070\u00b9\u00b2\u00b3\u2074-\u207b])", "^", text)  # 10⁴ is 10^4
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)
    text = re.sub("[\u2018\u2019\u02bc]", "'", text)
    text = re.sub("[\u201c\u201d]", '"', text)
    text = re.sub(r"[\s|\u00ad]", "", text)
    # A word broken over two lines may have kept or lost its hyphen in the PDF.
    return re.sub(r"(?<=[^\W\d_])-(?=[^\W\d_])", "", text)


def locate(passage: str, quote: str) -> int | None:
    """Where the quote starts in the folded passage, or None if it is not there.

    Every part of the quote, split at "...", has to be in the passage in that order.
    """
    source = fold(passage)
    parts = [part for part in (fold(p) for p in re.split(r"\.{3}|\u2026", quote)) if part]
    if sum(map(len, parts)) < MIN_CHARS:
        return None
    start, position = None, 0
    for part in parts:
        found = source.find(part, position)
        if found < 0:
            return None
        start = found if start is None else start
        position = found + len(part)
    return start


def contains(passage: str, quote: str) -> bool:
    return locate(passage, quote) is not None


def page_of(passage: str, regions: Sequence[dict[str, Any]], quote: str) -> int | None:
    """The page a quote starts on, or None if it is not in the passage."""
    start = locate(passage, quote)
    if start is None:
        return None
    before = [r["page"] for r in regions if len(fold(passage[: r["start"]])) <= start]
    return before[-1]
