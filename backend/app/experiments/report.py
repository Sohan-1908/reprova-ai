"""Compares a finished run with the paper and writes the reproducibility report.

The verdict follows fixed rules over recorded facts and the plan exactly as it was approved. The
critic in app/agents/critic.py can look for possible reasons. It cannot change the verdict.
"""

import logging
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.agents import coder
from app.db.models import (
    Approval,
    Decision,
    Evidence,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Paper,
    RunMetric,
    RunReport,
    RunStatus,
    Verdict,
)
from app.db.session import get_sessionmaker
from app.experiments import fairness, service
from app.experiments.fairness import Condition, Fit
from app.schemas.experiment import ExperimentSpec, Provenance, label, sourced_fields
from app.schemas.plan import EvidenceRead
from app.schemas.report import Explanation, OtherRun, Report, ReportSetting

log = logging.getLogger("reprova.report")

ACTIVE = (RunStatus.QUEUED, RunStatus.RUNNING)
OUTCOMES = {
    RunStatus.FAILED: "failed",
    RunStatus.TIMED_OUT: "ran out of time",
    RunStatus.OUT_OF_MEMORY: "ran out of memory",
    RunStatus.CANCELLED: "was cancelled",
}


def number(value: float) -> str:
    return f"{value:.6g}"


def points(unit: str) -> str:
    """The unit of a difference. 92 and 93 percent are 1 percentage point apart."""
    return "percentage points" if unit.strip().lower() in ("percent", "%") else unit


def judge(
    *,
    run_status: RunStatus,
    measured: float | None,
    reported: float,
    unit: str,
    higher_is_better: bool,
    tolerance: float,
    leaks: list[str],
    unread: list[str],
    conditions: Sequence[Condition] = (),
) -> tuple[Verdict, list[str]]:
    """The only place that decides whether a result counts as reproduced."""
    if measured is None:
        outcome = OUTCOMES.get(run_status, "did not record the metric of the plan")
        return Verdict.INCONCLUSIVE, [f"The run {outcome}, so there is nothing to compare."]
    if leaks:
        return Verdict.INCONCLUSIVE, [
            f"The number that the paper reports appears in {', '.join(leaks)}, so the code may "
            "return it instead of measuring it."
        ]
    if unlike := [item for item in conditions if item.fit is Fit.DIFFERS]:
        return Verdict.INCONCLUSIVE, [
            "This is not a fair comparison with the paper. "
            + " ".join(f"{item.name}: {item.run}. {item.note}" for item in unlike)
        ]
    changed = [item.name.lower() for item in conditions if item.fit is Fit.CHANGED]
    difference = measured - reported
    unit = points(unit)
    size = f"{abs(difference):.4g} {unit}"
    # Rounding keeps 91.5 inside 92.5 plus or minus 1, whatever the floating point says.
    if round(abs(difference) - tolerance, 9) > 0:
        better = (difference > 0) == higher_is_better
        reasons = [
            f"The result is {size} {'better' if better else 'worse'} than the paper reports. "
            f"That is outside the tolerance of {number(tolerance)} {unit}."
        ]
        if changed:
            reasons.append(
                f"The plan does not follow what was found in the paper on: {', '.join(changed)}. "
                "That alone could explain a difference."
            )
        return Verdict.NOT_REPRODUCED, reasons
    reasons = [
        f"The result differs from the paper by {size}, which is within the tolerance of "
        f"{number(tolerance)} {unit}."
    ]
    if unread:
        reasons.append(
            f"The code never reads these settings of the plan: {', '.join(unread)}. "
            "Part of the plan may not have been followed."
        )
    if changed:
        reasons.append(
            f"The plan does not follow what was found in the paper on: {', '.join(changed)}. So "
            "the two numbers may not measure the same thing."
        )
    if unread or changed:
        return Verdict.PARTIALLY_REPRODUCED, reasons
    return Verdict.REPRODUCED, reasons


def approved_plan(db: Session, project: GeneratedProject) -> Approval:
    """The plan the code was written for. The plan itself may have been edited since."""
    return db.scalars(
        select(Approval)
        .where(
            Approval.plan_id == project.plan_id,
            Approval.content_hash == project.plan_hash,
            Approval.decision == Decision.APPROVED,
            Approval.created_at <= project.created_at,
        )
        .order_by(Approval.created_at.desc())
        .limit(1)
    ).one()


def _same_result(db: Session, spec: ExperimentSpec, but: uuid.UUID) -> list[ExperimentRun]:
    """Other runs that tried to reproduce the same number of this paper, also with other plans."""
    query = (
        select(ExperimentRun, GeneratedProject)
        .join(GeneratedProject, ExperimentRun.project_id == GeneratedProject.id)
        .join(ExperimentPlan)
        .where(ExperimentPlan.paper_id == spec.paper_id, ExperimentRun.id != but)
        .order_by(ExperimentRun.created_at)
    )

    def key(plan: ExperimentSpec) -> tuple:
        return plan.name, plan.target.metric, plan.target.unit, plan.target.reported_value

    return [
        run
        for run, project in db.execute(query)
        if key(ExperimentSpec.model_validate(approved_plan(db, project).spec)) == key(spec)
    ]


def _tolerance(db: Session, spec: ExperimentSpec, run: ExperimentRun, approved: datetime) -> float:
    """The planned tolerance, or a stricter one that was in force when a result was first known."""
    allowed = [spec.target.tolerance or 0.0]
    for other in _same_result(db, spec, run.id):
        report = db.get(RunReport, other.id)
        if (
            report is not None
            and report.content["measured_value"] is not None
            and other.finished_at < approved
        ):
            allowed.append(report.content["tolerance"])
    return min(allowed)


def code_that_ran(run: ExperimentRun) -> dict[str, str]:
    """The snapshot of the run, not the project, which may have been edited since."""
    folder = service.run_dir(run.id) / "code"
    return {
        name: (folder / name).read_text("utf-8")
        for name in coder.WRITTEN
        if (folder / name).is_file()
    }


def _build(db: Session, run: ExperimentRun) -> Report:
    project = db.get_one(GeneratedProject, run.project_id)
    approval = approved_plan(db, project)
    spec = ExperimentSpec.model_validate(approval.spec)
    paper = db.get_one(Paper, spec.paper_id)
    target = spec.target
    found = {
        item.id: EvidenceRead.model_validate(item)
        for item in db.scalars(select(Evidence).where(Evidence.plan_id == project.plan_id))
    }

    def quotes(ids: list[uuid.UUID]) -> list[EvidenceRead]:
        return [found[id] for id in ids if id in found]

    measured = None
    if run.status is RunStatus.COMPLETED:
        measured = db.scalar(
            select(RunMetric.value).where(
                RunMetric.run_id == run.id,
                RunMetric.name == target.metric[:100].strip(),
                RunMetric.unit == target.unit[:100].strip(),
                RunMetric.split == "test",
            )
        )
    files = code_that_ran(run)
    complete = len(files) == len(coder.WRITTEN)
    unread = coder.unused_settings(spec, files) if complete else []
    leaks = coder.mentions_result(spec, files) if coder.is_distinctive(spec) else []
    tolerance = _tolerance(db, spec, run, approval.created_at)
    planned = target.tolerance or 0.0
    draft = db.get_one(ExperimentPlan, project.plan_id).draft
    conditions = fairness.conditions(
        ExperimentSpec.model_validate(draft or approval.spec), spec, run.data, _facts(run)
    )

    verdict, reasons = judge(
        run_status=run.status,
        measured=measured,
        reported=target.reported_value,
        unit=target.unit,
        higher_is_better=target.higher_is_better,
        tolerance=tolerance,
        leaks=leaks,
        unread=unread,
        conditions=conditions,
    )
    if tolerance < planned:
        reasons.append(
            f"The plan allows {number(planned)} {points(target.unit)}, but it was approved after "
            f"an earlier run had shown a result. The tolerance from before, {number(tolerance)}, "
            "counts."
        )
    difference = None if measured is None else measured - target.reported_value
    relative = None
    if difference is not None and target.reported_value != 0:
        relative = 100 * difference / abs(target.reported_value)
    return Report(
        name=spec.name,
        paper_id=paper.id,
        paper_title=paper.title,
        paper_source=paper.source_url or paper.file_name,
        verdict=verdict,
        reasons=reasons,
        metric=target.metric,
        unit=target.unit,
        higher_is_better=target.higher_is_better,
        reported_value=target.reported_value,
        evidence=quotes(target.evidence_ids),
        measured_value=measured,
        difference=difference,
        relative_difference=relative,
        tolerance=tolerance,
        planned_tolerance=planned,
        conditions=conditions,
        settings=[
            ReportSetting(
                path=path,
                label=label(path),
                value=field.value,
                provenance=field.provenance,
                rationale=field.rationale,
                evidence=quotes(field.evidence_ids),
            )
            for path, field in sourced_fields(spec).items()
        ],
        unread_settings=unread,
        choices=project.choices,
        limitations=_limitations(spec, run, project),
        run_status=run.status,
        run_error=run.error,
        started_at=run.started_at,
        finished_at=run.finished_at,
        model=project.model,
        edited_files=run.edited_files,
        code_hash=run.code_hash,
        approved_hash=run.approved_hash,
        data=run.data,
        limits=run.limits,
        environment=run.environment,
    )


def _facts(run: ExperimentRun) -> dict[str, float]:
    path = service.run_dir(run.id) / "artifacts" / "timing.json"
    return fairness.read_facts(path.read_bytes() if path.is_file() else None)


def _limitations(spec: ExperimentSpec, run: ExperimentRun, project: GeneratedProject) -> list[str]:
    limits = [
        "This is one run with one random seed. How much the result varies between seeds was not "
        "measured.",
        "The code and its tests were written by the same AI, and nobody has compared them with "
        "the authors' code.",
    ]
    if spec.target.protocol.provenance is not Provenance.REPORTED:
        limits.insert(
            0,
            "How the paper measured this result was not found in it. The comparison assumes: "
            f"{spec.target.protocol.value}.",
        )
    if project.change:
        limits.append(
            "This code was changed after an earlier run had measured "
            f"{number(project.change['measured'])} {spec.target.unit}: "
            f"{project.change['change']['title']}. So this is not an independent first attempt."
        )
    if run.resumed:
        limits.append(
            "This run continued from the checkpoint of an earlier one, which was stopped after "
            f"{run.resumed['seconds']:.0f} seconds. If the code does not save everything that "
            "matters, the result can differ from a run in one go."
        )
    if run.data is not None:
        limits.append(
            f"The data is “{run.data['name']}”. Whether the authors used exactly this version was "
            "not checked."
        )
    return limits


def ensure_report(db: Session, run: ExperimentRun) -> RunReport:
    """The stored report, written now if the worker did not get to it. Commits."""
    report = db.get(RunReport, run.id)
    if report is None:
        content = _build(db, run)
        db.execute(
            insert(RunReport)
            .values(run_id=run.id, verdict=content.verdict, content=content.model_dump(mode="json"))
            .on_conflict_do_nothing()
        )
        db.commit()
        report = db.get_one(RunReport, run.id)
    return report


def write_report(run_id: uuid.UUID) -> None:
    """Called by the worker when a run has ended. A problem here must not touch the run."""
    try:
        with get_sessionmaker()() as db:
            run = db.get(ExperimentRun, run_id)
            if run is not None and run.project_id is not None and run.status not in ACTIVE:
                ensure_report(db, run)
    except Exception:
        log.exception("could not write the report of run %s", run_id)


def other_runs(db: Session, run: ExperimentRun) -> list[OtherRun]:
    project = db.get_one(GeneratedProject, run.project_id)
    spec = ExperimentSpec.model_validate(approved_plan(db, project).spec)
    found = []
    for other in _same_result(db, spec, run.id):
        report = db.get(RunReport, other.id)
        found.append(
            OtherRun(
                id=other.id,
                status=other.status,
                verdict=report and report.verdict,
                measured_value=report and report.content["measured_value"],
                created_at=other.created_at,
            )
        )
    return found


TITLES = {
    Verdict.REPRODUCED: "Reproduced under the stated conditions",
    Verdict.PARTIALLY_REPRODUCED: "Partially reproduced",
    Verdict.NOT_REPRODUCED: "Not reproduced",
    Verdict.INCONCLUSIVE: "Inconclusive",
}


FITS = {
    Fit.SAME: "Same",
    Fit.UNCONFIRMED: "Not confirmed",
    Fit.CHANGED: "Changed in the plan",
    Fit.DIFFERS: "Different",
}


def markdown(
    run_id: uuid.UUID, report: Report, explanation: Explanation | None, others: list[OtherRun]
) -> str:
    """The report as a file. Text from the paper or an LLM cannot break out of its line."""

    def line(value: Any) -> str:
        text = "; ".join(map(str, value)) if isinstance(value, list) else str(value)
        text = " ".join(text.split())
        for sign in "\\`*_[]<>|#":
            text = text.replace(sign, f"\\{sign}")
        return text

    def value(amount: float | None) -> str:
        return "none" if amount is None else f"{number(amount)} {line(report.unit)}"

    def bullets(items: list[str]) -> list[str]:
        return [f"- {line(item)}" for item in items] or ["- None"]

    def table(head: list[str], rows: list[list[Any]]) -> list[str]:
        cells = [head, ["---"] * len(head), *[[line(cell) for cell in row] for row in rows]]
        return ["| " + " | ".join(row) + " |" for row in cells]

    def named(detail: Any) -> str:
        if isinstance(detail, dict):
            return ", ".join(f"{name} {version}" for name, version in detail.items())
        return str(detail)

    def origin(item: ReportSetting) -> str:
        if item.provenance is Provenance.REPORTED:
            pages = sorted({quote.page for quote in item.evidence})
            return "Paper" + (f", page {', '.join(map(str, pages))}" if pages else "")
        return f"Assumption: {item.rationale}"

    difference = value(report.difference)
    if report.difference is not None and report.relative_difference is not None:
        difference = f"{report.difference:+.4g} {line(points(report.unit))}"
        difference += f" ({report.relative_difference:+.2f}% of the reported value)"
    seconds = None
    if report.started_at and report.finished_at:
        seconds = round((report.finished_at - report.started_at).total_seconds())
    changed = f"; changed by the user: {', '.join(report.edited_files)}"
    parts = [
        f"# Reproducibility report: {line(report.name)}",
        "",
        f"**{TITLES[report.verdict]}**",
        "",
        *bullets(report.reasons),
        "",
        "The verdict follows fixed rules. No AI took part in it.",
        "",
        "## Comparison",
        "",
        *table(
            ["", "Value"],
            [
                ["Paper", line(report.paper_title or "Untitled")],
                ["Source", report.paper_source or "unknown"],
                ["Metric", report.metric],
            ],
        ),
        f"| Reported by the paper | {value(report.reported_value)} |",
        f"| Measured by this run | {value(report.measured_value)} |",
        f"| Difference | {difference} |",
        f"| Tolerance, fixed before the result | {number(report.tolerance)} "
        f"{line(points(report.unit))} |",
        "",
        *(
            [
                "Is the comparison fair?",
                "",
                *table(
                    ["", "In the paper", "In this run", "Result"],
                    [
                        [c.name, c.paper or "not found", c.run, f"{FITS[c.fit]}. {c.note}"]
                        for c in report.conditions
                    ],
                ),
                "",
            ]
            if report.conditions
            else []
        ),
        "Where the paper says it:",
        "",
        *[f"> Page {item.page}: “{line(item.quote)}”" for item in report.evidence],
        "",
        "## Conditions",
        "",
        *table(
            ["Setting", "Value", "From"],
            [[item.label, item.value, origin(item)] for item in report.settings],
        ),
        "",
        "Choices the AI listed while writing the code:",
        "",
        *bullets(report.choices),
        "",
        "## Limitations",
        "",
        *bullets(report.limitations),
        "",
    ]
    if explanation:
        parts += [
            "## Possible reasons for the difference",
            "",
            f"Hypotheses by {line(explanation.model)}, not findings.",
            "",
        ]
        for item in explanation.reasons:
            parts += [
                f"- {line(item.text)}",
                f"  - Based on: {line(' / '.join(item.facts))}",
                f"  - To check: {line(item.check)}",
            ]
        parts.append("")
        if change := explanation.change:
            pages = sorted({item.page for item in change.evidence})
            parts += [
                f"Proposed next change: {line(change.title)}",
                "",
                f"- What: {line(change.instruction)}",
                f"- Why: {line(change.because)}"
                + (f" (paper, page {', '.join(map(str, pages))})" if pages else ""),
                "",
            ]
    if others:
        parts += [
            "## Other runs for the same result",
            "",
            *table(
                ["Run", "Measured", "Verdict"],
                [
                    [
                        other.id,
                        value(other.measured_value),
                        TITLES[other.verdict] if other.verdict else other.status.value,
                    ]
                    for other in others
                ],
            ),
            "",
        ]
    parts += [
        "## Record",
        "",
        *table(
            ["", ""],
            [
                ["Run", run_id],
                [
                    "Finished",
                    f"{report.finished_at:%Y-%m-%d %H:%M} UTC" if report.finished_at else "no",
                ],
                ["Duration", "unknown" if seconds is None else f"{seconds} seconds"],
                [
                    "Code",
                    f"written by {report.model}" + (changed if report.edited_files else ""),
                ],
                ["Code hash", report.code_hash],
                *(
                    [f"Data, {file['name']}", f"SHA-256 {file['sha256']}, {file['rows']} rows"]
                    for file in (report.data or {}).get("files", [])
                ),
                [
                    "Limits",
                    f"{report.limits.cpus:g} CPUs, {report.limits.memory_mb} MB, "
                    f"{report.limits.timeout_seconds} seconds",
                ],
                *(
                    [name.replace("_", " "), named(detail)]
                    for name, detail in (report.environment or {}).items()
                ),
            ],
        ),
        "",
    ]
    return "\n".join(parts)
