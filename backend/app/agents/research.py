"""The research agent: answers a question about one paper, and decides itself what to read.

It searches, opens sections and reads tables until the passages answer the question. Code checks
every quote. A statement without a confirmed quote is sent back once and then left out.
"""

import uuid
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.agents.loop import Agent, Step, Tool, Watcher, short
from app.agents.tools import READING, READING_RULES, Notebook, SearchPaper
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
        paper_id: uuid.UUID,
        title: str | None,
        question: str,
        history: list[tuple[str, str]] | None = None,
        on_step: Watcher | None = None,
        max_wait: float = llm.MAX_WAIT_SECONDS,
    ):
        super().__init__(on_step, max_wait)
        self.title, self.question, self.earlier = title, question, (history or [])[-HISTORY:]
        self.notebook = Notebook(paper_id)
        self.findings = Findings(steps=self.steps)
        self.answers = 0

    def tools(self, last: bool) -> list[type[Tool]]:
        return [Answer] if last else [*READING, Answer]

    def prompt(self, room: int) -> str:
        task = f"Paper: {self.title or 'Untitled'}\n{self.notebook.outline()}"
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
            if isinstance(call, SearchPaper) and not self.findings.query:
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
            return "no answer found in the paper"
        return kept + (f"; {len(removed)} left out without one" if removed else "")


def ask(
    paper_id: uuid.UUID,
    title: str | None,
    question: str,
    history: list[tuple[str, str]] | None = None,
    on_step: Watcher | None = None,
    max_wait: float = llm.MAX_WAIT_SECONDS,
) -> Findings:
    agent = Researcher(paper_id, title, question, history, on_step, max_wait)
    agent.run()
    agent.findings.query = agent.findings.query or question
    agent.findings.passages = agent.notebook.passages
    return agent.findings
