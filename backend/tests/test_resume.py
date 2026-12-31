# ruff: noqa: F811 (pytest fixtures are used by naming them)
"""Progress, use of the machine, and going on with a stopped run."""

import importlib.util
import json
import pickle

import pytest

from app.core.config import REPO_ROOT
from app.experiments import sandbox
from app.experiments.service import run_dir, usage_path
from app.jobs.worker import run_one
from tests.test_planning import key, paper_id, plan  # noqa: F401
from tests.test_projects import (  # noqa: F401
    CODE,
    MODEL,
    WRITTEN,
    approve,
    approved,
    box,
    dataset,
    generate,
    passed,
    project,
    ready,
)
from tests.test_report import read

SAVING = MODEL.replace(
    """    weights = defaultdict(float)
    for _ in range(training["epochs"]):
""",
    """    state = progress.resume() or {"epoch": 0, "weights": {}}
    weights = defaultdict(float, state["weights"])
    for epoch in range(state["epoch"], training["epochs"]):
        progress.report(epoch=epoch + 1, loss=1 / (epoch + 1))
""",
).replace(
    "    return dict(weights)",
    """        progress.save({"epoch": epoch + 1, "weights": dict(weights)})
        if epoch == 1 and state["epoch"] == 0:
            time.sleep(60)
    return dict(weights)""",
)
SAVING = SAVING.replace(
    "from collections import defaultdict\n",
    "import time\nfrom collections import defaultdict\n\nimport progress\n",
)


def stopped(outcome=sandbox.Outcome.CANCELLED, **files):
    files = files or {"checkpoint.pkl": b"state"}
    return "epoch 1", sandbox.SandboxResult(outcome, 143, files)


def start(client, sessions, box, found, result):
    box.results = [result]
    run_id = approve(client, project(client, found["id"])).json()["id"]
    assert run_one(sessions, 60)
    return client.get(f"/api/runs/{run_id}").json()


def resume(client, run, content_hash=None):
    body = {"content_hash": content_hash or run["resume_hash"]}
    return client.post(f"/api/runs/{run['id']}/resume", json=body)


def test_a_stopped_run_can_be_continued(client, sessions, ready, box):
    first = start(client, sessions, box, ready, stopped())
    assert first["status"] == "cancelled"
    assert first["resume_hash"]
    assert first["artifacts"] == []  # a checkpoint can contain code, so it is not offered
    assert client.get(f"/api/runs/{first['id']}/files/checkpoint.pkl").status_code == 404

    seen = {}

    def look():
        folder = box.calls[-1]["checkpoint_dir"]
        seen["state"] = (folder / "checkpoint.pkl").read_bytes()
        return passed()

    box.results = [look]
    response = resume(client, first)
    assert response.status_code == 201, response.text
    assert run_one(sessions, 60)
    assert seen["state"] == b"state"
    second = client.get(f"/api/runs/{response.json()['id']}").json()
    assert second["status"] == "completed"
    assert second["resumed"]["run_id"] == first["id"]
    assert second["resume_hash"] is None
    assert second["approved_hash"] == first["approved_hash"]
    assert box.calls[-1]["files"] == box.calls[-2]["files"]
    limits = read(client, second["id"])["report"]["limitations"]
    assert any("continued from the checkpoint" in item for item in limits)

    assert client.delete(f"/api/runs/{first['id']}").status_code == 204
    assert client.get(f"/api/runs/{second['id']}").json()["resumed"]["run_id"] is None


def test_continuing_needs_a_checkpoint_and_the_same_code(client, sessions, ready, box):
    assert start(client, sessions, box, ready, passed())["resume_hash"] is None
    without = start(client, sessions, box, ready, stopped(**{"notes.txt": b"x"}))
    assert without["resume_hash"] is None
    assert [file["name"] for file in without["artifacts"]] == ["notes.txt"]
    assert resume(client, without, "x").status_code == 409

    late = start(client, sessions, box, ready, stopped(sandbox.Outcome.TIMED_OUT))
    assert late["resume_hash"]
    assert resume(client, late, "0" * 64).status_code == 409
    files = {"model.py": ready["files"]["model.py"] + "\n# changed\n"}
    body = {"content_hash": ready["content_hash"], "files": files}
    assert client.patch(f"/api/projects/{ready['id']}", json=body).status_code == 200
    box.results = [passed()]
    assert run_one(sessions, 60)
    assert resume(client, late).status_code == 409
    assert client.get(f"/api/runs/{late['id']}").json()["resume_hash"] is None


def test_a_changed_checkpoint_is_never_used(client, sessions, ready, box):
    run = start(client, sessions, box, ready, stopped())
    path = run_dir(run["id"]) / "artifacts" / "checkpoint.pkl"
    path.write_bytes(b"other")
    assert resume(client, run).status_code == 409
    path.write_bytes(b"state")
    second = resume(client, run).json()["id"]
    (run_dir(second) / "checkpoint" / "checkpoint.pkl").write_bytes(b"other")
    calls = len(box.calls)
    assert run_one(sessions, 60)
    found = client.get(f"/api/runs/{second}").json()
    assert found["status"] == "failed"
    assert "checkpoint changed" in found["error"]
    assert len(box.calls) == calls


def test_use_of_the_machine_is_recorded(client, sessions, ready, box):
    def busy():
        record = box.calls[-1]["on_usage"]
        for second in (1, 4, 7):
            record(sandbox.Usage(second, 1.98765, 512.345))
        return passed()

    run = start(client, sessions, box, ready, busy)
    points = client.get(f"/api/runs/{run['id']}/usage").json()
    assert points[0] == {"seconds": 1, "cpus": 1.988, "memory_mb": 512.3}
    assert [p["seconds"] for p in points] == [1, 4, 7]
    assert client.get(f"/api/runs/{run['id']}/usage?after=2").json() == points[2:]
    with open(usage_path(run["id"]), "a", encoding="utf-8") as file:
        file.write("[10, 1")  # the worker is in the middle of a line
    assert len(client.get(f"/api/runs/{run['id']}/usage").json()) == 3


@pytest.mark.parametrize(
    ("used", "expected"),
    [("12.5MiB / 4GiB", 12.5), ("1.5GiB / 4GiB", 1536), ("512KiB / 4GiB", 0.5), ("0B / 0B", 0)],
)
def test_docker_stats_are_read(used, expected):
    line = json.dumps({"CPUPerc": "187.50%", "MemUsage": used})
    assert sandbox.read_usage(line) == (1.875, expected)


@pytest.fixture
def progress(tmp_path):
    """The template file, with folders of its own."""
    path = REPO_ROOT / "sandbox" / "template" / "progress.py"
    spec = importlib.util.spec_from_file_location("progress_template", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.OUTPUT, module.EARLIER = tmp_path / "output", tmp_path / "checkpoint"
    module.OUTPUT.mkdir()
    module.EARLIER.mkdir()
    return module


def test_checkpoints(progress, capsys):
    assert progress.resume() is None
    progress.save({"epoch": 1})
    progress.save({"epoch": 2})
    content = (progress.OUTPUT / "checkpoint.pkl").read_bytes()
    assert pickle.loads(content) == {"epoch": 2}
    assert [path.name for path in progress.OUTPUT.iterdir()] == ["checkpoint.pkl"]
    (progress.EARLIER / "checkpoint.pkl").write_bytes(content)
    assert progress.resume() == {"epoch": 2}

    progress.report(epoch=1, loss=0.123456789)
    assert "[progress] epoch=1 loss=0.123457" in capsys.readouterr().out

    progress.save({"weights": bytes(progress.MAX_BYTES + 1)})
    progress.save({"epoch": 4})
    assert list(progress.OUTPUT.iterdir()) == []  # an old checkpoint would be misleading
    assert capsys.readouterr().out.count("too large") == 1


def test_a_real_run_stops_and_goes_on(
    client, sessions, approved, dataset, fake_llm, docker, monkeypatch
):
    """The real sandbox: stop in the second epoch, continue, and get the same result."""
    # The code waits in its second epoch, so that there is something to stop.
    fake_llm.answers = [{**CODE, "model_py": SAVING}, WRITTEN[1]]
    real, calls = sandbox.run_sandboxed, []

    def stop_once(run_id, image, code_dir, limits, log_path, is_cancelled=None, **options):
        calls.append(options)
        if run_id.startswith("check-"):  # the check must not wait
            path = code_dir / "model.py"
            path.write_text(path.read_text("utf-8").replace("time.sleep(60)", "pass"), "utf-8")
            return real(run_id, image, code_dir, limits, log_path, **options)
        if options["checkpoint_dir"] is None:
            waiting = lambda: log_path.is_file() and b"epoch=2" in log_path.read_bytes()  # noqa: E731
            return real(run_id, image, code_dir, limits, log_path, waiting, **options)
        return real(run_id, image, code_dir, limits, log_path, **options)

    monkeypatch.setattr(sandbox, "run_sandboxed", stop_once)
    found = generate(client, sessions, approved, dataset)
    assert found["status"] == "review", found["check"]
    first = approve(client, found).json()["id"]
    assert run_one(sessions, 60)
    run = client.get(f"/api/runs/{first}").json()
    assert run["status"] == "cancelled"
    assert run["resume_hash"], client.get(f"/api/runs/{first}/log").json()

    second = resume(client, run).json()["id"]
    assert run_one(sessions, 60)
    done = client.get(f"/api/runs/{second}").json()
    text = client.get(f"/api/runs/{second}/log").json()["text"]
    assert done["status"] == "completed", text
    assert done["metrics"][0]["value"] == 100
    assert "continuing from the checkpoint" in text
    assert "epoch=1 " not in text
    assert "epoch=3 " in text
    assert "checkpoint.pkl" not in [p.name for p in (run_dir(second) / "artifacts").iterdir()]
    report = read(client, second)["report"]
    rows = {item["name"]: item for item in report["conditions"]}
    assert rows["Test examples"]["run"] == "40 of 40 rows in test.csv"
