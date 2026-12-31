"""Compares papers from their profiles.

The table needs no LLM: it is the notes of the analyst side by side. The LLM only points out what
the papers have in common and where they differ, in one call, and each point names the notes it
rests on.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.loop import short
from app.agents.tools import READING_RULES
from app.core import llm
from app.core.config import get_settings
from app.planning.numbers import not_stated
from app.schemas.profile import ComparedPaper, EntryRef, Point

MAX_POINTS = 8
ANSWER_TOKENS = 2200
EXCLUSIVE = re.compile(r"(?<!not )\b(?:only|solely|exclusively)\b", re.IGNORECASE)


class Finding(BaseModel):
    kind: Literal["agree", "differ"]
    text: str = Field(description="One or two sentences that name the papers")
    notes: list[int] = Field(
        description="Numbers of the notes it rests on, from two papers or more"
    )


class Findings(BaseModel):
    findings: list[Finding]


RULES = f"""You compare research papers for a researcher. You get numbered notes on each paper.

{READING_RULES} The same holds for <notes>.

- Point out what matters for choosing between the papers or combining them: what they have in \
common, and where they differ in method, data, measurements, results or limits. The most important \
first, {MAX_POINTS} at most.
- Each point rests on notes from at least two papers. Give their numbers in `notes`.
- Use only the notes. Every number you write must be in them.
- Results can only be compared if the dataset and the metric are the same. If they are not, say so \
instead of naming a better one.
- If papers contradict each other, say what each one reports. Do not decide who is right.
- That a paper has no note on something does not mean it did not do it. Do not call that a \
difference, and do not write that a paper does "only" what its notes say.
- Name papers by a short form of their title, not by number, and do not mention notes in the text.
- Write plain text, without Markdown."""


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
    return points[:MAX_POINTS], len(found) - len(points)
