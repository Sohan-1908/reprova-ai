"""The research agent: answers a question about one or more papers, and decides itself what to read.

It searches, opens sections and reads tables until the passages answer the question. With several
papers it searches all of them at once, or one by one. Code checks every quote. A statement without
a confirmed quote is sent back once and then left out.
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.agents.loop import Agent, Step, Tool, Watcher, short
from app.agents.tools import (
    READING,
    READING_RULES,
    Notebook,
    SearchLibrary,
    SearchPaper,
    Shelf,
)
from app.core import llm
from app.retrieval.quotes import CheckedStatement, Quote, cite
from app.retrieval.search import Passage

HISTORY = 3  # earlier questions used to understand a follow-up
MIN_LOOKS = 2  # before it may say that the paper has no answer


class Statement(BaseModel):
    text: str = Field(description="One claim that answers part of the question")
    quotes: list[Quote]


class Answer(Tool):
    """Finish: give the answer, with quotes from the passages you have."""

    statements: list[Statement] = Field(
        description="The answer. Empty if the paper does not answer the question"
    )
    missing: str | None = Field(
        description="What was asked but was not found, in one sentence. Null if nothing"
    )


@dataclass
class Findings:
    query: str = ""  # its first search
    passages: list[Passage] = field(default_factory=list)
    statements: list[CheckedStatement] = field(default_factory=list)
    missing: str | None = None
    removed: list[str] = field(default_factory=list)  # no quote of theirs could be confirmed
    steps: list[Step] = field(default_factory=list)


class Researcher(Agent):
    name = "research"
    max_steps = 7
    finishing = 2  # so that it can correct an answer whose quotes were not found
    rules = f"""You are a research agent. You answer questions about one paper for a researcher \
who will rely on the details. You work in steps: look at what you have, then choose one tool.

{READING_RULES}

How to work:
- Start with a search in the words the paper would use, or read a table or section right away if \
the outline shows that the answer is there.
- After each step, ask yourself whether the passages answer every part of the question. If they \
do, answer at once: more steps cost time. If they do not, look for the missing part in another way.
- Say that something is missing only after you looked for it in at least {MIN_LOOKS} different ways.

How to answer:
- Use only the passages. Do not add anything you know from elsewhere, even if you are sure of it.
- Give each statement at least one quote that supports it, copied character for character from one \
passage. Keep quotes short, but long enough to show the claim. For a table, copy the whole row, \
including the " | " separators.
- Copy numbers and units exactly as printed. Read table columns against the header row.
- If passages disagree, report each value as its own statement.
- Answer the question directly, in as few statements as it needs. Do not add background.
- A related fact, such as a range that was searched when one final value was asked for, is not an \
answer: return it as a statement only if you also say in "missing" what the paper does not give.
- Write plain text, without Markdown."""

    def __init__(
        self,
        notebook: Notebook,
        subject: str,
        question: str,
        history: list[tuple[str, str]] | None = None,
        on_step: Watcher | None = None,
        max_wait: float = llm.MAX_WAIT_SECONDS,
    ):
        super().__init__(on_step, max_wait)
        self.subject, self.question, self.earlier = subject, question, (history or [])[-HISTORY:]
        self.notebook = notebook
        self.findings = Findings(steps=self.steps)
        self.answers = 0

    def tools(self, last: bool) -> list[type[Tool]]:
        return [Answer] if last else [*READING, Answer]

    def prompt(self, room: int) -> str:
        task = f"{self.subject}\n{self.notebook.outline()}"
        if self.earlier:
            turns = "\n".join(f"Question: {q}\nAnswer: {short(a, 400)}" for q, a in self.earlier)
            task += f"\n\nEarlier in this conversation:\n<steps>\n{turns}\n</steps>"
        task += f"\n\nQuestion: {self.question}"
        if self.findings.removed:
            task += (
                "\n\nThese statements of your last answer have no quote that is in the passage it "
                "names. Copy the quotes exactly, look again, or leave them out:\n"
                + "\n".join(f"- {text}" for text in self.findings.removed)
            )
        return f"{self.notebook.render(room - llm.estimate_tokens(task))}\n\n{task}"

    def act(self, call: Tool) -> str:
        if not isinstance(call, Answer):
            if isinstance(call, SearchPaper | SearchLibrary) and not self.findings.query:
                self.findings.query = call.query
            return self.notebook.use(call)

        last = len(self.steps) >= self.max_steps
        if not call.statements and len(self.notebook.seen) < MIN_LOOKS and not last:
            return "Not accepted yet: look for it in another way first."
        self.answers += 1
        found, removed = [], []
        for statement in call.statements:
            if citations := cite(statement.quotes, self.notebook.passages):
                found.append(CheckedStatement(text=statement.text, citations=citations))
            else:
                removed.append(statement.text)
        self.findings.statements, self.findings.removed = found, removed
        self.findings.missing = call.missing
        kept = f"{len(found)} statement{'' if len(found) == 1 else 's'} with confirmed quotes"
        if removed and self.answers == 1 and not last:
            return f"{kept}; {len(removed)} sent back, because a quote is not in its passage"
        self.done = True
        if not found:
            return "no answer found"
        return kept + (f"; {len(removed)} left out without one" if removed else "")


class Librarian(Researcher):
    """The research agent with a whole workspace of papers instead of one."""

    max_steps = 8
    rules = f"""You are a research agent. You answer questions about a small library of papers for \
a researcher who will rely on the details. You work in steps: look at what you have, then choose \
one tool.

{READING_RULES}

How to work:
- Start with a search in all papers, in the words that a paper would use.
- If the question names papers or compares them, also search each of these papers on its own, so \
that none is left out.
- After each step, ask yourself whether the passages answer every part of the question. If they \
do, answer at once: more steps cost time.
- Say that something is missing only after you looked for it in at least {MIN_LOOKS} different ways.

How to answer:
- Use only the passages. Do not add anything you know from elsewhere, even if you are sure of it.
- Name the paper in each statement, by a short form of its title and not by its number.
- One statement is about one paper. If papers disagree or used different settings, say what each \
one reports, and never merge them into one claim.
- Give each statement at least one quote that supports it, copied character for character from one \
passage of that paper. For a table, copy the whole row, including the " | " separators.
- Copy numbers and units exactly as printed.
- In "missing", name the papers in which you found nothing on the question, if it asked for them.
- Write plain text, without Markdown."""

    def tools(self, last: bool) -> list[type[Tool]]:
        return [Answer] if last else [SearchLibrary, Answer]


def _run(agent: Researcher) -> Findings:
    agent.run()
    agent.findings.query = agent.findings.query or agent.question
    agent.findings.passages = agent.notebook.passages
    for statement in agent.findings.statements:
        statement.text = without_passages(statement.text)
    agent.findings.missing = agent.findings.missing and without_passages(agent.findings.missing)
    return agent.findings


def without_passages(text: str) -> str:
    """The user does not see the numbers of passages either. "(passage 3: 'x')" becomes "('x')"."""
    some = r"passages?\s\d{1,2}(?:(?:,\s|\sand\s|,\sand\s|-)\d{1,2})*"
    text = re.sub(rf"\s?[(\[]{some}[)\]]", "", text, flags=re.IGNORECASE)
    text = re.sub(rf"(?<=[(\[]){some}[:,]\s", "", text, flags=re.IGNORECASE)
    return re.sub(rf"\b(?:in\s)?{some}\b", _in_the_paper, text, flags=re.IGNORECASE)


def _in_the_paper(match: re.Match) -> str:
    words = "in the paper" if match[0].lower().startswith("in ") else "the paper"
    return words[0].upper() + words[1:] if match[0][0].isupper() else words


def with_titles(text: str, titles: Sequence[str]) -> str:
    """The user does not see the numbers that papers have in the prompt: "Paper 2" is its title."""

    def title(match: re.Match) -> str:
        number = int(match[1])
        if not 1 <= number <= len(titles):
            return match[0]
        return match[2] or titles[number - 1].split(":")[0]

    return re.sub(r"\bpaper\s?(\d{1,2})\b(?:\s\(([^()]+)\))?", title, text, flags=re.IGNORECASE)


def ask_library(
    papers: list[tuple[uuid.UUID, str]],
    question: str,
    on_step: Watcher | None = None,
    max_wait: float = llm.MAX_WAIT_SECONDS,
) -> Findings:
    found = _run(
        Librarian(Shelf(papers), "The papers of the library:", question, None, on_step, max_wait)
    )
    titles = [title for _, title in papers]
    for statement in found.statements:
        statement.text = with_titles(statement.text, titles)
    found.missing = found.missing and with_titles(found.missing, titles)
    return found


def ask(
    paper_id: uuid.UUID,
    title: str | None,
    question: str,
    history: list[tuple[str, str]] | None = None,
    on_step: Watcher | None = None,
    max_wait: float = llm.MAX_WAIT_SECONDS,
) -> Findings:
    subject = f"Paper: {title or 'Untitled'}"
    return _run(Researcher(Notebook(paper_id), subject, question, history, on_step, max_wait))
