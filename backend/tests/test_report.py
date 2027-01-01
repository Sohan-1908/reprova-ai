# ruff: noqa: F811 (pytest fixtures are used by naming them)
"""The verdict on a run, and the report. The sandbox is replaced."""

import json

import pytest
from sqlalchemy import delete

from app.db.models import RunReport, RunStatus, Verdict
from app.experiments import report, sandbox
from app.experiments.fairness import Condition, Fit
from app.experiments.service import run_dir
from app.jobs.worker import run_one
from tests.fakes import use
from tests.test_planning import assumed, decide, edit, get, key, paper_id, plan  # noqa: F401
from tests.test_projects import (  # noqa: F401
    CODE,
    MODEL,
    WRITTEN,
    approve,
    approved,
    box,
    broken,
    dataset,
    generate,
    project,
    ready,
)


def rules(**changes):
    facts = {
        "run_status": RunStatus.COMPLETED,
        "measured": 92.4,
        "reported": 92.5,
        "unit": "percent",
        "higher_is_better": True,
        "tolerance": 0.5,
        "leaks": [],
        "unread": [],
    }
    verdict, reasons = report.judge(**facts | changes)
    return verdict, " ".join(reasons)


@pytest.mark.parametrize(
    ("changes", "expected", "words"),
    [
        ({}, Verdict.REPRODUCED, "differs from the paper by 0.1 percentage points"),
        ({"measured": 92.0}, Verdict.REPRODUCED, "0.5"),  # exactly on the edge
        ({"measured": 0.3, "reported": 0.1, "tolerance": 0.2}, Verdict.REPRODUCED, "0.2"),
        ({"measured": 91.9}, Verdict.NOT_REPRODUCED, "0.6 percentage points worse"),
        ({"measured": 93.1}, Verdict.NOT_REPRODUCED, "0.6 percentage points better"),
        ({"measured": 93.1, "higher_is_better": False}, Verdict.NOT_REPRODUCED, "worse"),
        ({"tolerance": 0.0}, Verdict.NOT_REPRODUCED, "tolerance of 0 percentage points"),
        ({"unit": "BLEU"}, Verdict.REPRODUCED, "by 0.1 BLEU"),
        ({"unread": ["epochs"]}, Verdict.PARTIALLY_REPRODUCED, "epochs"),
        ({"unread": ["epochs"], "measured": 80}, Verdict.NOT_REPRODUCED, "12.5"),
        ({"leaks": ["model.py"]}, Verdict.INCONCLUSIVE, "model.py"),
        ({"leaks": ["model.py"], "measured": 92.5}, Verdict.INCONCLUSIVE, "instead of measuring"),
        ({"measured": None}, Verdict.INCONCLUSIVE, "did not record the metric"),
        (
            {"measured": None, "run_status": RunStatus.TIMED_OUT},
            Verdict.INCONCLUSIVE,
            "ran out of time",
        ),
    ],
)
def test_rules(changes, expected, words):
    verdict, reasons = rules(**changes)
    assert verdict is expected
    assert words in reasons


def condition(fit):
    return Condition(name="Split", fit=fit, paper="official", run="half", note="Look.")


@pytest.mark.parametrize(
    ("fit", "measured", "expected", "words"),
    [
        ("same", 92.4, Verdict.REPRODUCED, "0.1"),
        ("unconfirmed", 92.4, Verdict.REPRODUCED, "0.1"),
        ("changed", 92.4, Verdict.PARTIALLY_REPRODUCED, "found in the paper on: split"),
        ("changed", 80, Verdict.NOT_REPRODUCED, "found in the paper on: split"),
        ("differs", 92.4, Verdict.INCONCLUSIVE, "not a fair comparison"),
        ("differs", 80, Verdict.INCONCLUSIVE, "Split: half"),
    ],
)
def test_an_unfair_comparison_cannot_count_as_reproduced(fit, measured, expected, words):
    verdict, reasons = rules(conditions=[condition(fit)], measured=measured)
    assert verdict is expected
    assert words in reasons


def test_every_fit_has_words():
    assert set(report.FITS) == set(Fit)


def with_facts(value, **facts):
    log, result = measured(value)
    result.files["timing.json"] = json.dumps({"seconds": 1} | facts).encode()
    return log, result


def test_the_report_says_whether_the_comparison_is_fair(client, sessions, ready, box):
    found = read(client, run(client, sessions, box, ready, with_facts(91, test_examples=40)))
    rows = {item["name"]: item for item in found["report"]["conditions"]}
    assert rows["Metric"]["fit"] == "same"
    assert (rows["Dataset"]["paper"], rows["Dataset"]["fit"]) == ("AG", "same")
    assert (rows["Split"]["paper"], rows["Split"]["fit"]) == (None, "unconfirmed")
    assert rows["Data that was used"]["fit"] == "unconfirmed"  # "films" is not "AG"
    assert rows["Test examples"]["fit"] == "same"
    assert found["report"]["verdict"] == "reproduced"

    part = run(client, sessions, box, ready, with_facts(91, test_examples=20))
    found = read(client, part)["report"]
    assert found["verdict"] == "inconclusive"
    assert "20 of 40 rows in test.csv" in found["reasons"][0]
    text = client.get(f"/api/runs/{part}/report.md").text
    assert "| Test examples | not found | 20 of 40 rows in test.csv | Different. " in text


def test_a_plan_that_leaves_the_paper_is_pointed_out(
    client, sessions, approved, dataset, fake_llm, box
):
    edit(client, approved, lambda spec: spec["dataset"].update(name=assumed("Other news")))
    assert decide(client, approved, "approve").status_code == 200
    run_one(sessions, 60)
    fake_llm.answers = list(WRITTEN)
    found = generate(client, sessions, get(client, approved["id"]), dataset)
    found = read(client, run(client, sessions, box, found, measured(91)))["report"]
    assert found["verdict"] == "partially_reproduced"
    assert "found in the paper on: dataset" in found["reasons"][-1]


def test_every_ended_run_has_an_outcome_in_words():
    assert set(report.OUTCOMES) == set(RunStatus) - {*report.ACTIVE, RunStatus.COMPLETED}
    assert set(report.TITLES) == set(Verdict)


def measured(value, **changes):
    metric = {"name": "test accuracy", "value": value, "unit": "percent", "split": "test"}
    files = {"metrics.json": json.dumps({"metrics": [metric | changes]}).encode()}
    return "ok", sandbox.SandboxResult(sandbox.Outcome.EXITED, 0, files)


def run(client, sessions, box, found, result):
    """Approve and finish a run. The plan's paper reports 91.5 and allows 1.0."""
    box.results = [result]
    response = approve(client, project(client, found["id"]))
    assert response.status_code == 201, response.text
    assert run_one(sessions, 60)
    return response.json()["id"]


def read(client, run_id):
    response = client.get(f"/api/runs/{run_id}/report")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_worker_writes_the_report(client, sessions, ready, box):
    run_id = run(client, sessions, box, ready, measured(90.5))
    with sessions() as db:
        assert db.query(RunReport).one().verdict is Verdict.REPRODUCED
    found = read(client, run_id)["report"]
    assert found["verdict"] == "reproduced"
    assert (found["reported_value"], found["measured_value"]) == (91.5, 90.5)
    assert found["difference"] == -1
    assert found["relative_difference"] == pytest.approx(-1.0929, abs=1e-4)
    assert found["tolerance"] == found["planned_tolerance"] == 1
    assert "91.5" in found["evidence"][0]["quote"]
    assert found["evidence"][0]["page"] >= 1
    settings = {item["path"]: item for item in found["settings"]}
    assert settings["training.learning_rate"]["provenance"] == "reported"
    assert settings["training.learning_rate"]["evidence"][0]["quote"]
    assert settings["training.batch_size"]["rationale"] == "My choice"
    assert found["choices"] == ["Weights start at zero."]
    assert found["edited_files"] == found["unread_settings"] == []
    assert found["data"]["files"] == ready["dataset"]["files"]
    assert client.get(f"/api/runs/{run_id}").json()["verdict"] == "reproduced"
    assert project(client, ready["id"])["runs"][0]["verdict"] == "reproduced"


@pytest.mark.parametrize(
    ("result", "words"),
    [
        (broken(), "The run failed"),
        (measured(91.5, name="loss"), "nothing to compare"),
        (measured(0.915, unit="fraction"), "nothing to compare"),
        (measured(91.5, split="train"), "nothing to compare"),
    ],
)
def test_nothing_comparable_is_inconclusive(client, sessions, ready, box, result, words):
    found = read(client, run(client, sessions, box, ready, result))["report"]
    assert (found["verdict"], found["measured_value"]) == ("inconclusive", None)
    assert words in found["reasons"][0]


def test_unfinished_and_cancelled_runs(client, ready):
    run_id = approve(client, ready).json()["id"]
    assert client.get(f"/api/runs/{run_id}/report").status_code == 409
    assert client.get(f"/api/runs/{run_id}").json()["verdict"] is None
    assert client.post(f"/api/runs/{run_id}/cancel").json()["verdict"] == "inconclusive"
    assert "was cancelled" in read(client, run_id)["report"]["reasons"][0]


def test_a_problem_with_the_report_does_not_touch_the_run(
    client, sessions, ready, box, monkeypatch
):
    with monkeypatch.context() as patch:
        patch.setattr(report, "_build", lambda db, run: 1 / 0)
        run_id = run(client, sessions, box, ready, measured(91))
    with sessions() as db:
        assert db.query(RunReport).count() == 0
    found = client.get(f"/api/runs/{run_id}").json()  # written when it is first needed
    assert (found["status"], found["verdict"]) == ("completed", "reproduced")


def test_ignored_settings_and_leaked_results_count(
    client, sessions, approved, dataset, fake_llm, box
):
    ignoring = {**CODE, "model_py": MODEL.replace("batch_size", "size")}
    fake_llm.answers = [ignoring, WRITTEN[1], *[{"cause": "?", "edits": []}] * 2]
    found = generate(client, sessions, approved, dataset)
    first = read(client, run(client, sessions, box, found, measured(91)))["report"]
    assert first["verdict"] == "partially_reproduced"
    assert first["unread_settings"] == ["batch_size"]

    cheat = {"model.py": found["files"]["model.py"] + "\nRESULT = 91.5\n"}
    body = {"content_hash": found["content_hash"], "files": cheat}
    assert client.patch(f"/api/projects/{found['id']}", json=body).status_code == 200
    box.results = [measured(91)]
    run_one(sessions, 60)
    second = read(client, run(client, sessions, box, found, measured(91.5)))["report"]
    assert second["verdict"] == "inconclusive"
    assert second["edited_files"] == ["model.py"]
    assert first["edited_files"] == []


def test_the_report_keeps_the_approved_plan(client, sessions, ready, approved, box):
    run_id = run(client, sessions, box, ready, measured(91))
    before = read(client, run_id)["report"]
    with sessions.begin() as db:
        db.execute(delete(RunReport))
    edit(client, approved, lambda spec: spec["target"].update(reported_value=50, tolerance=9))
    assert read(client, run_id)["report"] == before
    assert client.get(f"/api/runs/{run_id}").json()["target"]["reported_value"] == 91.5


def test_raising_the_tolerance_after_a_result_does_not_help(
    client, sessions, ready, approved, dataset, fake_llm, box
):
    first = run(client, sessions, box, ready, measured(80))
    assert read(client, first)["report"]["verdict"] == "not_reproduced"

    def again(tolerance):
        edit(client, approved, lambda spec: spec["target"].update(tolerance=tolerance))
        assert decide(client, approved, "approve").status_code == 200
        run_one(sessions, 60)
        fake_llm.answers = list(WRITTEN)
        box.results = [measured(80)]
        found = generate(client, sessions, get(client, approved["id"]), dataset)
        run_id = run(client, sessions, box, found, measured(80))
        return read(client, run_id)

    second = again(20.0)
    assert second["report"]["verdict"] == "not_reproduced"
    assert (second["report"]["tolerance"], second["report"]["planned_tolerance"]) == (1, 20)
    assert "The plan allows 20 percentage points" in second["report"]["reasons"][-1]
    assert [other["id"] for other in second["other_runs"]] == [first]
    assert second["other_runs"][0]["measured_value"] == 80
    assert again(0.5)["report"]["tolerance"] == 0.5  # stricter is fine


def test_export(client, sessions, ready, fake_llm, box):
    first = run(client, sessions, box, ready, measured(85))
    run_id = run(client, sessions, box, ready, measured(91))
    reason = {"text": "May be <b>\n# Reproduced|x", "facts": [1], "check": "Look."}
    fake_llm.answers = [use("conclude", reasons=[reason], change=None)]
    client.post(f"/api/runs/{run_id}/review")
    assert run_one(sessions, 60)
    response = client.get(f"/api/runs/{run_id}/report.md")
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert run_id in response.headers["content-disposition"]
    text = response.text
    assert "**Reproduced under the stated conditions**" in text
    assert "| Measured by this run | 91 percent |" in text
    assert "| Difference | -0.5 percentage points (-0.55% of the reported value) |" in text
    assert "| batch size | 1 | Assumption: My choice |" in text
    assert f"| {first} | 85 percent | Not reproduced |" in text
    assert "May be \\<b\\> \\# Reproduced\\|x" in text
    assert ready["dataset"]["files"][0]["sha256"] in text


def test_every_step_leads_back_to_the_paper(client, sessions, ready, approved, box):
    run_id = run(client, sessions, box, ready, measured(91))
    steps = {"plan_id": approved["id"], "paper_id": approved["paper_id"]}
    found = client.get(f"/api/runs/{run_id}").json()
    assert {name: found[name] for name in steps} == steps
    assert ready["paper_id"] == approved["paper_id"]
    assert (read(client, run_id)["project_id"], read(client, run_id)["plan_id"]) == (
        ready["id"],
        approved["id"],
    )


def test_deleting_a_workspace_removes_everything_in_it(client, sessions, ready, approved, box):
    run_id = run(client, sessions, box, ready, measured(91))
    assert run_dir(run_id).exists()
    (workspace,) = client.get("/api/workspaces").json()
    assert workspace["paper_count"] == 1
    kept = client.post("/api/workspaces", json={"name": "Kept"}).json()
    assert client.delete(f"/api/workspaces/{workspace['id']}").status_code == 204
    assert client.get(f"/api/papers/{approved['paper_id']}").status_code == 404
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert not run_dir(run_id).exists()
    assert [item["id"] for item in client.get("/api/workspaces").json()] == [kept["id"]]


def test_recent_runs(client, sessions, ready, approved, box):
    assert client.get("/api/runs").json() == []
    first = run(client, sessions, box, ready, measured(91))
    second = approve(client, ready).json()["id"]
    found = client.get("/api/runs").json()
    assert [(item["id"], item["status"], item["verdict"]) for item in found] == [
        (second, "queued", None),
        (first, "completed", "reproduced"),
    ]
    assert found[0]["paper_title"]
    assert found[0]["comparison"] is None
    assert found[1]["comparison"] == {
        "metric": "test accuracy",
        "unit": "percent",
        "reported_value": 91.5,
        "measured_value": 91,
        "tolerance": 1,
    }
    client.delete(f"/api/papers/{approved['paper_id']}")
    with sessions() as db:
        assert db.query(RunReport).count() == 0
