"""The planning agent, as a LangGraph workflow. Runs in the worker and keeps its place in Postgres.

    find results -> [user chooses the target] -> extract facts -> draft plan -> [user approves]

At a step in brackets the graph stops and the job ends. The user's decision is stored in the tables
and queues another job, which continues from the last checkpoint. Steps read the decision from the
tables, so running a job twice, or without a decision, changes nothing.
"""

import logging
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any, TypedDict

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from psycopg.rows import dict_row
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agents.loop import Step, short
from app.core.config import get_settings
from app.core.llm import LlmError
from app.db.models import Evidence, ExperimentPlan, Paper, PlanStatus, ReportedResult
from app.db.session import get_engine, get_sessionmaker
from app.planning import extract, service
from app.schemas.experiment import (
    Dataset,
    ExperimentSpec,
    Provenance,
    ResourceLimits,
    TargetResult,
    Training,
    label,
    restates_result,
)

log = logging.getLogger("reprova.planning")

CHECKPOINT_SCHEMA = "langgraph"  # its tables are managed by the library, not by Alembic
DEFAULT_CPUS = 2
MIN_MEMORY_MB = 1024


class PlanningError(Exception):
    """Planning failed. The message is shown to the user."""


class PlanDeleted(Exception):
    pass


class State(TypedDict, total=False):
    plan_id: str
    facts: dict[str, Any]  # extract.Facts as JSON


def _load(db: Session, state: State, *, lock: bool = False) -> ExperimentPlan:
    plan = db.get(ExperimentPlan, uuid.UUID(state["plan_id"]), with_for_update=lock)
    if plan is None:
        raise PlanDeleted
    return plan


def _target(db: Session, plan: ExperimentPlan) -> ReportedResult | None:
    return db.scalar(
        select(ReportedResult).where(ReportedResult.plan_id == plan.id, ReportedResult.chosen)
    )


def _did(plan: ExperimentPlan, tool: str, outcome: str) -> None:
    """Record a step, for the page of the plan."""
    step = Step(agent="planner", tool=tool, outcome=short(outcome))
    plan.steps = [*plan.steps, step.model_dump()]


def _add_evidence(db: Session, plan: ExperimentPlan, evidence: list[extract.Evidence]) -> None:
    db.add_all(Evidence(plan_id=plan.id, **item.model_dump()) for item in evidence)


def find_results(state: State) -> State:
    with get_sessionmaker()() as db:
        plan = _load(db, state)
        title = db.get_one(Paper, plan.paper_id).title
        queries = extract.result_queries(plan.goal)
        passages = extract.gather(db, plan.paper_id, queries, extract.result_budget())
    results = extract.find_results(plan.goal, title, passages)
    if not results:
        raise PlanningError(
            "No reported number for this goal was found in the paper. Start a new plan and name "
            "the method, dataset and metric as the paper does."
        )
    with get_sessionmaker()() as db:
        plan = _load(db, state, lock=True)
        if plan.status is not PlanStatus.FINDING:
            return {}
        db.execute(delete(ReportedResult).where(ReportedResult.plan_id == plan.id))
        db.execute(delete(Evidence).where(Evidence.plan_id == plan.id))
        for position, result in enumerate(results):
            _add_evidence(db, plan, result.evidence)
            db.add(
                ReportedResult(
                    plan_id=plan.id,
                    position=position,
                    evidence_ids=[str(e.id) for e in result.evidence],
                    **result.model_dump(exclude={"evidence"}),
                )
            )
        plan.model = get_settings().llm_model
        plan.status = PlanStatus.CHOOSING
        _did(
            plan,
            "find_results",
            f"read {len(passages)} passages; numbers that fit the goal: "
            + ", ".join(f"{r.value:g} ({r.method}, {r.dataset})" for r in results),
        )
        db.commit()
    return {}


def await_target(state: State) -> State:
    with get_sessionmaker()() as db:
        chosen = _target(db, _load(db, state)) is not None
    if not chosen:
        interrupt("choose the target")
    return {}


def extract_facts(state: State) -> State:
    with get_sessionmaker()() as db:
        plan = _load(db, state)
        title = db.get_one(Paper, plan.paper_id).title
        result = _target(db, plan)
        queries = extract.fact_queries(result)
        passages = extract.gather(db, plan.paper_id, queries, extract.fact_budget(), settings=True)
    facts = extract.find_facts(extract.describe(result), title, passages)
    missing = [label(path) for path, field in facts.fields.items() if field.value is None]
    found = len(facts.fields) + len(facts.other) - len(missing)
    with get_sessionmaker()() as db:
        _did(
            _load(db, state, lock=True),
            "extract_settings",
            f"read {len(passages)} passages; {found} settings with a confirmed quote; "
            f"not found: {', '.join(missing) or 'none'}",
        )
        db.commit()
    return {"facts": facts.model_dump(mode="json")}


def draft_plan(state: State) -> State:
    facts = extract.Facts.model_validate(state["facts"])
    with get_sessionmaker()() as db:
        plan = _load(db, state)
        target = _target(db, plan)
        queries = [f"Method and training of {target.method}", extract.describe(target)]
        passages = extract.gather(db, plan.paper_id, queries, extract.PLAN_PASSAGES)
    goal = f"{extract.describe(target)} (the user asked for: {plan.goal})"
    proposal, suggestions = extract.propose(goal, facts, passages)

    fields = {path: field.model_dump() for path, field in facts.fields.items()}
    fields["dataset.name"] = {
        "provenance": Provenance.REPORTED,
        "value": target.dataset,
        "evidence_ids": target.evidence_ids,
    }

    # The LLM sometimes lists the result among the settings.
    other = {
        name: field.model_dump()
        for name, field in facts.other.items()
        if not restates_result(name, field.value, target.metric, target.value)
    }

    def group(name: str) -> dict[str, Any]:
        prefix = f"{name}."
        return {p.removeprefix(prefix): f for p, f in fields.items() if p.startswith(prefix)}

    settings = get_settings()
    spec = ExperimentSpec(
        paper_id=plan.paper_id,
        name=f"{target.method} on {target.dataset}",
        objective=f"Reproduce the {extract.describe(target)}.",
        dataset=Dataset.model_validate(group("dataset")),
        architecture=fields["architecture"],
        implementation_steps=[step for step in proposal.steps if step.strip()],
        training=Training.model_validate(group("training") | {"other": other}),
        target=TargetResult(
            metric=target.metric,
            unit=target.unit,
            higher_is_better=target.higher_is_better,
            reported_value=target.value,
            evidence_ids=target.evidence_ids,
            protocol=fields["target.protocol"],
        ),
        limits=ResourceLimits(
            cpus=min(DEFAULT_CPUS, settings.sandbox_max_cpus),
            memory_mb=min(max(proposal.memory_mb, MIN_MEMORY_MB), settings.sandbox_max_memory_mb),
            timeout_seconds=min(
                max(proposal.minutes, 1) * 60, settings.sandbox_max_timeout_seconds
            ),
        ),
        risks=[risk for risk in proposal.risks if risk.strip()],
    )
    with get_sessionmaker()() as db:
        plan = _load(db, state, lock=True)
        if plan.status is not PlanStatus.DRAFTING:
            return {}
        _add_evidence(db, plan, facts.evidence)
        service.store_spec(plan, spec)
        plan.draft = plan.spec
        plan.suggestions = suggestions
        _did(
            plan,
            "draft_plan",
            f"{len(spec.implementation_steps)} steps, {len(spec.risks)} risks, "
            f"{len(suggestions)} suggested values for you to check",
        )
        plan.status = PlanStatus.REVIEW
        db.commit()
    return {}


def await_approval(state: State) -> State:
    with get_sessionmaker()() as db:
        approved = service.is_approved(db, _load(db, state))
    if not approved:
        interrupt("approve the plan")
    return {}


def build() -> StateGraph:
    graph = StateGraph(State)
    steps = [find_results, await_target, extract_facts, draft_plan, await_approval]
    for before, step in zip([START, *(s.__name__ for s in steps)], steps, strict=False):
        graph.add_node(step.__name__, step)
        graph.add_edge(before, step.__name__)
    graph.add_edge(steps[-1].__name__, END)  # app/experiments/projects.py takes over
    return graph


GRAPH = build()


@contextmanager
def checkpoints() -> Iterator[PostgresSaver]:
    url = get_engine().url.set(drivername="postgresql")
    with psycopg.connect(
        url.render_as_string(hide_password=False),
        options=f"-c search_path={CHECKPOINT_SCHEMA}",
        autocommit=True,
        row_factory=dict_row,
    ) as connection:
        saver = PostgresSaver(connection)
        saver.setup()  # creates or updates its tables
        yield saver


def _config(plan_id: uuid.UUID) -> dict[str, Any]:
    return {"configurable": {"thread_id": str(plan_id)}}


def advance(plan_id: uuid.UUID) -> None:
    """Run until the next decision that the user has not made yet."""
    with checkpoints() as saver:
        graph = GRAPH.compile(checkpointer=saver)
        config = _config(plan_id)
        started = bool(graph.get_state(config).values)
        graph.invoke(None if started else {"plan_id": str(plan_id)}, config, durability="sync")


def forget(plan_ids: Sequence[uuid.UUID]) -> None:
    """Delete the saved steps, which hold text from the paper."""
    if plan_ids:
        with checkpoints() as saver:
            for plan_id in plan_ids:
                saver.delete_thread(str(plan_id))


def advance_plan(payload: dict[str, Any]) -> None:
    """Job handler. Failures are recorded on the plan, where the user can retry them."""
    plan_id = uuid.UUID(payload["plan_id"])
    try:
        advance(plan_id)
    except PlanDeleted:
        pass
    except (PlanningError, LlmError) as exc:
        service.set_failed(plan_id, str(exc))
    except Exception:
        log.exception("could not plan %s", plan_id)
        service.set_failed(plan_id, "Unexpected error. See the worker log.")

    with get_sessionmaker()() as db:
        deleted = db.get(ExperimentPlan, plan_id) is None
    if deleted:
        forget([plan_id])
