"""Finds what the paper says about a few numeric settings, wherever it says it. No AI is used.

An AI that reads a paper picks one value, and a quote only proves that the value is printed
somewhere. Papers often print several: one for each dataset, or one table for each method. So the
plan page shows the other places, and the user decides which one belongs to the result. This does
not know which value is right, and it only knows the usual ways of writing these settings.
"""

import math
import re
import uuid
from collections.abc import Iterator, Mapping

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChunkType, PaperChunk
from app.planning.numbers import NUMBER, WORDS, numbers_in
from app.retrieval.quotes import fold, page_of
from app.schemas.experiment import ExperimentSpec

QUOTE = 90  # characters kept on each side of a value in running text

_N = re.sub(r"\?P<\w+>", "?:", NUMBER.pattern)
_LIST = rf"(?P<values>(?:{_N})(?:\s*(?:,\s*and|,\s*or|,|and|or|/)\s*(?:{_N}))*)"
# Between the name and its value: no other sentence or number.
_GAP = r"(?P<gap>[^.;,\d\n]{1,45}?|\s)"
_WORD = "|".join(WORDS)

SETTINGS = {
    "training.learning_rate": (
        [rf"\blearning[- ]rates?{_GAP}{_LIST}"],
        r"(?:initial |base )?learning rate|lr",
    ),
    "training.batch_size": (
        [rf"\b(?:mini-?)?batch[- ]?sizes?{_GAP}{_LIST}(?![,.]?\d|\s*(?:words|tokens))"],
        r"(?:mini-?)?batch[- ]?size",
    ),
    "training.epochs": (
        [
            rf"(?P<gap>\b\w+\s+|)\b(?P<values>\d+|{_WORD})\s+(?:training\s+)?epochs?\b",
            rf"\bepochs(?P<gap>\s*(?::|=|of|to|in|from|\s)[^\w.]*){_LIST}",
        ],
        r"(?:#|no\. of|number of)?\s*(?:training )?epochs?",
    ),
}
# "after 10 epochs" is a moment in a chart, and a "learning rate schedule" is another setting.
NOT_THIS = re.compile(
    r"\b(?:after|first|last|every|per|than|warm-?up|schedules?|decay\w*|linear\w*|section|table|"
    r"figure|equation|and|with)\b",
    re.IGNORECASE,
)


class Mention(BaseModel):
    values: list[float]
    quote: str
    page: int
    chunk_id: uuid.UUID


def _values(path: str, text: str) -> list[float]:
    found = [float(WORDS[text.lower()])] if text.lower() in WORDS else numbers_in(text)
    if path == "training.learning_rate":
        kept = [n for n in found if 0 < n < 10]
    else:
        kept = [n for n in found if n >= 1 and n == int(n)]
    return list(
        dict.fromkeys(float(f"{n:.12g}") for n in kept)
    )  # 3e-5 is not 3.0000000000000004e-5


def _row(path: str, label: str, line: str) -> tuple[list[float], str] | None:
    """A table row that starts with the name of the setting."""
    name, *cells = [cell.strip() for cell in line.split(" | ")]
    if not cells or not re.fullmatch(label, name, re.IGNORECASE):
        return None
    values = [n for cell in cells for n in _values(path, cell)]
    return list(dict.fromkeys(values)), line.strip()


def _around(text: str, start: int, end: int) -> str:
    """The sentence with the value, or some words on each side if it is long."""
    left = max(0, start - QUOTE)
    begins = list(re.finditer(r"\n\n|[.!?]\s+(?=[A-Z])", text[left:start]))
    if begins:
        left += begins[-1].end()
    elif left and not text[left - 1].isspace():
        left += len(re.match(r"\S*\s*", text[left:start])[0])
    right = min(len(text), end + QUOTE)
    if ends := re.search(r"\n\n|[.!?](?=\s+[A-Z]|\s*$)", text[end:right]):
        right = end + ends.end()
    elif right < len(text) and not text[right].isspace():
        right = end + len(re.match(r"(?:.*\s)?", text[end:right], re.DOTALL)[0])
    return text[left:right].strip()


def in_text(path: str, text: str) -> Iterator[tuple[list[float], str]]:
    """Every place in the text that gives the setting: its values, and the words to quote."""
    patterns, label = SETTINGS[path]
    for line in text.split("\n"):
        if (row := _row(path, label, line)) and row[0]:
            yield row
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            if "|" in match["gap"] or NOT_THIS.search(match["gap"]):
                continue
            if values := _values(path, match["values"]):
                yield values, _around(text, match.start(), match.end())


def other_mentions(
    db: Session, paper_id: uuid.UUID, spec: ExperimentSpec, quotes: Mapping[uuid.UUID, str]
) -> dict[str, list[Mention]]:
    """By setting, the places where the paper gives another value than the plan.

    `quotes` has the text of the plan's evidence, which is left out because the page shows it
    already. For a setting without a value, this gives every place.
    """
    chunks = db.execute(
        select(PaperChunk.id, PaperChunk.text, PaperChunk.regions, PaperChunk.page_start)
        .where(PaperChunk.paper_id == paper_id, PaperChunk.content_type != ChunkType.REFERENCE)
        .order_by(PaperChunk.position)
    ).all()
    found: dict[str, list[Mention]] = {}
    for path in SETTINGS:
        field = getattr(spec.training, path.split(".")[1])
        planned = field.value
        shown = [fold(quotes[id]) for id in field.evidence_ids if id in quotes]
        seen = set()
        for chunk in chunks:
            for values, quote in in_text(path, chunk.text):
                same = planned is not None and all(
                    math.isclose(value, planned, rel_tol=1e-9) for value in values
                )
                key = fold(quote)
                known = any(key in other or other in key for other in shown)
                if same or known or key in seen:
                    continue
                seen.add(key)
                page = page_of(chunk.text, chunk.regions, quote) or chunk.page_start
                mention = Mention(values=values, quote=quote, page=page, chunk_id=chunk.id)
                found.setdefault(path, []).append(mention)
    return found
