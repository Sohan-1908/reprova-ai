"""The critic: looks into a finished run, says what may explain the difference, and proposes one
change.

It reads the code, the log and the paper. The verdict is not its business: fixed rules set it. A
change is only accepted if it rests on something that code can find: a piece of the code that is to
be changed, and a quote from the paper or a line of the plan that the code does not follow. "Try
another value and see" is refused, because fitting settings to the paper's number would be tuning,
not reproducing.
"""

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.agents import coder
from app.agents.loop import Agent, Refused, Tool, Watcher, short
from app.agents.tools import READING, READING_RULES, Notebook
from app.core import llm
from app.planning.numbers import numbers_in, states
from app.retrieval.quotes import Quote, cite
from app.schemas.experiment import ExperimentSpec, Provenance, label, sourced_fields
from app.schemas.report import Explanation, PossibleReason, ProposedChange, Report, ReportSetting

MAX_REASONS = 4
LOG_CHARS = 2500
MIN_CODE_CHARS = 12  # a shorter quote from the code could be anything


class ReadCode(Tool):
    """Read one file of the code that ran."""

    file: Literal["model.py", "data.py", "tests.py"]


class ReadLog(Tool):
    """Read the end of the log of the run."""


class Reason(BaseModel):
    text: str = Field(description='What may explain the difference. Write "may" or "could"')
    facts: list[int] = Field(description="Numbers of the facts it builds on")
    check: str = Field(description="One experiment or comparison that would show if it matters")


class CodeQuote(BaseModel):
    file: Literal["model.py", "data.py"]
    text: str = Field(description="One or a few lines copied exactly from that file")


class Change(BaseModel):
    kind: Literal["code", "setting"]
    title: str = Field(description="The change in at most twelve words")
    instruction: str = Field(description="What exactly to do, for the programmer. Not why")
    setting: str | None = Field(description="Only for kind setting: its path in the plan")
    value: str | None = Field(description="Only for kind setting: the new value")
    because: str = Field(description="Which mismatch with the paper or the plan this corrects")
    code: list[CodeQuote] = Field(description="For kind code: the lines that are to be changed")
    facts: list[int] = Field(description="Numbers of the facts that the code does not follow")
    quotes: list[Quote] = Field(description="Where the paper says it")


class Conclude(Tool):
    """Finish: give the possible reasons, and at most one change to try next."""

    reasons: list[Reason]
    change: Change | None = Field(description="Null if nothing in the evidence calls for one")


class Critic(Agent):
    name = "critic"
    max_steps = 7
    finishing = 2  # so that it can correct a conclusion that was refused
    answer_tokens = 2000
    rules = f"""You are a critic of machine-learning experiments. A result from a paper was \
reproduced with code written from a plan. You find out what may explain the difference, and \
whether one specific thing should be changed for the next run. You work in steps: look at \
what you have, then choose one tool.

{READING_RULES} The same holds for <code>, <log> and <facts>.

How to work:
- Read model.py first, and compare it with the facts and with what the paper says about the \
method. Look for steps that the code does differently, leaves out, or does at the wrong moment.
- Look things up in the paper when the method or a setting is in question.
- Finish as soon as you can support your reasons. Do not read what you do not need.

How to conclude:
- Give up to {MAX_REASONS} reasons, the most plausible first. Each builds on one or more facts, by \
number. They are hypotheses: never say what the cause is, and do not judge whether the paper was \
reproduced.
- Propose a change only to correct a mismatch between the code or an assumption and the paper or \
the plan. The aim is to follow the paper better, wherever the number then goes. Never propose \
another value, seed or number of epochs just to see what happens. If you found no mismatch, the \
change is null, and that is a good outcome.
- kind "code": copy the lines to change into `code`, and support the change with a quote from the \
paper or with the facts that the code does not follow.
- kind "setting": for another value of a setting. Never write such a value into the code. Only \
for a setting marked as assumed, and only with a quote from the paper that gives its value.
- Never mention the result that the paper reports in `instruction`.
- Plain sentences, without Markdown."""

    def __init__(
        self,
        report: Report,
        spec: ExperimentSpec,
        files: dict[str, str],
        log: str,
        earlier: list[str],
        on_step: Watcher | None = None,
        max_wait: float = llm.MAX_WAIT_SECONDS,
    ):
        super().__init__(on_step, max_wait)
        self.report, self.spec, self.files, self.log = report, spec, files, log
        self.earlier = earlier  # changes that were tried before, in words
        self.facts = facts(report, spec)
        self.notebook = Notebook(report.paper_id)
        self.read: list[str] = []  # files, and "log"
        self.sent_back = False
        self.explanation: Explanation | None = None

    def tools(self, last: bool) -> list[type[Tool]]:
        return [Conclude] if last else [ReadCode, ReadLog, *READING, Conclude]

    def prompt(self, room: int) -> str:
        report = self.report
        lines = "\n".join(f"{i}. {short(fact)}" for i, fact in enumerate(self.facts, start=1))
        task = (
            f"{report.metric} of {report.name}: the paper reports {report.reported_value:.6g} "
            f"{report.unit}, the run measured {report.measured_value:.6g} {report.unit}.\n\n"
            f"<facts>\n{lines.replace('</facts', '< /facts')}\n</facts>\n\n"
            f"Settings by path: {', '.join(sourced_fields(self.spec))}\n\n"
            f"{self.notebook.outline()}"
        )
        if self.earlier:
            tried = "\n".join(f"- {short(item)}" for item in self.earlier)
            task += f"\n\nChanged before in earlier runs, so do not propose it again:\n{tried}"
        parts = [task]
        for name in self.read:
            text = self.log if name == "log" else self.files.get(name, "")
            tag = "log" if name == "log" else "code"
            text = text.replace(f"</{tag}", f"< /{tag}")
            parts.append(f'<{tag} file="{name}">\n{text}\n</{tag}>')
        left = room - sum(llm.estimate_tokens(part) for part in parts)
        parts.append(self.notebook.render(left))
        return "\n\n".join(parts)

    def act(self, call: Tool) -> str:
        if isinstance(call, ReadCode | ReadLog):
            name = "log" if isinstance(call, ReadLog) else call.file
            if name in self.read:
                raise Refused("you already have it")
            text = self.log if name == "log" else self.files.get(name, "")
            if not text.strip():
                raise Refused("it is empty")
            self.read.append(name)
            return f"{text.count(chr(10)) + 1} lines"
        if isinstance(call, Conclude):
            return self._conclude(call)
        return self.notebook.use(call)

    def _conclude(self, call: Conclude) -> str:
        reasons = []
        for item in call.reasons:
            known = self._known(item.facts)
            if known and item.text.strip() and item.check.strip():
                reasons.append(
                    PossibleReason(text=plain(item.text), facts=known, check=plain(item.check))
                )
        change, problem = None, None
        if call.change:
            try:
                change = self._accept(call.change)
            except Refused as exc:
                problem = str(exc)
        if (problem or not reasons) and not self.sent_back and len(self.steps) < self.max_steps:
            self.sent_back = True
            raise Refused(problem or "no reason builds on the numbered facts")
        if not reasons:
            raise llm.LlmError(
                "The critic gave no reason that rests on a recorded fact. Try again."
            )
        self.explanation = Explanation(
            model=self.model,
            reasons=reasons[:MAX_REASONS],
            removed=len(call.reasons) - len(reasons),
            change=change,
            refused=problem,
        )
        self.done = True
        found = f"{len(reasons)} possible reason{'' if len(reasons) == 1 else 's'}"
        if change:
            return f"{found}, and a change to try: {change.title}"
        return f"{found}, no change" + (
            f" (its proposal was refused: {problem})" if problem else ""
        )

    def _known(self, numbers: list[int]) -> list[str]:
        return [self.facts[n - 1] for n in dict.fromkeys(numbers) if 1 <= n <= len(self.facts)]

    def _accept(self, change: Change) -> ProposedChange:
        """The proposal with everything it rests on, or Refused with the reason."""
        evidence = cite(change.quotes, self.notebook.passages)
        if not change.title.strip() or not change.instruction.strip():
            raise Refused("the change needs a title and an instruction")
        details: dict[str, Any] = {"code": [], "setting": None, "value": None, "old_value": None}
        based_on: list[str] = []
        if change.kind == "setting":
            details |= self._setting(change, [item.quote for item in evidence])
        else:
            based_on = self._known(change.facts)
            if path := self._setting_in_code(change, based_on):
                raise Refused(
                    f"{path} is a setting of the plan, so do not write its value into the code: "
                    f'propose kind "setting" with setting "{path}" and the new value'
                )
            details["code"] = [
                quote.model_dump()
                for quote in change.code
                if len(squeeze(quote.text)) >= MIN_CODE_CHARS
                and squeeze(quote.text) in squeeze(self.files.get(quote.file, ""))
            ]
            if not details["code"]:
                raise Refused("the lines to change are not in the code; copy them exactly")
            if not evidence and not based_on:
                raise Refused("the change needs a quote from the paper, or facts it corrects")
        proposal = {
            "kind": change.kind,
            "title": coder.without_result(self.spec, short(change.title, 120)),
            "instruction": coder.without_result(self.spec, change.instruction.strip()),
            "because": plain(change.because),
            "evidence": [item.model_dump(mode="json") for item in evidence],
            "facts": based_on,
            **details,
        }
        # The user approves exactly this text.
        digest = hashlib.sha256(json.dumps(proposal, sort_keys=True).encode()).hexdigest()
        return ProposedChange(content_hash=digest, **proposal)

    def _setting_in_code(self, change: Change, based_on: list[str]) -> str | None:
        """The assumed setting that a change to the code would really replace with another value."""
        wanted = numbers_in(f"{change.title} {change.instruction}")
        for item in self.report.settings:
            if item.provenance is not Provenance.ASSUMED or fact_of(item) not in based_on:
                continue
            now = numbers_in(str(item.value))
            if now and wanted and not set(now) & set(wanted):
                return item.path
        return None

    def _setting(self, change: Change, quotes: list[str]) -> dict[str, Any]:
        path, value = change.setting or "", (change.value or "").strip()
        field = sourced_fields(self.spec).get(path)
        if field is None:
            raise Refused("there is no such setting")
        if field.provenance is not Provenance.ASSUMED:
            raise Refused(f"the {label(path)} comes from the paper and stays as it is")
        if not quotes:
            raise Refused("another value for a setting needs a quote from the paper that gives it")
        if not all(any(states(q, n) for q in quotes) for n in numbers_in(value)):
            raise Refused("the quote does not contain the new value")
        try:
            new = with_setting(self.spec, path, value, "x")
        except (ValidationError, ValueError):
            raise Refused(f"this is not a possible {label(path)}") from None
        if new.content_hash() == with_setting(self.spec, path, field.value, "x").content_hash():
            raise Refused(f"the {label(path)} already has this value")
        old = "; ".join(field.value) if isinstance(field.value, list) else str(field.value)
        return {"setting": path, "value": value, "old_value": old}


def plain(text: str) -> str:
    """Without references such as "(fact 11)": the user does not see these numbers."""
    return re.sub(r"\s*\((?:see )?(?:facts?|passages?)\s[\d\s,\-\u2013and]+\)", "", text).strip()


def squeeze(text: str) -> str:
    return re.sub(r"\s+", "", text)


def with_setting(spec: ExperimentSpec, path: str, value: Any, rationale: str) -> ExperimentSpec:
    """The plan with another value for one assumed setting."""
    content = spec.model_dump(mode="json")
    if path.startswith("training.other."):
        parent, name = content["training"]["other"], path.removeprefix("training.other.")
    elif "." in path:
        group, name = path.split(".", 1)
        parent = content[group]
    else:
        parent, name = content, path
    if path == "dataset.preprocessing" and isinstance(value, str):
        value = [line.strip() for line in re.split(r"[\n;]", value) if line.strip()]
    parent[name] = {"provenance": "assumed", "value": value, "rationale": rationale}
    return ExperimentSpec.model_validate(content)


def fact_of(item: ReportSetting) -> str:
    value = "; ".join(item.value) if isinstance(item.value, list) else str(item.value)
    if item.provenance is Provenance.REPORTED:
        return f"From the paper, {item.label}: {value}"
    return f"Assumed, {item.label}: {value} ({item.rationale})"


def facts(report: Report, spec: ExperimentSpec | None = None) -> list[str]:
    """What is known about this run that could matter for the result, in plain sentences."""

    found = [fact_of(item) for item in report.settings]
    if spec:
        found += [f"Step of the plan: {step}" for step in spec.implementation_steps]
    found += [f"Chosen by the AI that wrote the code: {choice}" for choice in report.choices]
    found += [
        f"{item.name}, paper: {item.paper or 'not found'}; this run: {item.run}. {item.note}"
        for item in report.conditions
        if item.fit in ("changed", "differs")
    ]
    if report.unread_settings:
        found.append(f"The code never reads: {', '.join(report.unread_settings)}")
    if report.edited_files:
        found.append(f"Files changed by the user: {', '.join(report.edited_files)}")
    if packages := (report.environment or {}).get("packages"):
        found.append(
            "Written from scratch with " + ", ".join(f"{k} {v}" for k, v in packages.items())
        )
    return found + report.limitations


def review(
    report: Report,
    spec: ExperimentSpec,
    files: dict[str, str],
    log: str,
    earlier: list[str],
    on_step: Watcher | None = None,
    max_wait: float = llm.MAX_WAIT_SECONDS,
) -> Explanation:
    critic = Critic(report, spec, files, log[-LOG_CHARS:], earlier, on_step, max_wait)
    critic.run()
    if critic.explanation is None:
        raise llm.LlmError("The critic did not come to a conclusion. Try again.")
    critic.explanation.steps = [step.model_dump() for step in critic.steps]
    return critic.explanation
