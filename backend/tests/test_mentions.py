# ruff: noqa: F811 (pytest fixtures are used by naming them)
"""Finding other values of a setting in a paper. The texts are from real papers."""

import pytest
from sqlalchemy import select

from app.db.models import ChunkType, PaperChunk
from app.planning.mentions import in_text
from tests.test_planning import edit, get, key, paper_id, plan  # noqa: F401

RATE, BATCH, EPOCHS = "training.learning_rate", "training.batch_size", "training.epochs"


def values(path, text):
    return [found for found, _ in in_text(path, text)]


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        (RATE, "with a learning rate of 5e-5 and a batch size of 48.", [[5e-5]]),
        (BATCH, "with a learning rate of 5e-5 and a batch size of 48.", [[48]]),
        (
            RATE,
            "a learning rate selected on a validation set from {0.05, 0.1, 0.25}",
            [[0.05, 0.1, 0.25]],
        ),
        (
            RATE,
            "the best learning rate (among 5e-5, 4e-5, 3e-5, and 2e-5)",
            [[5e-5, 4e-5, 3e-5, 2e-5]],
        ),
        (RATE, "The learning rate starts from 0.1 and is divided by 10", [[0.1]]),
        (RATE, "learning rate warmup over the first 10,000 steps", []),
        (RATE, "with a linear learning rate schedule for 5 epochs", []),
        (RATE, "learning rates and beam size on the Section 22 development set", []),
        (RATE, "We tune the learning rate. In Section 3 we", []),
        (RATE, "Learning Rate | 5E-04 | 5E-04 | 4E-04", [[5e-4, 4e-4]]),
        (RATE, "Learning Rate Schedule | 1", []),
        (BATCH, "The minibatch size is also set to 128 similar to", [[128]]),
        (BATCH, "a mini-batch size of 16 images", [[16]]),
        (BATCH, "with a batch size of 32,000 words; BERT", []),
        (BATCH, "with a batch size of 1,024", [[1024]]),
        (BATCH, "Batch Size | - | 20 | 20 | 100", [[20, 100]]),
        (EPOCHS, "We run fastText for 5 epochs and compare", [[5]]),
        (EPOCHS, "trained for three epochs", [[3]]),
        (EPOCHS, "Number of epochs: 2, 3, 4", [[2, 3, 4]]),
        (EPOCHS, "# Epochs | 30 | 60 | 30", [[30, 60]]),
        (EPOCHS, "(a) after 10 epochs (b) the first three epochs", []),
        (EPOCHS, "around 12 hours per epoch", []),
    ],
)
def test_reading_settings(path, text, expected):
    assert values(path, text) == expected


def test_quotes_are_short_and_exact():
    text = "Another paragraph.\n\n" + "word " * 60 + "a batch size of 64 is used " + "word " * 60
    [(_, quote)] = in_text(BATCH, text)
    assert quote in text and "a batch size of 64 is used" in quote
    assert len(quote) < 230 and quote.startswith("word") and quote.endswith("word")
    table = "Method | LoRA\nBatch Size | 16 | 32\nEpochs | 3"
    assert [quote for _, quote in in_text(BATCH, table)] == ["Batch Size | 16 | 32"]


def test_the_plan_says_where_the_paper_gives_other_values(client, sessions, plan):
    """The plan has learning rate 0.25 and 5 epochs from the paper, and no batch size."""
    assert plan["mentions"] == {}
    with sessions() as db:
        chunk = db.scalars(
            select(PaperChunk).where(PaperChunk.content_type == ChunkType.PARAGRAPH)
        ).first()
        chunk.text += "\n\nElsewhere we train for 5 epochs with a batch size of 16."
        chunk.text += "\n\nThe large model used a learning rate of 0.1 for 20 epochs."
        reference = db.scalars(
            select(PaperChunk).where(PaperChunk.content_type == ChunkType.REFERENCE)
        ).first()
        reference.text += " A learning rate of 0.7"
        db.commit()
        chunk_id = str(chunk.id)
    found = get(client, plan["id"])
    seen = {path: [m["values"] for m in places] for path, places in found["mentions"].items()}
    assert seen == {RATE: [[0.1]], BATCH: [[16]], EPOCHS: [[20]]}
    assert found["mentions"][RATE][0]["chunk_id"] == chunk_id
    assert "learning rate of 0.1 for 20 epochs" in found["mentions"][RATE][0]["quote"]
    assert found["content_hash"] == plan["content_hash"]  # what was approved stays approved

    def other(spec):
        spec["training"]["epochs"] = {
            "provenance": "assumed",
            "value": 20,
            "evidence_ids": [],
            "rationale": "The large model",
        }

    changed = edit(client, plan, other).json()
    assert {5} == {n for m in changed["mentions"][EPOCHS] for n in m["values"]}
