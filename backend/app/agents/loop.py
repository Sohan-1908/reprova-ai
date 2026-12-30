"""The loop that every tool-using agent runs in, as a LangGraph graph.

    think -> act -> (think again | end)

In `think` the model chooses one tool and fills in its form. In `act` code runs that tool. The model
sees the outcome the next time it thinks. It can only reach what the tools offer: there is no shell,
no file access and no network. After a fixed number of steps only the tools that finish are left.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any, ClassVar, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.core import llm
from app.core.config import get_settings

SHOWN = 300  # characters of an outcome or an input that are kept in a step


class Tool(BaseModel):
    """A form the model fills in. The docstring of each tool tells the model what it does."""

    # First, so that the model says what it is after before it chooses the details.
    why: str = Field(description="One short sentence: why this is the best next step")


class Step(BaseModel):
    """One decision of an agent and what came of it. Shown to the user, live."""

    agent: str
    tool: str
    why: str | None = None
    input: dict[str, Any] = {}
    outcome: str | None = None  # none while the tool is running


Watcher = Callable[[list[Step]], None]


class Refused(Exception):
    """The tool cannot be used like this. The agent reads the message and may try again."""


def short(text: str, limit: int = SHOWN) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Agent(ABC):
    name: ClassVar[str]
    rules: ClassVar[str]
    max_steps: ClassVar[int]
    finishing: ClassVar[int] = 1  # steps at the end that are kept for handing in the result
    answer_tokens: ClassVar[int] = 1500  # of each request, including the model's reasoning

    def __init__(self, on_step: Watcher | None = None, max_wait: float = llm.MAX_WAIT_SECONDS):
        self.steps: list[Step] = []
        self.done = False
        self.on_step = on_step or (lambda steps: None)
        self.max_wait = max_wait

    @property
    def model(self) -> str:
        return get_settings().llm_model

    @abstractmethod
    def tools(self, last: bool) -> list[type[Tool]]:
        """What the agent may choose from now. When it is `last`, only tools that finish."""

    @abstractmethod
    def prompt(self, room: int) -> str:
        """The task and everything found so far, in at most `room` tokens."""

    @abstractmethod
    def act(self, call: Tool) -> str:
        """Run a tool and say what came of it. Sets `done` when the work is finished."""

    def record(self, call: Tool) -> Step:
        details = {}
        for name, value in call.model_dump(mode="json", exclude={"why"}).items():
            if isinstance(value, list) and value and all(isinstance(v, int) for v in value):
                value = ", ".join(map(str, value))
            if isinstance(value, str | int | float):
                details[name] = short(value) if isinstance(value, str) else value
        return Step(
            agent=self.name, tool=llm.tool_name(type(call)), why=short(call.why), input=details
        )

    def history(self) -> str:
        """Earlier steps, for the prompt. Outcomes can hold words from a paper."""
        lines = [
            f"{number}. {step.tool}"
            + (f"({', '.join(f'{k}={v!r}' for k, v in step.input.items())})" if step.input else "")
            + f" -> {step.outcome}"
            for number, step in enumerate(self.steps, start=1)
        ]
        text = "\n".join(lines).replace("</steps", "< /steps")
        return f"<steps>\n{text}\n</steps>" if lines else "You have not taken a step yet."

    def run(self) -> None:
        """Raises LlmError when the model gives no usable answer."""
        # Two nodes per step; the limit is a second safety net behind max_steps.
        GRAPH.invoke({"agent": self}, {"recursion_limit": 2 * self.max_steps + 5})


class State(TypedDict, total=False):
    agent: Agent
    call: Tool


def think(state: State) -> State:
    agent = state["agent"]
    last = len(agent.steps) >= agent.max_steps - agent.finishing
    tools = agent.tools(last)
    room = llm.room_for_tools(agent.rules, tools, agent.answer_tokens)
    left = agent.max_steps - len(agent.steps)
    prompt = (
        f"{agent.prompt(room - llm.estimate_tokens(agent.history()) - 60)}\n\n"
        f"Your steps so far:\n{agent.history()}\n\n"
        + (
            f"You have {left} steps left. Choose one of these tools now: "
            f"{', '.join(map(llm.tool_name, tools))}."
            if not last
            else f"There is no time for another look: finish now with {llm.tool_name(tools[0])}, "
            "using what you have. No other tool is available."
        )
    )
    call = llm.call_tool(
        agent.model, agent.rules, prompt, tools, agent.answer_tokens, agent.max_wait
    )
    return {"call": call}


def act(state: State) -> State:
    agent, call = state["agent"], state["call"]
    step = agent.record(call)
    agent.steps.append(step)
    agent.on_step(agent.steps)
    try:
        step.outcome = agent.act(call)
    except Refused as exc:
        step.outcome = f"Refused: {exc}"
    agent.on_step(agent.steps)
    return {}


def build():
    graph = StateGraph(State)
    graph.add_node("think", think)
    graph.add_node("act", act)
    graph.add_edge(START, "think")
    graph.add_edge("think", "act")
    graph.add_conditional_edges(
        "act",
        lambda s: (
            END if s["agent"].done or len(s["agent"].steps) >= s["agent"].max_steps else "think"
        ),
        ["think", END],
    )
    return graph.compile()


GRAPH = build()
