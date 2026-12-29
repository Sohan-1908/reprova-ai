"""The experiment specification: the contract between planning, approval, code and reporting."""

import hashlib
import json
import re
import uuid
from enum import StrEnum
from typing import Annotated, Generic, Self, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

T = TypeVar("T")
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SpecModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Provenance(StrEnum):
    REPORTED = "reported"  # stated in the paper, with evidence
    ASSUMED = "assumed"  # chosen by us, with a rationale
    UNKNOWN = "unknown"  # not found; no value may be given, but `rationale` can say what was


class Sourced(SpecModel, Generic[T]):
    """A value that cannot exist without saying where it came from."""

    provenance: Provenance
    value: T | None = None
    evidence_ids: list[uuid.UUID] = []
    rationale: Text | None = None

    @model_validator(mode="after")
    def check_provenance(self) -> Self:
        if self.provenance is Provenance.UNKNOWN:
            if self.value is not None:
                raise ValueError("an unknown field cannot have a value")
            return self
        if self.value is None:
            raise ValueError(f"a {self.provenance} field needs a value")
        if self.provenance is Provenance.REPORTED and not self.evidence_ids:
            raise ValueError("a reported field needs evidence")
        if self.provenance is Provenance.ASSUMED and self.rationale is None:
            raise ValueError("an assumed field needs a rationale")
        return self


class Dataset(SpecModel):
    name: Sourced[Text]
    version: Sourced[Text]
    split: Sourced[Text]
    preprocessing: Sourced[list[Text]]


class Training(SpecModel):
    optimizer: Sourced[Text]
    learning_rate: Sourced[Annotated[float, Field(gt=0)]]
    batch_size: Sourced[Annotated[int, Field(gt=0)]]
    epochs: Sourced[Annotated[int, Field(gt=0)]]
    seed: Sourced[Annotated[int, Field(ge=0)]]
    other: dict[Text, Sourced[Text]] = {}


class TargetResult(SpecModel):
    """The single number from the paper that a run is compared with."""

    metric: Text
    unit: Text
    higher_is_better: bool
    reported_value: float
    evidence_ids: Annotated[list[uuid.UUID], Field(min_length=1)]
    protocol: Sourced[Text]
    # Absolute, in `unit`. Must be fixed before approval, so it cannot be fitted to the result.
    tolerance: Annotated[float, Field(ge=0)] | None = None


class ResourceLimits(SpecModel):
    cpus: Annotated[float, Field(gt=0)]
    memory_mb: Annotated[int, Field(gt=0)]
    timeout_seconds: Annotated[int, Field(gt=0)]


class ExperimentSpec(SpecModel):
    paper_id: uuid.UUID
    name: Text
    objective: Text
    dataset: Dataset
    architecture: Sourced[Text]
    implementation_steps: list[Text]
    training: Training
    target: TargetResult
    limits: ResourceLimits
    risks: list[Text] = []

    def content_hash(self) -> str:
        """Identifies the exact plan an approval applies to."""
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


def sourced_fields(spec: ExperimentSpec) -> dict[str, Sourced]:
    """Every value that says where it came from, by its path in the plan."""
    dataset, training = spec.dataset, spec.training
    return {
        "dataset.name": dataset.name,
        "dataset.version": dataset.version,
        "dataset.split": dataset.split,
        "dataset.preprocessing": dataset.preprocessing,
        "architecture": spec.architecture,
        "training.optimizer": training.optimizer,
        "training.learning_rate": training.learning_rate,
        "training.batch_size": training.batch_size,
        "training.epochs": training.epochs,
        "training.seed": training.seed,
        **{f"training.other.{name}": field for name, field in training.other.items()},
        "target.protocol": spec.target.protocol,
    }


def restates_result(name: str, value: str, metric: str, reported: float) -> bool:
    """Whether an extra "setting" is really the result itself, such as "accuracy on AG: 92.5"."""

    def words(text: str) -> set[str]:
        return set(re.findall(r"[a-z]+", text.lower())) - {"test", "rate", "the", "of", "on"}

    return bool(words(name) & words(metric)) and f"{reported:g}" in re.findall(
        r"\d+(?:\.\d+)?", value
    )


def _label(path: str) -> str:
    """training.batch_size is shown as "batch size", dataset.split as "dataset split"."""
    if path.startswith("training."):
        path = path.removeprefix("training.").removeprefix("other.")
    else:
        path = path.replace(".", " ")
    return path.replace("_", " ")


def approval_blockers(spec: ExperimentSpec) -> list[str]:
    """Reasons the plan cannot be approved yet. An empty list means it can."""
    blockers = []
    if spec.target.tolerance is None:
        blockers.append("Set a tolerance for the target result.")
    if not spec.implementation_steps:
        blockers.append("Add at least one implementation step.")
    blockers += [
        f"Decide the {_label(path)}: it was not found in the paper."
        for path, field in sourced_fields(spec).items()
        if field.provenance is Provenance.UNKNOWN
    ]
    return blockers
