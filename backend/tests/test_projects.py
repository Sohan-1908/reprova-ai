# ruff: noqa: F811 (pytest fixtures are used by naming them)
"""From an approved plan to a finished run. The LLM is replaced; one test uses the real sandbox."""

import io
import json
import re

import pytest
from sqlalchemy import select, update

from app.agents import coder
from app.core.llm import LlmError
from app.db.models import (
    Dataset,
    ExperimentRun,
    GeneratedProject,
    Job,
    JobStatus,
    ProjectStatus,
    RunStatus,
)
from app.experiments import datasets, projects, sandbox
from app.experiments.fairness import read_facts
from app.experiments.service import run_dir
from app.jobs import queue
from app.jobs.worker import HANDLERS, RUNS, run_one
from tests.test_planning import assumed, decide, edit, get, key, paper_id, plan, resolve  # noqa: F401

DATA = '''"""Rows of "label","text"."""

import csv


def _read(path):
    with open(path, encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file))
    if any(len(row) != 2 for row in rows):
        raise ValueError("expected a label and a text")
    return [(label, text.lower().split()) for label, text in rows]


def load(data_dir, config):
    return _read(data_dir / "train.csv"), _read(data_dir / "test.csv")
'''
MODEL = '''"""A perceptron."""

from collections import defaultdict


def train(train, config):
    training = config["training"]
    print("batch size", training["batch_size"])
    weights = defaultdict(float)
    for _ in range(training["epochs"]):
        for label, words in train:
            sign = 1 if label == "good" else -1
            if sign * sum(weights[word] for word in words) <= 0:
                for word in words:
                    weights[word] += training["learning_rate"] * sign
    return dict(weights)


def evaluate(model, test, config):
    right = sum(
        (sum(model.get(word, 0) for word in words) > 0) == (label == "good")
        for label, words in test
    )
    return 100 * right / len(test)
'''
TESTS = """import unittest

import model


class TestMetric(unittest.TestCase):
    def test_half(self):
        test = [("good", ["a"]), ("bad", ["a"])]
        self.assertEqual(model.evaluate({"a": 1}, test, {}), 50)
"""
CODE = {"data_py": DATA, "model_py": MODEL, "choices": ["Weights start at zero."]}
WRITTEN = [CODE, {"tests_py": TESTS}]
ROWS = "".join(f'"good","Great film {i}"\n"bad","Awful film {i}"\n' for i in range(20))


@pytest.fixture
def dataset(client):
    files = [("files", (name, io.BytesIO(ROWS.encode()))) for name in ("train.csv", "test.csv")]
    return client.post("/api/datasets", data={"name": "films"}, files=files).json()


@pytest.fixture
def approved(client, sessions, plan):
    assert edit(client, plan, resolve).status_code == 200
    assert decide(client, plan, "approve").status_code == 200
    assert run_one(sessions, 60)
    return get(client, plan["id"])


@pytest.fixture
def box(monkeypatch):
    """Replaces the sandbox. Results are taken from a list; the last one is repeated."""

    class Box:
        results = [passed()]
        calls = []

        def run(self, name, image, code_dir, limits, log_path, is_cancelled, *, data_dir, **kwargs):
            files = {path.name: path.read_text("utf-8") for path in code_dir.iterdir()}
            self.calls.append({"files": files, "data": data_dir, "limits": limits, **kwargs})
            result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
            if callable(result):
                result = result()
            log, result = result
            log_path.write_text(log, "utf-8")
            return result

    fake = Box()
    fake.calls = []
    monkeypatch.setattr(sandbox, "run_sandboxed", fake.run)
    monkeypatch.setattr(sandbox, "remove_container", lambda name: None)
    monkeypatch.setattr(sandbox, "ensure_image", lambda: "image")
    monkeypatch.setattr(sandbox, "describe_environment", lambda image: {})
    return fake


def passed(seconds=1.0):
    metric = {"name": "test accuracy", "value": 90.0, "unit": "percent", "split": "test"}
    files = {
        "metrics.json": json.dumps({"metrics": [metric]}).encode(),
        "timing.json": json.dumps({"seconds": seconds}).encode(),
    }
    return "ok", sandbox.SandboxResult(sandbox.Outcome.EXITED, 0, files)


def broken(log="Traceback: boom"):
    return log, sandbox.SandboxResult(sandbox.Outcome.EXITED, 1, {})


def generate(client, sessions, approved, dataset):
    body = {"dataset_id": dataset["id"]}
    response = client.post(f"/api/plans/{approved['id']}/generate-project", json=body)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "writing"
    assert run_one(sessions, 60)
    return project(client, response.json()["id"])


def project(client, project_id):
    return client.get(f"/api/projects/{project_id}").json()


def approve(client, found, content_hash=None, **limits):
    body = {
        "content_hash": content_hash or found["content_hash"],
        "limits": found["limits"] | limits,
    }
    return client.post(f"/api/projects/{found['id']}/runs", json=body)


@pytest.fixture
def ready(client, sessions, approved, dataset, fake_llm, box):
    """A project whose check passed."""
    fake_llm.answers = list(WRITTEN)
    fake_llm.prompts.clear()
    found = generate(client, sessions, approved, dataset)
    assert found["status"] == "review", found["error"]
    return found


def test_approved_plan_runs_end_to_end(client, sessions, approved, dataset, fake_llm, docker):
    fake_llm.answers = list(WRITTEN)
    found = generate(client, sessions, approved, dataset)
    assert found["status"] == "review", found["check"]
    assert "test_half" in found["check"]["log"]
    assert "Trial run" in found["check"]["log"]
    assert found["check"]["estimated_seconds"] is not None
    assert found["runs"] == []  # nothing runs on the full data before the approval

    run_id = approve(client, found, timeout_seconds=30).json()["id"]
    assert run_one(sessions, 60)
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "completed", run["error"]
    (metric,) = run["metrics"]
    assert metric == {"name": "test accuracy", "value": 100, "unit": "percent", "split": "test"}
    assert run["target"] == {"metric": "test accuracy", "unit": "percent", "reported_value": 91.5}
    assert run["limits"]["timeout_seconds"] == 30
    assert run["approved_hash"] == found["content_hash"]
    assert run["data"]["files"] == dataset["files"]
    assert run["environment"]["packages"]["numpy"]
    code = run_dir(run_id) / "code"
    assert {path.name: path.read_text("utf-8") for path in code.iterdir()} == found["files"]

    log = client.get(f"/api/runs/{run_id}/log").json()
    assert "40 training and 40 test examples" in log["text"]
    rest = client.get(f"/api/runs/{run_id}/log", params={"offset": log["offset"]}).json()
    assert rest == {"text": "", "offset": log["offset"]}
    file = client.get(f"/api/runs/{run_id}/files/metrics.json")
    assert file.json()["metrics"][0]["value"] == 100
    assert file.headers["content-disposition"].startswith("attachment")
    assert project(client, found["id"])["runs"][0]["status"] == "completed"


def test_the_project_shows_where_everything_comes_from(ready, approved):
    files = ready["files"]
    assert set(files) == {
        *("README.md", "config.json", "requirements.txt", "main.py", "check.py", "progress.py"),
        *("data.py", "model.py", "tests.py"),
    }
    config = json.loads(files["config.json"])
    assert config["training"]["learning_rate"] == 0.25
    assert config["training"]["epochs"] == 5
    assert re.search(r"learning_rate \| 0.25 \| Paper, page \d", files["README.md"])
    assert "| training.batch_size | 1 | Assumption: My choice |" in files["README.md"]
    assert "- Weights start at zero." in files["README.md"]
    assert "numpy==" in files["requirements.txt"]
    assert ready["choices"] == ["Weights start at zero."]
    assert not ready["outdated"]


def test_the_plan_is_linked_to_the_code(client, sessions, approved, dataset, fake_llm, box):
    steps = [
        {"starts": "2. Train the", "file": "model.py", "function": "train"},
        {"starts": "Train the model", "file": "data.py", "function": "no_such_function"},
        {"starts": "Load the weights", "file": "model.py", "function": "train"},
        {"starts": "", "file": "model.py", "function": "train"},
    ]
    fake_llm.answers = [CODE | {"steps": steps}, WRITTEN[1]]
    found = generate(client, sessions, approved, dataset)
    listed = found["checklist"]
    assert [item["text"] for item in listed["steps"]] == approved["spec"]["implementation_steps"]
    line = MODEL.splitlines().index("def train(train, config):") + 1
    assert listed["steps"][0]["places"] == []  # these words are not the start of any step
    assert listed["steps"][1]["places"] == [{"file": "model.py", "line": line, "name": "train"}]
    settings = {item["text"]: item for item in listed["settings"]}
    rate = settings["learning rate"]
    assert (rate["value"], rate["assumed"]) == (0.25, False)
    assert 'training["learning_rate"]' in MODEL.splitlines()[rate["places"][0]["line"] - 1]
    assert settings["batch size"]["assumed"]
    assert settings["seed"]["places"][0]["file"] == "main.py"

    moved = {"model.py": "# one more line\n" + MODEL.replace("def train(", "def fit(")}
    body = {"content_hash": found["content_hash"], "files": moved}
    changed = client.patch(f"/api/projects/{found['id']}", json=body).json()["checklist"]
    assert changed["steps"][1]["places"] == []  # the function is gone, so the link is too


def test_neither_the_llm_nor_the_code_sees_the_reported_result(
    client,
    sessions,
    plan,
    dataset,
    fake_llm,
    box,
):
    def change(spec):
        resolve(spec)
        spec["implementation_steps"] = ["Train", "Compare with 91.5 percent."]
        spec["training"]["other"]["accuracy on AG"] = assumed("91.5")

    edit(client, plan, change)
    decide(client, plan, "approve")
    run_one(sessions, 60)
    fake_llm.prompts.clear()
    box.results = [broken(), passed()]
    fake_llm.answers = [*WRITTEN, {"cause": "x", "edits": []}]
    found = generate(client, sessions, plan, dataset)
    assert found["status"] == "review"
    assert len(fake_llm.prompts) == 3
    assert "Compare with ? percent." in fake_llm.prompts[0]
    assert "91.5" not in "".join(fake_llm.prompts) + "".join(found["files"].values())
    assert found["mentions_result"] == []


def test_code_that_contains_the_reported_result_is_pointed_out(
    client, sessions, approved, dataset, fake_llm, box
):
    cheat = {**CODE, "model_py": MODEL + "\nRESULT = 91.5\n"}
    fake_llm.answers = [cheat, WRITTEN[1]]
    assert generate(client, sessions, approved, dataset)["mentions_result"] == ["model.py"]


def test_data_reaches_the_llm_as_a_short_preview(ready, fake_llm):
    assert (
        '<data>\nFiles in data_dir:\ntest.csv: 40 rows. First rows:\n"good"'
        in (fake_llm.prompts[0])
    )
    assert "Great film 5" not in fake_llm.prompts[0]


def test_failed_check_is_fixed_by_the_llm(client, sessions, approved, dataset, fake_llm, box):
    box.results = [broken("NameError: spam"), passed()]
    edits = [
        {"file": "model.py", "find": '"""A perceptron."""', "replace": '"""Fixed."""'},
        {"file": "model.py", "find": "not in the file", "replace": "x"},
        {"file": "model.py", "find": "training", "replace": "ambiguous"},
    ]
    fake_llm.answers = [*WRITTEN, {"cause": "A typo", "edits": edits}]
    found = generate(client, sessions, approved, dataset)
    assert "NameError: spam" in fake_llm.prompts[-1]
    assert found["status"] == "review"
    assert found["files"]["model.py"] == MODEL.replace("A perceptron.", "Fixed.")
    note = found["steps"][-2]["outcome"]
    assert "`not in the file` is in model.py 0 times" in note and "`training` is in" in note
    assert found["files"]["data.py"] == DATA
    assert box.calls[-1]["files"] == found["files"]
    assert box.calls[-1]["script"] == "check.py"


def test_code_that_stays_broken_fails_and_can_be_tried_again(
    client, sessions, approved, dataset, fake_llm, box
):
    box.results = [broken()]
    nothing = {"cause": "?", "edits": []}
    fake_llm.answers = [*WRITTEN, *[nothing] * projects.MAX_REPAIRS]
    found = generate(client, sessions, approved, dataset)
    assert (found["status"], found["error"]) == ("failed", "The code did not pass its check.")
    assert "boom" in found["check"]["log"]
    repairs = fake_llm.prompts[-projects.MAX_REPAIRS :]
    assert ["tried already" in prompt for prompt in repairs[:2]] == [False, True]
    assert approve(client, found).status_code == 409

    fake_llm.answers = [nothing]
    box.results = [passed()]
    client.post(f"/api/projects/{found['id']}/retry")
    run_one(sessions, 60)
    assert project(client, found["id"])["status"] == "review"


def test_a_repair_reaches_every_copy_of_a_line(client, sessions, approved, dataset, fake_llm, box):
    line, right = "    model = train(train, CONFIG)\n", "    model = train(rows, CONFIG)\n"
    twice = f"def one():\n{line}\n\ndef two():\n{line}"
    box.results = [broken(), passed()]
    edits = [
        {"file": "tests.py", "find": line.strip(), "replace": right.strip()},
        {"file": "tests.py", "find": "def", "replace": "class"},
    ]
    fake_llm.answers = [CODE, {"tests_py": twice}, {"cause": "A shadowed name.", "edits": edits}]
    found = generate(client, sessions, approved, dataset)
    assert found["files"]["tests.py"] == twice.replace(line, right)
    assert found["steps"][-2]["outcome"].endswith("Edit not made: `def` is in tests.py 2 times.")


def test_a_stray_bracket_at_the_end_is_dropped():
    body = "import csv\nROWS = {'a': 1}\n"
    assert coder.tidy(body + "}") == body
    assert coder.tidy(body + '"\n}\n') == body
    for same in (body, "x = {\n    'a': 1,\n}\n", "def broken(:\n    x = {}\n}"):
        assert coder.tidy(same) == same


@pytest.mark.parametrize("quotes", ['"""', "'''", "```"])
def test_a_file_in_quotes_is_unwrapped(quotes):
    body = "import csv\nROWS = 'a'\n"
    for name in ("", "model.py", "python"):
        assert coder.unwrap(f"{quotes}{name}\n{body}{quotes}\n") == body
    with_docstring = f"{quotes}A perceptron.{quotes}\n{body}"
    assert coder.unwrap(with_docstring) == with_docstring
    two_strings = f"{quotes}First.{quotes}\nx = 1\n{quotes}Last.{quotes}"
    assert coder.unwrap(two_strings) == two_strings
    only_text = f"{quotes}Just a sentence\nover two lines.{quotes}"
    assert coder.unwrap(only_text) == only_text


def test_a_fix_sees_the_files_that_matter_when_not_all_fit(
    client, sessions, approved, dataset, fake_llm, box, monkeypatch
):
    monkeypatch.setattr(coder, "COMFORTABLE_ANSWER_TOKENS", 4500)
    long_model = MODEL + "\n".join(f"# {'word ' * 12}{i}" for i in range(180))
    edit = {"file": "tests.py", "find": "import unittest", "replace": "import unittest  # fixed"}
    fake_llm.answers = [
        {**CODE, "model_py": long_model},
        WRITTEN[1],
        {"cause": "An import is missing.", "edits": [edit]},
    ]
    fake_llm.prompts.clear()
    trace = 'File "/workspace/model.py", line 3\nFile "/workspace/tests.py", line 9\nNameError'
    box.results = [broken(trace), passed()]
    found = generate(client, sessions, approved, dataset)
    assert found["status"] == "review", found["error"]
    assert 'file="tests.py"' in fake_llm.prompts[2]
    assert 'file="model.py"' not in fake_llm.prompts[2]
    assert "Not shown, for lack of room: data.py, model.py" in fake_llm.prompts[2]
    assert "# fixed" in found["files"]["tests.py"]


def test_an_ignored_setting_is_corrected(client, sessions, approved, dataset, fake_llm, box):
    ignoring = [{**CODE, "model_py": MODEL.replace("batch_size", "size")}, WRITTEN[1]]
    edits = [{"file": "model.py", "find": '"size"', "replace": '"size", training["batch_size"]'}]
    fake_llm.answers = [*ignoring, {"cause": "Not read", "edits": edits}]
    found = generate(client, sessions, approved, dataset)
    assert (found["status"], found["check"]["problem"]) == ("review", None)
    assert "Naming a setting without using it is not a correction" in fake_llm.prompts[-1]

    # It gives up with a repair to spare. The code works, so the user may decide.
    fake_llm.answers = [*ignoring, *[{"cause": "?", "edits": []}] * (projects.MAX_REPAIRS - 1)]
    found = generate(client, sessions, approved, dataset)
    assert (found["status"], found["repairs_left"]) == ("review", 1)
    assert "never read these settings: batch_size" in found["check"]["problem"]

    # Nor does a limit take working code away.
    fake_llm.answers = [*ignoring, LlmError("Limit reached")]
    found = generate(client, sessions, approved, dataset)
    assert (found["status"], found["error"], found["repairs_left"]) == ("review", None, 3)

    fake_llm.answers = [{"cause": "Not read", "edits": edits}]
    path = f"/api/projects/{found['id']}/retry"
    assert client.post(path).json()["status"] == "writing"
    run_one(sessions, 60)
    fixed = project(client, found["id"])
    assert (fixed["status"], fixed["check"]["problem"]) == ("review", None)
    assert client.post(path).status_code == 409


def test_slow_code_is_fixed_or_shown(client, sessions, approved, dataset, fake_llm, box):
    box.results = [passed(seconds=10**5)]
    fake_llm.answers = [*WRITTEN, *[{"cause": "?", "edits": []}] * projects.MAX_REPAIRS]
    found = generate(client, sessions, approved, dataset)
    assert "Too slow" in fake_llm.prompts[-1]
    assert found["status"] == "review"
    assert "Too slow" in found["check"]["problem"]
    assert found["check"]["estimated_seconds"] == 10**5


@pytest.mark.parametrize("content", [b"[]", b'{"seconds": "1"}', b"{", b'{"seconds": NaN}', None])
def test_a_forged_time_is_ignored(content):
    assert read_facts(content).get("seconds") is None


def test_finished_steps_are_kept_when_the_limit_is_reached(
    client, sessions, approved, dataset, fake_llm, box
):
    fake_llm.answers = [CODE, LlmError("Limit reached")]
    found = generate(client, sessions, approved, dataset)
    assert (found["status"], found["error"]) == ("failed", "Limit reached")
    assert "model.py" in found["files"]

    fake_llm.answers = [WRITTEN[1]]  # the code is not asked for again
    client.post(f"/api/projects/{found['id']}/retry")
    run_one(sessions, 60)
    assert project(client, found["id"])["status"] == "review"


def test_a_worker_crash_continues_where_it_stopped(
    client, sessions, approved, dataset, fake_llm, box
):
    def die():
        raise KeyboardInterrupt

    box.results = [die, passed()]
    fake_llm.answers = list(WRITTEN)
    body = {"dataset_id": dataset["id"]}
    path = f"/api/plans/{approved['id']}/generate-project"
    project_id = client.post(path, json=body).json()["id"]
    with pytest.raises(KeyboardInterrupt):
        run_one(sessions, -1)
    assert project(client, project_id)["status"] == "checking"
    assert run_one(sessions, 60)  # the lease has expired, so the job is delivered again
    assert project(client, project_id)["status"] == "review"
    assert not projects.work_dir(project_id).exists()


def test_docker_being_off_is_reported_and_can_be_retried(
    client, sessions, approved, dataset, fake_llm, box
):
    def off():
        raise sandbox.SandboxError("Docker is not available")

    box.results = [off, passed()]
    fake_llm.answers = list(WRITTEN)
    found = generate(client, sessions, approved, dataset)
    assert (found["status"], found["error"]) == ("failed", "Docker is not available")
    client.post(f"/api/projects/{found['id']}/retry")
    run_one(sessions, 60)
    assert project(client, found["id"])["status"] == "review"


def test_code_needs_an_approved_plan_and_a_ready_dataset(client, sessions, plan, dataset):
    path = f"/api/plans/{plan['id']}/generate-project"
    response = client.post(path, json={"dataset_id": dataset["id"]})
    assert (response.status_code, response.json()["detail"]) == (409, "Approve the plan first.")
    edit(client, plan, resolve)
    decide(client, plan, "approve")
    with sessions() as db:
        db.execute(update(Dataset).values(status="downloading"))
        db.commit()
    assert client.post(path, json={"dataset_id": dataset["id"]}).status_code == 422
    assert client.post(path, json={"dataset_id": plan["id"]}).status_code == 404


def test_a_run_needs_approval_of_the_exact_code(client, sessions, ready, fake_llm, box):
    path = f"/api/projects/{ready['id']}"
    changed = {"model.py": ready["files"]["model.py"] + "\n# mine\n"}
    response = client.patch(path, json={"content_hash": ready["content_hash"], "files": changed})
    assert response.json()["status"] == "checking"
    assert approve(client, ready).status_code == 409  # not checked yet
    prompts = len(fake_llm.prompts)
    box.results = [broken()]
    run_one(sessions, 60)
    assert project(client, ready["id"])["status"] == "failed"  # the AI does not change user code
    assert len(fake_llm.prompts) == prompts

    box.results = [passed()]
    seen = project(client, ready["id"])["content_hash"]
    client.patch(path, json={"content_hash": seen, "files": changed})
    run_one(sessions, 60)
    now = project(client, ready["id"])
    assert now["status"] == "review"
    assert now["content_hash"] != ready["content_hash"]
    stale = approve(client, now, content_hash=ready["content_hash"])
    assert (stale.status_code, "changed somewhere else" in stale.text) == (409, True)

    assert approve(client, now).status_code == 201
    assert "already running" in approve(client, now).json()["detail"]
    run_one(sessions, 60)
    assert box.calls[-1]["files"]["model.py"].endswith("# mine\n")
    assert box.calls[-1]["data"] == datasets.folder(now["dataset"]["id"])


@pytest.mark.parametrize(
    "files", [{"main.py": "x"}, {"config.json": "{}"}, {"../x.py": "x"}, {"data.py": " \n"}]
)
def test_only_the_written_files_can_be_edited(client, ready, files):
    body = {"content_hash": ready["content_hash"], "files": files}
    assert client.patch(f"/api/projects/{ready['id']}", json=body).status_code == 422


def test_changing_the_plan_withdraws_the_permission_to_run(client, sessions, ready, approved):
    def change(spec):
        spec["risks"] = ["Something else"]

    edit(client, approved, change)
    assert project(client, ready["id"])["outdated"]
    assert "plan was changed" in approve(client, ready).json()["detail"]
    decide(client, approved, "approve")
    assert approve(client, ready).status_code == 409  # approved again, but as another plan


def test_writing_stops_when_the_plan_changes(client, sessions, approved, dataset, fake_llm, box):
    def change_plan(prompt):
        edit(client, approved, lambda spec: spec["risks"].append("New"))
        return CODE

    fake_llm.answers = [change_plan]
    found = generate(client, sessions, approved, dataset)
    assert found["status"] == "failed"
    assert "plan was changed" in found["error"]
    assert box.calls == []


@pytest.mark.parametrize("change", ["edited", "added", "removed"])
def test_data_changed_after_the_approval_is_never_used(client, sessions, ready, box, change):
    run_id = approve(client, ready).json()["id"]
    root = datasets.folder(ready["dataset"]["id"])
    if change == "edited":
        (root / "train.csv").write_text(ROWS.replace("Great", "Awful"), "utf-8")
    elif change == "added":
        (root / "extra.csv").write_text("x", "utf-8")
    else:
        (root / "test.csv").unlink()
    calls = len(box.calls)
    run_one(sessions, 60)
    run = client.get(f"/api/runs/{run_id}").json()
    assert (run["status"], len(box.calls)) == ("failed", calls)
    assert "data changed" in run["error"]


def test_limits_can_be_changed_for_a_run_but_not_past_the_maximum(client, ready):
    assert approve(client, ready, memory_mb=10**6).status_code == 422
    assert approve(client, ready, cpus=0).status_code == 422
    assert approve(client, ready, timeout_seconds=3600).status_code == 201


def test_cancelling_and_deleting(client, sessions, ready, approved, box):
    first = approve(client, ready).json()["id"]
    assert client.delete(f"/api/runs/{first}").status_code == 409
    assert client.post(f"/api/runs/{first}/cancel").json()["status"] == "cancelled"
    assert client.get(f"/api/runs/{first}/log").json() == {"text": "", "offset": 0}
    run_one(sessions, 60)
    assert client.delete(f"/api/runs/{first}").status_code == 204
    assert not run_dir(first).exists()

    second = approve(client, ready).json()["id"]
    dataset_path = f"/api/datasets/{ready['dataset']['id']}"
    assert client.delete(dataset_path).status_code == 409
    assert client.delete(f"/api/papers/{approved['paper_id']}").status_code == 204
    assert not run_dir(second).exists()
    assert client.get(f"/api/projects/{ready['id']}").status_code == 404
    assert client.get(f"/api/runs/{second}").status_code == 404
    assert client.delete(dataset_path).status_code == 204


def test_project_deleted_during_a_run_leaves_nothing_behind(client, sessions, ready, box):
    run_id = approve(client, ready).json()["id"]

    def delete_meanwhile():
        assert client.delete(f"/api/projects/{ready['id']}").status_code == 204
        run_dir(run_id).mkdir(parents=True, exist_ok=True)
        return passed()

    box.results = [delete_meanwhile]
    assert run_one(sessions, 60)
    assert not run_dir(run_id).exists()
    with sessions() as db:
        assert db.scalar(select(ExperimentRun)) is None
        assert JobStatus.FAILED not in db.scalars(select(Job.status)).all()


def test_project_deleted_while_it_is_checked(client, sessions, approved, dataset, fake_llm, box):
    def delete_meanwhile():
        with sessions() as db:
            db.delete(db.scalar(select(GeneratedProject)))
            db.commit()
        return passed()

    box.results = [delete_meanwhile]
    fake_llm.answers = list(WRITTEN)
    path = f"/api/plans/{approved['id']}/generate-project"
    client.post(path, json={"dataset_id": dataset["id"]})
    assert run_one(sessions, 60)
    assert client.get(f"/api/plans/{approved['id']}/projects").json() == []


def test_only_recorded_files_are_served(client, sessions, ready):
    run_id = approve(client, ready).json()["id"]
    run_one(sessions, 60)
    base = f"/api/runs/{run_id}/files"
    assert client.get(f"{base}/metrics.json").status_code == 200
    for name in ("log.txt", "..%2Flog.txt", "..%2Fcode%2Fmodel.py", "..\\log.txt"):
        assert client.get(f"{base}/{name}").status_code == 404


def test_log_is_read_in_whole_characters(client, sessions, ready, monkeypatch):
    monkeypatch.setattr("app.api.projects.LOG_BLOCK", 4)
    run_id = approve(client, ready).json()["id"]
    (run_dir(run_id) / "log.txt").write_bytes("aé€😀!".encode())
    text, offset = "", 0
    for _ in range(6):
        part = client.get(f"/api/runs/{run_id}/log", params={"offset": offset}).json()
        text, offset = text + part["text"], part["offset"]
    assert text == "aé€😀!"


def test_project_whose_worker_keeps_dying_is_failed(client, sessions, approved, dataset, box):
    path = f"/api/plans/{approved['id']}/generate-project"
    project_id = client.post(path, json={"dataset_id": dataset["id"]}).json()["id"]
    with sessions() as db:
        while queue.claim_next(db, -1):
            pass
    projects.fail_lost_projects()
    assert project(client, project_id)["status"] == ProjectStatus.FAILED


def test_a_run_does_not_hold_up_other_jobs(client, sessions, ready):
    run_id = approve(client, ready).json()["id"]
    with sessions() as db:
        queue.enqueue(db, "ping")
        db.commit()
    others = HANDLERS.keys() - RUNS
    assert run_one(sessions, 60, kinds=others)
    assert not run_one(sessions, 60, kinds=others)
    assert client.get(f"/api/runs/{run_id}").json()["status"] == RunStatus.QUEUED
    assert run_one(sessions, 60, kinds=RUNS)
