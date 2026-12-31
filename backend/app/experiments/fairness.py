"""Whether a result may be compared with the paper: same metric, same data, same way to measure.

Everything here is a fixed rule over recorded facts. "unconfirmed" is the honest answer for most of
what a paper does not say: it neither helps nor hurts the verdict, but the report shows it.
"""

import json
import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from app.schemas.experiment import ExperimentSpec, Provenance, Sourced

NEARLY_ALL = 0.99  # of the rows; a header or a malformed row does not make another test set


class Fit(StrEnum):
    SAME = "same"
    UNCONFIRMED = "unconfirmed"
    CHANGED = "changed"  # the plan replaces what was found in the paper
    DIFFERS = "differs"  # something was recorded that rules the comparison out


class Condition(BaseModel):
    name: str
    fit: Fit
    paper: str | None  # what was found in the paper
    run: str
    note: str


def read_facts(content: bytes | None) -> dict[str, float]:
    """What main.py wrote to timing.json. Generated code could have written anything there."""
    try:
        found = json.loads(content or b"")
        pairs = found.items()
    except (ValueError, AttributeError, RecursionError):
        return {}
    return {
        name: value
        for name, value in pairs
        if name in ("seconds", "train_examples", "test_examples")
        and isinstance(value, int | float)
        and not isinstance(value, bool)
        and 0 <= value < 10**9
    }


def _was(field: Sourced) -> str | None:
    if field.provenance is not Provenance.REPORTED:
        return None
    return "; ".join(field.value) if isinstance(field.value, list) else str(field.value)


def _from_plan(name: str, drafted: Sourced, used: Sourced) -> Condition:
    """A part of the plan, against what was found in the paper when the plan was drafted."""
    paper, run = _was(drafted), str(used.value)
    if paper is None:
        note = "It was not found in the paper, so the plan assumes it."
        return Condition(name=name, fit=Fit.UNCONFIRMED, paper=None, run=run, note=note)
    if used.value == drafted.value:
        note = "The plan follows the paper."
        return Condition(name=name, fit=Fit.SAME, paper=paper, run=run, note=note)
    note = f"The plan was changed here: {used.rationale or 'no reason given'}"
    return Condition(name=name, fit=Fit.CHANGED, paper=paper, run=run, note=note)


def _names(text: str) -> set[str]:
    common = {"the", "of", "and", "data", "dataset", "corpus", "set", "benchmark", "for"}
    return set(re.findall(r"[a-z]{2,}|\d+", text.lower())) - common


def conditions(
    draft: ExperimentSpec, spec: ExperimentSpec, data: dict[str, Any] | None, facts: dict
) -> list[Condition]:
    metric = f"{spec.target.metric}, in {spec.target.unit}"
    found = [
        Condition(
            name="Metric",
            fit=Fit.SAME,
            paper=metric,
            run=metric,
            note="Its name and unit come from the plan. Whether the code computes it correctly is "
            "for the tests and for you to check.",
        ),
        _from_plan("Dataset", draft.dataset.name, spec.dataset.name),
        _from_plan("Split", draft.dataset.split, spec.dataset.split),
        _from_plan("Protocol", draft.target.protocol, spec.target.protocol),
    ]
    if data is None:
        return found
    planned = str(spec.dataset.name.value)
    alike = bool(_names(planned) & _names(data["name"]))
    found.append(
        Condition(
            name="Data that was used",
            fit=Fit.SAME if alike else Fit.UNCONFIRMED,
            paper=planned,
            run=data["name"],
            note="Compared by name only."
            if alike
            else "The names have nothing in common. Check that this is the right data.",
        )
    )
    found.append(_test_rows(data, facts.get("test_examples")))
    return found


def _test_rows(data: dict[str, Any], used: float | None) -> Condition:
    name = "Test examples"
    files = [file for file in data["files"] if "test" in file["name"].lower()]
    if used is None or len(files) != 1:
        run = "not recorded" if used is None else f"{used:,.0f}"
        note = (
            "The code is older than this check."
            if used is None
            else "It is not clear which file holds the test data."
        )
        return Condition(name=name, fit=Fit.UNCONFIRMED, paper=None, run=run, note=note)
    rows, file = files[0]["rows"], files[0]["name"]
    run = f"{used:,.0f} of {rows:,} rows in {file}"
    if used > rows:
        note, fit = "There are more examples than rows. Check how the code splits them.", None
    elif used >= min(rows - 1, NEARLY_ALL * rows):
        note, fit = "The code loaded the whole test file.", Fit.SAME
    else:
        note, fit = "The code only loaded a part of the test file.", Fit.DIFFERS
    return Condition(name=name, fit=fit or Fit.UNCONFIRMED, paper=None, run=run, note=note)
