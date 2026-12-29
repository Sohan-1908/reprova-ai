import uuid

import pytest
from pydantic import ValidationError

from app.schemas.experiment import ExperimentSpec, Sourced, approval_blockers

EVIDENCE = [str(uuid.uuid4())]


def reported(value):
    return {"provenance": "reported", "value": value, "evidence_ids": EVIDENCE}


def assumed(value):
    return {"provenance": "assumed", "value": value, "rationale": "Common default"}


def make_spec(**target):
    """Placeholder values for testing the schema; not taken from any paper."""
    return ExperimentSpec.model_validate(
        {
            "paper_id": str(uuid.uuid4()),
            "name": "example",
            "objective": "Check the schema",
            "dataset": {
                "name": reported("dataset"),
                "version": assumed("v1"),
                "split": reported("test"),
                "preprocessing": reported(["lowercase"]),
            },
            "architecture": reported("linear classifier"),
            "implementation_steps": ["Train the model"],
            "training": {
                "optimizer": reported("sgd"),
                "learning_rate": reported(0.1),
                "batch_size": assumed(1),
                "epochs": reported(5),
                "seed": assumed(0),
            },
            "target": {
                "metric": "accuracy",
                "unit": "percent",
                "higher_is_better": True,
                "reported_value": 50.0,
                "evidence_ids": EVIDENCE,
                "protocol": reported("held-out test set"),
                "tolerance": 1.0,
                **target,
            },
            "limits": {"cpus": 2, "memory_mb": 2048, "timeout_seconds": 600},
        }
    )


@pytest.mark.parametrize(
    "field",
    [
        {"provenance": "reported", "value": 0.1},
        {"provenance": "reported", "evidence_ids": EVIDENCE},
        {"provenance": "assumed", "value": 0.1},
        {"provenance": "assumed", "value": 0.1, "rationale": "  "},
        {"provenance": "unknown", "value": 0.1},
    ],
)
def test_values_without_honest_provenance_are_rejected(field):
    with pytest.raises(ValidationError):
        Sourced[float].model_validate(field)


def test_target_needs_evidence():
    with pytest.raises(ValidationError):
        make_spec(evidence_ids=[])


def test_complete_plan_can_be_approved():
    assert approval_blockers(make_spec()) == []


def test_missing_tolerance_and_unknowns_block_approval():
    spec = make_spec(tolerance=None)
    spec.training.batch_size = Sourced[int](provenance="unknown")
    spec.dataset.split = Sourced[str](provenance="unknown")
    spec.training.other["dim"] = Sourced[str](provenance="unknown")
    blockers = " ".join(approval_blockers(spec))
    assert all(
        word in blockers for word in ("tolerance", "the batch size", "the dataset split", "the dim")
    )


def test_hash_survives_a_round_trip_and_changes_with_any_edit():
    spec = make_spec()
    copy = ExperimentSpec.model_validate_json(spec.model_dump_json())
    assert copy.content_hash() == spec.content_hash()
    copy.target.tolerance = 2.0
    assert copy.content_hash() != spec.content_hash()
