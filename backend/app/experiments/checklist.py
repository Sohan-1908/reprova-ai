"""Links every step and setting of a plan to the place in the code that deals with it.

The LLM names the function for each step while it writes the code. Code looks that function up in
the files as they are now, so the link is right about where something is, not about whether it is
done well. Settings are found by their name.
"""

import ast
import re
from typing import Any

from pydantic import BaseModel

from app.agents import coder
from app.retrieval.quotes import fold
from app.schemas.experiment import ExperimentSpec, Provenance, label, sourced_fields

MAX_PLACES = 4


class Place(BaseModel):
    file: str
    line: int
    name: str | None = None  # of the function


class Item(BaseModel):
    text: str
    value: Any = None
    assumed: bool = False
    places: list[Place]


class Checklist(BaseModel):
    steps: list[Item]
    settings: list[Item]


def functions(code: str) -> dict[str, int]:
    """The line of each function and class, methods also as Class.method."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return {}
    found: dict[str, int] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                found.setdefault(child.name, child.lineno)
                found.setdefault(prefix + child.name, child.lineno)
                visit(child, f"{prefix}{child.name}.")

    visit(tree, "")
    return found


def build(spec: ExperimentSpec, files: dict[str, str], links: list[dict[str, Any]]) -> Checklist:
    known = {name: functions(files.get(name, "")) for name in ("data.py", "model.py")}
    steps = []
    for number, step in enumerate(spec.implementation_steps, start=1):
        places = [
            Place(file=link["file"], line=line, name=link["function"])
            for link in links
            if link["step"] == number
            and (line := known.get(link["file"], {}).get(link["function"])) is not None
        ]
        steps.append(Item(text=step, places=places[:MAX_PLACES]))

    settings = []
    for path, field in sourced_fields(spec).items():
        if not path.startswith("training."):
            continue  # the others describe the data and the method, which the steps cover
        name = path.removeprefix("training.").removeprefix("other.")
        if name == "optimizer":
            continue  # a method, not a value that code reads
        settings.append(
            Item(
                text=label(path),
                value=field.value,
                assumed=field.provenance is Provenance.ASSUMED,
                places=_mentions(name, files),
            )
        )
    return Checklist(steps=steps, settings=settings)


def _mentions(name: str, files: dict[str, str]) -> list[Place]:
    """The lines that use a setting. main.py sets the random seeds."""
    word = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    return [
        Place(file=file, line=number)
        for file in ("data.py", "model.py", "main.py")
        for number, line in enumerate(files.get(file, "").splitlines(), start=1)
        if word.search(line) and not line.lstrip().startswith("#")
    ][:MAX_PLACES]


def valid_links(links: list["coder.StepLink"], steps: list[str]) -> list[dict[str, Any]]:
    """What the LLM named, for the one step of the plan that starts with the words it copied."""
    found = []
    for link in links:
        starts = fold(re.sub(r"^\s*\d+[.)]\s*", "", link.starts))
        fits = [n for n, step in enumerate(steps, start=1) if fold(step).startswith(starts)]
        if starts and len(fits) == 1:
            found.append({"step": fits[0], "file": link.file, "function": link.function})
    return found
