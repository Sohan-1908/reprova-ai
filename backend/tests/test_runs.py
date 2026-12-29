import os
import subprocess

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import REPO_ROOT
from app.db.models import ExperimentRun, Job, JobStatus, RunArtifact, RunMetric, RunStatus
from app.experiments import sandbox
from app.experiments.service import create_run, fail_lost_runs, request_cancel, run_dir
from app.jobs import queue
from app.jobs.worker import run_one
from app.schemas.experiment import ResourceLimits
from app.schemas.metrics import MetricsFile

SAMPLE = REPO_ROOT / "sandbox" / "samples" / "digits"
CONFIG = {"seed": 0, "test_size": 0.25, "max_iter": 1000}
LIMITS = ResourceLimits(cpus=1, memory_mb=1024, timeout_seconds=60)


def add(sessions, source=SAMPLE, limits=LIMITS):
    with sessions() as db:
        run_id = create_run(db, "test", source, CONFIG, limits).id
        db.commit()
        return run_id


def get(sessions, run_id):
    with sessions() as db:
        return db.get_one(ExperimentRun, run_id)


def write_code(tmp_path, code):
    source = tmp_path / "source"
    source.mkdir()
    (source / "main.py").write_text(code, "utf-8")
    return source


@pytest.fixture
def no_docker(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the sandbox must not be used here")

    monkeypatch.setattr(sandbox, "run_sandboxed", refuse)
    monkeypatch.setattr(sandbox, "ensure_image", lambda: "image")
    monkeypatch.setattr(sandbox, "describe_environment", lambda image: {})


def test_sample_run_is_recorded_and_repeatable(sessions, docker):
    values = []
    for _ in range(2):
        run_id = add(sessions)
        assert run_one(sessions, 60)
        run = get(sessions, run_id)
        assert run.status is RunStatus.COMPLETED, run.error
        assert run.exit_code == 0
        assert run.config == CONFIG
        assert run.environment["packages"]["scikit-learn"]
        assert run.environment["image_id"].startswith("sha256:")
        assert run.started_at <= run.finished_at
        with sessions() as db:
            query = select(RunMetric).where(RunMetric.run_id == run_id)
            metrics = {m.name: m for m in db.scalars(query)}
            query = select(RunArtifact.name).where(RunArtifact.run_id == run_id)
            assert set(db.scalars(query)) == {"metrics.json", "predictions.csv"}
        assert set(metrics) == {"accuracy", "macro_f1"}
        assert 0.9 < metrics["accuracy"].value <= 1
        values.append({name: metric.value for name, metric in metrics.items()})
        assert (run_dir(run_id) / "artifacts" / "predictions.csv").is_file()
        assert "accuracy:" in (run_dir(run_id) / "log.txt").read_text("utf-8")
    assert values[0] == values[1]


@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("raise SystemExit(3)", "exited with code 3"),
        ("print('done')", "did not write metrics.json"),
        ("open('/output/metrics.json', 'w').write('{\"metrics\": []}')", "metrics.json is invalid"),
    ],
)
def test_run_without_valid_metrics_is_failed(sessions, docker, tmp_path, code, error):
    run_id = add(sessions, write_code(tmp_path, code))
    run_one(sessions, 60)
    run = get(sessions, run_id)
    assert run.status is RunStatus.FAILED
    assert error in run.error


def test_code_changed_after_creation_is_never_executed(sessions, no_docker):
    run_id = add(sessions)
    with open(run_dir(run_id) / "code" / "main.py", "a") as file:
        file.write("\nprint('tampered')\n")
    run_one(sessions, 60)
    run = get(sessions, run_id)
    assert run.status is RunStatus.FAILED
    assert "code changed" in run.error


def test_cancelled_queued_run_is_never_executed(sessions, no_docker):
    run_id = add(sessions)
    with sessions() as db:
        request_cancel(db, run_id)
    run_one(sessions, 60)
    assert get(sessions, run_id).status is RunStatus.CANCELLED


def test_running_run_can_be_cancelled(sessions, docker, tmp_path, monkeypatch):
    run_id = add(sessions, write_code(tmp_path, "import time; time.sleep(60)"))
    real = sandbox.run_sandboxed

    def cancel_then_run(*args, **options):
        with sessions() as db:
            request_cancel(db, run_id)
        return real(*args, **options)

    monkeypatch.setattr(sandbox, "run_sandboxed", cancel_then_run)
    run_one(sessions, 60)
    assert get(sessions, run_id).status is RunStatus.CANCELLED


def test_sandbox_failure_is_recorded(sessions, monkeypatch):
    def broken():
        raise sandbox.SandboxError("Docker is not available")

    monkeypatch.setattr(sandbox, "ensure_image", broken)
    run_id = add(sessions)
    run_one(sessions, 60)
    run = get(sessions, run_id)
    assert (run.status, run.error) == (RunStatus.FAILED, "Docker is not available")


def test_run_lost_by_a_dead_worker_is_failed_and_its_container_removed(sessions, docker):
    run_id = add(sessions)
    with sessions() as db:
        queue.claim_next(db, -1)  # a worker that died straight after claiming
        db.get_one(ExperimentRun, run_id).status = RunStatus.RUNNING
        db.commit()
    name = sandbox.container_name(str(run_id))
    command = ["docker", "run", "-d", "--name", name, "--network=none", "--entrypoint=sleep"]
    subprocess.run([*command, sandbox.ensure_image(), "60"], check=True, capture_output=True)

    fail_lost_runs()
    assert get(sessions, run_id).status is RunStatus.RUNNING  # its lease has not been judged yet
    with sessions() as db:
        assert queue.claim_next(db, 60) is None  # never retried
        assert db.scalar(select(Job.status)) is JobStatus.FAILED
    fail_lost_runs()

    assert get(sessions, run_id).status is RunStatus.FAILED
    assert subprocess.run(["docker", "inspect", name], capture_output=True).returncode != 0


def test_excessive_limits_and_missing_entry_point_are_refused(sessions, tmp_path):
    with pytest.raises(ValueError, match="more resources"):
        add(sessions, limits=LIMITS.model_copy(update={"memory_mb": 10**6}))
    with pytest.raises(ValueError, match=r"main\.py"):
        add(sessions, tmp_path)


def test_links_in_code_are_refused(sessions, tmp_path):
    source = write_code(tmp_path, "")
    secret = tmp_path / "secret"
    secret.mkdir()
    link = source / "link"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", link, secret], check=True, capture_output=True)
    else:
        link.symlink_to(secret)
    with pytest.raises(ValueError, match="Links"):
        add(sessions, source)


@pytest.mark.parametrize("value", ["NaN", "Infinity", '"0.9"', "true", "null"])
def test_metric_values_must_be_finite_numbers(value):
    text = f'{{"metrics": [{{"name": "a", "value": {value}, "unit": "u", "split": "test"}}]}}'
    with pytest.raises(ValidationError):
        MetricsFile.model_validate_json(text)


def test_duplicate_metrics_are_refused():
    metric = {"name": "accuracy", "value": 0.5, "unit": "fraction", "split": "test"}
    with pytest.raises(ValidationError, match="only once"):
        MetricsFile.model_validate({"metrics": [metric, metric]})
