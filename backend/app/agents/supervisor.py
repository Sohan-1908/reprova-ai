"""The supervisor: takes a goal in the user's words and passes the work to the right agents.

It can ask the research agent questions, have the planning agent start a plan, and have the critic
look into a finished run. It cannot approve anything, run code or change anything that exists. What
it says at the end is a note about what was started: facts about a paper only ever come from the
research agent, whose quotes were checked.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import Field

from app.agents.loop import Agent, Refused, Step, Tool, Watcher, short
from app.agents.tools import READING_RULES
from app.core import llm
from app.core.config import get_settings

MAX_QUESTIONS = 3


class AskPaper(Tool):
    """Have the research agent answer one question from one paper."""

    paper: int = Field(description="Number of the paper")
    question: str = Field(description="A complete question that makes sense on its own")


class PlanReproduction(Tool):
    """Have the planning agent find a reported result and plan how to reproduce it. The user then
    picks the number, checks the plan and approves it."""

    paper: int = Field(description="Number of the paper")
    result: str = Field(description="Method, dataset and metric, as far as the user named them")


class ReviewRun(Tool):
    """Have the critic find out why a finished run differs from the paper, and propose a change."""

    run: int = Field(description="Number of the run")


class Finish(Tool):
    """Finish, with a short note to the user."""

    note: str = Field(
        description="One or two sentences: what was started and what the user does next, or why "
        "the goal cannot be served. No facts about a paper, and no reasons for a result"
    )


@dataclass(frozen=True)
class PaperItem:
    title: str
    ready: bool


@dataclass(frozen=True)
class RunItem:
    text: str  # what it reproduced and what came out


@dataclass
class Hands:
    """What the tools do, by position in the lists. Supplied by app/agents/service.py."""

    ask: Callable[[int, str, Watcher], str]
    plan: Callable[[int, str], str]
    review: Callable[[int], str]


class Supervisor(Agent):
    name = "supervisor"
    max_steps = 5
    answer_tokens = 900
    rules = f"""You are the supervisor of a small team that helps a researcher understand papers \
and reproduce their results. You get a goal in the researcher's words. You choose which agent does \
the work, one step at a time.

{READING_RULES} The same holds for <workspace>.

- A question about what a paper says goes to ask_paper. For a comparison, or a goal with several \
questions, ask each paper on its own.
- A wish to reproduce, replicate or check a reported result by running it goes to \
plan_reproduction.
- A question about a run, such as why its result differs, or a wish to improve it goes to \
review_run and nowhere else. The critic compares the run with the paper itself. A paper knows \
nothing about the researcher's own runs.
- Choose the paper or run that the goal means. If the goal could mean several and does not say \
which, finish and ask in the note. If nothing fits, or the goal is something else, finish and say \
what this workspace can do.
- plan_reproduction and review_run end your work, so ask questions before them.
- Once the goal is served, finish. Do not start work that was not asked for."""

    def __init__(
        self,
        goal: str,
        papers: list[PaperItem],
        runs: list[RunItem],
        hands: Hands,
        on_step: Watcher | None = None,
        max_wait: float = llm.MAX_WAIT_SECONDS,
    ):
        super().__init__(on_step, max_wait)
        self.goal, self.papers, self.runs, self.hands = goal, papers, runs, hands
        self.questions = 0
        self.trail: list[Step] = []  # its own steps, with those of the agents it asked
        self.note = ""

    @property
    def model(self) -> str:
        return get_settings().llm_small_model  # choosing is easy, and has its own daily limit

    def tools(self, last: bool) -> list[type[Tool]]:
        if last:
            return [Finish]
        asking = [AskPaper] if self.questions < MAX_QUESTIONS else []
        return [*asking, PlanReproduction, ReviewRun, Finish]

    def prompt(self, room: int) -> str:
        papers = [
            f"Paper {i}: {short(paper.title, 150)}{'' if paper.ready else ' (not ready yet)'}"
            for i, paper in enumerate(self.papers, start=1)
        ]
        runs = [f"Run {i}: {short(run.text)}" for i, run in enumerate(self.runs, start=1)]
        listed = "\n".join([*(papers or ["No papers"]), *(runs or ["No finished runs"])])
        listed = listed.replace("</workspace", "< /workspace")
        return f"<workspace>\n{listed}\n</workspace>\n\nGoal: {self.goal}"

    def _show(self, extra: list[Step]) -> None:
        """Its own steps so far, then those of the agent that is working now."""
        self.on_step([*self.trail, *extra])

    def act(self, call: Tool) -> str:
        step = self.steps[-1]
        try:
            outcome = self._do(call, step)
        except Refused as exc:
            step.outcome = f"Refused: {exc}"
            self.trail.append(step)
            raise
        step.outcome = outcome
        return outcome

    def _do(self, call: Tool, step: Step) -> str:
        if isinstance(call, Finish):
            self.note, self.done = call.note.strip(), True
            self.trail.append(step)
            return "finished"
        if isinstance(call, ReviewRun):
            self._pick(self.runs, call.run, "run")
            return self._hand_over(step, self.hands.review(call.run - 1))
        paper = self._pick(self.papers, call.paper, "paper")
        if not paper.ready:
            raise Refused("this paper is still being processed")
        if isinstance(call, PlanReproduction):
            if len(call.result.strip()) < 3:
                raise Refused("say which result")
            return self._hand_over(step, self.hands.plan(call.paper - 1, call.result.strip()[:500]))
        if len(call.question.strip()) < 3:
            raise Refused("the question is empty")
        self.questions += 1
        self.trail.append(step)
        theirs: list[Step] = []

        def watch(steps: list[Step]) -> None:
            theirs[:] = steps
            self._show(theirs)

        outcome = self.hands.ask(call.paper - 1, call.question.strip()[:1000], watch)
        self.trail += theirs
        return outcome

    def _hand_over(self, step: Step, outcome: str) -> str:
        """Another agent goes on in its own time, and then it is the user's turn."""
        self.done = True
        self.trail.append(step)
        return outcome

    @staticmethod
    def _pick(items: list, number: int, what: str):
        if not 1 <= number <= len(items):
            raise Refused(f"there is no {what} {number}")
        return items[number - 1]
