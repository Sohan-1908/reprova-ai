"""The scores that were measured for this project, as recorded in evals/results.json."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import REPO_ROOT

router = APIRouter(tags=["evaluations"])
RESULTS = REPO_ROOT / "evals" / "results.json"


class EvaluationSection(BaseModel):
    id: str
    title: str
    question: str
    headline: str
    label: str
    date: str
    complete: bool
    by_script: bool  # false: copied by hand from the output of the command
    command: str | None
    method: str
    columns: list[str]
    rows: list[list[str]]
    notes: list[str]


class Evaluations(BaseModel):
    sections: list[EvaluationSection]


@router.get("/evaluations")
def get_evaluations() -> Evaluations:
    return Evaluations.model_validate_json(RESULTS.read_text("utf-8"))
