"""The analyst: reads one paper and writes its profile, from the problem to the limitations.

It takes notes while it reads, so that passages can leave the prompt again. Code checks every note:
its quote must be in the paper, and must contain the numbers of the note.
"""

import uuid
from collections import Counter

from pydantic import BaseModel, Field

from app.agents.loop import Agent, Tool, Watcher, short
from app.agents.tools import READING, READING_RULES, Notebook
from app.core import llm
from app.planning.numbers import not_stated
from app.retrieval.quotes import Quote, cite, fold
from app.schemas.profile import Aspect, ProfileEntry

MAX_NOTES = 5  # on one aspect

ASPECTS = {
    Aspect.PROBLEM: "the problem it addresses, and why it matters",
    Aspect.CONTRIBUTIONS: "what the authors say is new",
    Aspect.METHOD: "how the method or architecture works",
    Aspect.DATASETS: "the data in the experiments, with sizes or splits if given",
    Aspect.BASELINES: "what it is compared with",
    Aspect.METRICS: "how results are measured",
    Aspect.TRAINING: "how it was trained: optimiser, settings, hardware",
    Aspect.RESULTS: "the main results, with numbers",
    Aspect.LIMITATIONS: "limitations or open questions that the authors name",
}


class Note(BaseModel):
    aspect: Aspect
    text: str = Field(description="One fact, in one or two plain sentences")
    quotes: list[Quote] = Field(description="Where the paper says it")


class TakeNotes(Tool):
    """Write down what the passages say about the aspects. Finishes if `complete` is true."""

    notes: list[Note]
    complete: bool = Field(
        description="True if every aspect has a note, or was looked for and is not in the paper"
    )


class Analyst(Agent):
    name = "analyst"
    max_steps = 8
    finishing = 2  # so that it can correct notes whose quotes were not found
    answer_tokens = 2200
    rules = f"""You are an analyst of research papers. You write the profile of one paper for a \
researcher who has not read it. You work in steps: look at what you have, then choose one tool.

{READING_RULES} The same holds for <notes>.

The aspects of a profile:
{chr(10).join(f"- {aspect.value}: {meaning}" for aspect, meaning in ASPECTS.items())}

How to work:
- As soon as passages say something about aspects that have no note yet, take notes on all of them \
in one go. Then read for the aspects that are left: sections about the method and experiments, \
tables with results, the conclusion.
- Do not read the same thing twice. Aim to finish in five steps.
- Not every paper has everything. Look for limitations once. If the authors name none, leave that \
aspect without a note.

How to take notes:
- One to three notes on an aspect are enough. Each says one fact that a reader needs.
- Use only the passages. Do not add anything you know from elsewhere, and do not judge the paper.
- Give each note one or two short quotes, copied character for character from one passage. Every \
number in the note must be in its quotes. For a table, copy the whole row, including the " | " \
separators, and read its columns against the header row.
- limitations: only what the authors themselves say about their own method. A weakness of another \
method, or of a variant they tested, is not one.
- Write plain text, without Markdown."""

    def __init__(
        self,
        paper_id: uuid.UUID,
        title: str | None,
        on_step: Watcher | None = None,
        max_wait: float = llm.MAX_WAIT_SECONDS,
    ):
        super().__init__(on_step, max_wait)
        self.title = title
        self.notebook = Notebook(paper_id)
        self.notebook.begin()
        self.entries: list[ProfileEntry] = []

    def tools(self, last: bool) -> list[type[Tool]]:
        return [TakeNotes] if last else [*READING, TakeNotes]

    def prompt(self, room: int) -> str:
        counts = Counter(entry.aspect for entry in self.entries)
        missing = [aspect.value for aspect in Aspect if not counts[aspect]]
        notes = "\n".join(f"- {entry.aspect.value}: {short(entry.text)}" for entry in self.entries)
        task = (
            f"Paper: {self.title or 'Untitled'}\n{self.notebook.outline()}\n\n"
            + (f"<notes>\n{notes.replace('</notes', '< /notes')}\n</notes>\n\n" if notes else "")
            + f"Aspects without a note: {', '.join(missing) or 'none'}"
        )
        return f"{self.notebook.render(room - llm.estimate_tokens(task))}\n\n{task}"

    def act(self, call: Tool) -> str:
        if not isinstance(call, TakeNotes):
            return self.notebook.use(call)
        known = {fold(entry.text) for entry in self.entries}
        counts = Counter(entry.aspect for entry in self.entries)
        added, problems = [], []
        for note in call.notes:
            text, name = note.text.strip(), note.aspect.value
            citations = cite(note.quotes, self.notebook.passages)
            if not text or fold(text) in known or counts[note.aspect] >= MAX_NOTES:
                continue
            if not citations:
                problems.append(f"{name}: its quote is not in the passage")
            elif odd := not_stated(text, "\n".join(c.quote for c in citations)):
                problems.append(f"{name}: {', '.join(odd[:3])} is not in its quote")
            else:
                known.add(fold(text))
                counts[note.aspect] += 1
                added.append(name)
                self.entries.append(
                    ProfileEntry(aspect=note.aspect, text=text, citations=citations)
                )
        outcome = f"noted {', '.join(dict.fromkeys(added))}" if added else "nothing noted"
        if problems:
            outcome += f"; left out {len(problems)} ({'; '.join(problems[:3])})"
        # Refused notes can be corrected while there is a step left.
        correct = problems and len(self.steps) < self.max_steps
        self.done = (call.complete and not correct) or all(counts[aspect] for aspect in Aspect)
        return outcome


def in_order(entries: list[ProfileEntry]) -> list[ProfileEntry]:
    order = list(Aspect)
    return sorted(entries, key=lambda entry: order.index(entry.aspect))
