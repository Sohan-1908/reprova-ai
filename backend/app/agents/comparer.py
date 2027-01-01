"""Compares papers from their profiles.

The table needs no LLM: it is the notes of the analyst side by side. The LLM only points out what
the papers have in common and where they differ, and each point names the notes it rests on. A
second call gets each point with only the quotes of those notes, and a point that they do not fully
support is left out. So a mistake in a note is not carried on.
"""

import re
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.loop import short
from app.agents.tools import READING_RULES
from app.core import llm
from app.core.config import get_settings
from app.planning.numbers import not_stated
from app.retrieval.quotes import contains
from app.schemas.profile import ComparedPaper, EntryRef, Point

MAX_POINTS = 8
ANSWER_TOKENS = 2200
CHECKED_AT_ONCE = 3  # points; their quotes and the answer must fit into one request
CHECK_TOKENS = 3000
EXCLUSIVE = re.compile(r"(?<!not )\b(?:only|sole(?:ly)?|exclusive(?:ly)?)\b", re.IGNORECASE)


class Finding(BaseModel):
    kind: Literal["agree", "differ"]
    text: str = Field(description="One or two sentences that name the papers")
    notes: list[int] = Field(
        description="Numbers of the notes it rests on, from two papers or more"
    )


class Findings(BaseModel):
    findings: list[Finding]


class Claim(BaseModel):
    claim: str = Field(description="One thing that the statement says, in its own words")
    words: list[str] = Field(
        description="The words in the quotes that say so, copied exactly. Empty if there are none"
    )
    backed: bool


class Check(BaseModel):
    point: int
    claims: list[Claim]


class Checks(BaseModel):
    checks: list[Check]


RULES = f"""You compare research papers for a researcher. You get numbered notes on each paper.

{READING_RULES} The same holds for <notes>.

- Point out what matters for choosing between the papers or combining them: what they have in \
common, and where they differ in method, data, measurements, results or limits. The most important \
first, {MAX_POINTS} at most.
- Each point rests on notes from at least two papers. Give their numbers in `notes`.
- Use only the notes. Every number you write must be in them, and so must every judgement, such as \
that something is large, costly or better. Keep to what the notes say.
- Results can only be compared if the dataset and the metric are the same. If they are not, say so \
instead of naming a better one.
- If papers contradict each other, say what each one reports. Do not decide who is right.
- That a paper has no note on something does not mean it did not do it. Do not call that a \
difference, and do not write that a paper does "only" what its notes say.
- Name papers by a short form of their title, not by number, and do not mention notes in the text.
- Write plain text, without Markdown."""

CHECK_RULES = f"""You check statements that compare research papers. Each point comes with quotes \
from the papers it names.

{READING_RULES} The same holds for <point>.

- Judge each point only by its quotes. Do not use what you know about the papers.
- Split each statement into all the things it claims: about each paper, and about how they relate. \
Every number, amount and judgement counts, such as "single", "large", "expensive" or "better".
- For each claim, copy the words of the quotes that say it, a few words from each quote you need. \
backed is true only if those words say the same thing. It is false if nothing says it, if it is \
said about something else, such as another model, or if the claim goes further.
- The quotes are a small part of each paper. That they show one metric, dataset or setting does \
not back a claim that the paper has no other, nor that the other paper has more.
- Plain conclusions from the quotes are fine, for example that two papers use the same metric. In \
a table row, cells are separated by " | ".
- That results on different data or metrics cannot be compared is a rule, not a claim. Leave it out.
- Judge every point once, by its number."""


def compare(
    papers: list[ComparedPaper], focus: str | None, max_wait: float = llm.MAX_WAIT_SECONDS
) -> tuple[list[Point], int]:
    """What the papers share and where they differ, and how many points had to be left out."""
    listed: list[tuple[ComparedPaper, int]] = []
    blocks = []
    for number, paper in enumerate(papers, start=1):
        lines = []
        for position, entry in enumerate(paper.entries):
            listed.append((paper, position))
            lines.append(f"{len(listed)}. {entry.aspect.value}: {short(entry.text)}")
        text = "\n".join(lines).replace("</notes", "< /notes")
        title = short(paper.title, 150).replace('"', "")
        blocks.append(f'<notes paper="{number}" title="{title}">\n{text}\n</notes>')
    prompt = "\n\n".join(blocks)
    if focus:
        prompt += f"\n\nThe researcher wants to know about: {focus}"
    found = llm.complete(
        get_settings().llm_model, RULES, prompt, Findings, ANSWER_TOKENS, max_wait
    ).findings

    points = []
    for item in found:
        used = [listed[n - 1] for n in dict.fromkeys(item.notes) if 1 <= n <= len(listed)]
        if not item.text.strip() or len({paper.id for paper, _ in used}) < 2:
            continue
        entries = [paper.entries[position] for paper, position in used]
        source = "\n".join(
            [entry.text for entry in entries]
            + [citation.quote for entry in entries for citation in entry.citations]
            + [paper.title for paper, _ in used]
        )
        if not_stated(item.text, source):
            continue
        # The notes hold what the analyst found, which is not all that the paper does.
        if EXCLUSIVE.search(item.text) and not EXCLUSIVE.search(source):
            continue
        points.append(
            Point(
                kind=item.kind,
                text=item.text.strip(),
                entries=[EntryRef(paper_id=paper.id, entry=position) for paper, position in used],
            )
        )
    points = confirmed(points[:MAX_POINTS], papers, max_wait)
    return points, len(found) - len(points)


def confirmed(points: list[Point], papers: list[ComparedPaper], max_wait: float) -> list[Point]:
    """The points that the quotes under their notes support."""
    by_id = {paper.id: paper for paper in papers}
    return [
        point
        for start in range(0, len(points), CHECKED_AT_ONCE)
        for point in _confirmed(points[start : start + CHECKED_AT_ONCE], by_id, max_wait)
    ]


def _confirmed(
    points: list[Point], papers: dict[uuid.UUID, ComparedPaper], max_wait: float
) -> list[Point]:
    blocks = []
    for number, point in enumerate(points, start=1):
        quotes = [f"{title}: {short(quote, 700)}" for title, quote in _quotes(point, papers)]
        text = "\n".join([f"Statement: {short(point.text, 600)}", *quotes])
        blocks.append(f'<point number="{number}">\n{text.replace("</point", "< /point")}\n</point>')
    checks = llm.complete(
        get_settings().llm_model, CHECK_RULES, "\n\n".join(blocks), Checks, CHECK_TOKENS, max_wait
    ).checks
    kept = []
    for number, point in enumerate(points, start=1):
        claims = [claim for check in checks if check.point == number for claim in check.claims]
        quotes = [quote for _, quote in _quotes(point, papers)]
        # A point that was not judged is not confirmed.
        if claims and all(_backed(claim, quotes) for claim in claims):
            kept.append(point)
    return kept


def _quotes(point: Point, papers: dict[uuid.UUID, ComparedPaper]) -> list[tuple[str, str]]:
    return [
        (f"Quote from {short(papers[ref.paper_id].title, 80)}", citation.quote)
        for ref in point.entries
        for citation in papers[ref.paper_id].entries[ref.entry].citations
    ]


def _backed(claim: Claim, quotes: list[str]) -> bool:
    """The AI says so, and the words it names are really there."""
    words = [words for words in claim.words if words.strip()]
    return claim.backed and bool(words) and all(any(contains(q, w) for q in quotes) for w in words)
