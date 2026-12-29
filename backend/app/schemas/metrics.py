"""The metrics.json file an experiment must write to /output."""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)

    name: Label
    value: float
    unit: Label
    split: Label


class MetricsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metrics: Annotated[list[Metric], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def check_unique(self) -> Self:
        keys = [(metric.name, metric.split) for metric in self.metrics]
        if len(keys) != len(set(keys)):
            raise ValueError("each metric name and split may appear only once")
        return self
