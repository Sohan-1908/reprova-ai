# ruff: noqa: F811 (pytest fixtures are used by naming them)
"""Accounts, and that nobody sees or changes what belongs to someone else."""

import io
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core import passwords
from app.db.models import (
    AgentName,
    AgentRun,
    Comparison,
    Conversation,
    Dataset,
    DatasetStatus,
    ExperimentRun,
    Job,
    User,
    UserSession,
    Workspace,
)
from app.main import app
from tests.test_planning import key, paper_id, plan  # noqa: F401
from tests.test_projects import approve, approved, box, dataset, ready  # noqa: F401

PASSWORD = "another password"
OPEN = {
    ("GET", "/api/health"),
    ("GET", "/api/account"),
    ("POST", "/api/account"),
    ("POST", "/api/session"),
    ("DELETE", "/api/session"),
}


def routes():
    found = [
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    ]
    assert len(found) > 50  # so that a change of FastAPI cannot leave the tests with nothing to do
    return found


@pytest.fixture
def other(client):
    """The browser of a second person."""
    body = {"name": "other", "password": PASSWORD}
    assert client.post("/api/account", json=body).json()["name"] == "tester"
    with TestClient(app) as second:
        assert second.post("/api/session", json=body).status_code == 201
        yield second


def test_the_first_account_gets_what_was_there_before(visitor, sessions):
    with sessions() as db:
        db.add_all(
            [
                Workspace(name="old"),
                Dataset(name="mine", status=DatasetStatus.READY),
                Dataset(name="AG News", status=DatasetStatus.READY, catalog_key="ag_news"),
            ]
        )
        db.commit()
    assert visitor.get("/api/account").json() == {"name": None, "exists": False}
    body = {"name": " Sohan ", "password": PASSWORD}
    response = visitor.post("/api/account", json=body)
    assert response.json() == {"name": "sohan", "exists": True}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert [w["name"] for w in visitor.get("/api/workspaces").json()] == ["old"]
    assert len(visitor.get("/api/datasets").json()) == 2
    with sessions() as db:
        assert db.scalar(select(func.count(Dataset.id)).where(Dataset.owner_id.is_not(None))) == 1
        user, session = db.scalars(select(User)).one(), db.scalars(select(UserSession)).one()
        assert PASSWORD not in user.password_hash
        assert session.token_hash not in cookie


def test_strangers_cannot_make_an_account_or_sign_in(client):
    with TestClient(app) as stranger:
        body = {"name": "stranger", "password": PASSWORD}
        assert stranger.post("/api/account", json=body).status_code == 401
        assert stranger.post("/api/session", json=body).status_code == 401
        assert stranger.get("/api/account").json() == {"name": None, "exists": True}
    assert client.post("/api/account", json={"name": "x", "password": "short"}).status_code == 422
    assert client.post("/api/account", json={**body, "name": "Tester"}).status_code == 409


def test_signing_out_and_an_old_session_end_access(client, sessions):
    token = client.cookies["reprova_session"]
    assert client.get("/api/workspaces").status_code == 200
    with sessions() as db:
        db.execute(update(UserSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert client.get("/api/workspaces").status_code == 401
    body = {"name": "tester", "password": "a long password"}
    assert client.post("/api/session", json=body).status_code == 201
    token = client.cookies["reprova_session"]
    assert client.delete("/api/session").status_code == 204
    assert client.get("/api/account").json()["name"] is None
    headers = {"cookie": f"reprova_session={token}"}  # a copy of the cookie is worthless too
    assert client.get("/api/workspaces", headers=headers).status_code == 401


def test_a_new_password_signs_out_everywhere_else(client):
    old = {"name": "tester", "password": "a long password"}
    with TestClient(app) as phone:
        assert phone.post("/api/session", json=old).status_code == 201
        change = {"old": "wrong", "new": PASSWORD}
        assert client.put("/api/account/password", json=change).status_code == 401
        change["old"] = old["password"]
        assert client.put("/api/account/password", json=change).status_code == 204
        assert client.get("/api/workspaces").status_code == 200
        assert phone.get("/api/workspaces").status_code == 401
        assert phone.post("/api/session", json=old).status_code == 401
        assert phone.post("/api/session", json={**old, "password": PASSWORD}).status_code == 201


def test_guessing_passwords_is_slowed_down(client):
    for name in ("tester", "nobody"):
        body = {"name": name, "password": "wrong"}
        answers = [client.post("/api/session", json=body).status_code for _ in range(11)]
        assert answers == [401] * 10 + [429]
    right = {"name": "tester", "password": "a long password"}
    assert client.post("/api/session", json=right).status_code == 429


def test_real_password_hashes():
    stored = passwords.hash_password("ünïcode password")
    assert stored != passwords.hash_password("ünïcode password")
    assert passwords.matches("ünïcode password", stored)
    assert not passwords.matches("unicode password", stored)
    assert not passwords.matches("", None)


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_pages_of_other_sites_can_change_nothing(client, site):
    headers = {"sec-fetch-site": site}
    body = {"name": "x"}
    assert client.post("/api/workspaces", json=body, headers=headers).status_code == 403
    headers = {"sec-fetch-site": "same-origin"}
    assert client.post("/api/workspaces", json=body, headers=headers).status_code == 201


def test_every_route_needs_an_account(visitor):
    for method, path in routes():
        if (method, path) not in OPEN:
            url = re.sub(r"\{\w+\}", str(uuid.uuid4()), path)
            assert visitor.request(method, url).status_code == 401, (method, path)


def test_another_person_finds_nothing(client, other, sessions, paper_id, ready, box):
    """Tries every route that names an item with items that exist and belong to someone else."""
    project = client.get(f"/api/projects/{ready['id']}").json()
    run_id = approve(client, project).json()["id"]
    paper = client.get(f"/api/papers/{paper_id}").json()
    workspace_id = uuid.UUID(paper["workspace_id"])
    with sessions() as db:
        work = AgentRun(agent=AgentName.SUPERVISOR, workspace_id=workspace_id, goal="g", steps=[])
        talk = Conversation(paper_id=uuid.UUID(paper_id), title="t")
        library = Conversation(workspace_id=workspace_id, title="t")
        made = Comparison(workspace_id=workspace_id, paper_ids=[], papers=[], points=[], removed=0)
        db.add_all([work, talk, library, made])
        db.commit()
        ids = {
            "workspaces": workspace_id,
            "papers": paper_id,
            "plans": project["plan_id"],
            "projects": project["id"],
            "runs": run_id,
            "agent-runs": work.id,
            "conversations": talk.id,
            "comparisons": made.id,
            "datasets": project["dataset"]["id"],
        }
        library_id = library.id
    bodies = {
        "/api/workspaces/{workspace_id}": {"name": "taken"},
        "/api/workspaces/{workspace_id}/goals": {"goal": "Take it"},
        "/api/workspaces/{workspace_id}/comparisons": {"paper_ids": [paper_id, paper_id]},
        "/api/workspaces/{workspace_id}/papers/from-arxiv": {"url": "1607.01759"},
        "/api/papers/{paper_id}": {"tags": ["taken"]},
        "/api/papers/{paper_id}/questions": {"question": "What is it?"},
        "/api/papers/{paper_id}/related": {"words": "some words"},
        "/api/papers/{paper_id}/reproduction-plans": {"goal": "Take it"},
        "/api/plans/{plan_id}": {"content_hash": "x", "spec": {}},
        "/api/plans/{plan_id}/target": {"result_id": str(uuid.uuid4())},
        "/api/plans/{plan_id}/approve": {"content_hash": "x"},
        "/api/plans/{plan_id}/reject": {"content_hash": "x"},
        "/api/plans/{plan_id}/generate-project": {"dataset_id": str(ids["datasets"])},
        "/api/projects/{project_id}": {"content_hash": "x", "files": {"model.py": "x"}},
        "/api/projects/{project_id}/runs": {"content_hash": "x", "limits": project["limits"]},
        "/api/runs/{run_id}/resume": {"content_hash": "x"},
        "/api/runs/{run_id}/change": {"content_hash": "x"},
    }
    tried = set()
    for method, path in routes():
        kind = path.split("/")[2]
        if "{" not in path or kind == "datasets" and "{key}" in path:
            continue
        url = re.sub(r"\{\w+\}", str(ids[kind]), path.replace("{name}", "x"))
        options = {"params": {"q": "words"}}
        if path in bodies and method != "GET":
            options["json"] = bodies[path]
        elif path == "/api/workspaces/{workspace_id}/papers" and method == "POST":
            options["files"] = {"file": ("a.pdf", io.BytesIO(b"%PDF"))}
        response = other.request(method, url, **options)
        # A body that does not fit is refused as well, but would hide a missing check.
        assert response.status_code == 404, (method, path, response.status_code, response.text)
        tried.add(kind)
    assert tried == set(ids)
    assert other.get(f"/api/conversations/{library_id}").status_code == 404

    for path in ("workspaces", "runs", "datasets"):
        assert other.get(f"/api/{path}").json() == []
    assert other.get("/api/overview").json() == {"waiting": [], "papers": []}
    usage = other.get("/api/agent-usage").json()
    assert usage["agents"] == [] and set(usage["decisions"].values()) == {0}
    assert client.get(f"/api/runs/{run_id}").status_code == 200
    assert client.get("/api/agent-usage").json()["decisions"]["runs_approved"] == 1


def test_data_of_another_person_cannot_be_used(client, other, sessions, ready):
    """Their own plan with data that they may not see."""
    mine = ready["dataset"]["id"]
    with sessions() as db:
        owner = db.scalar(select(User.id).where(User.name == "other"))
        db.execute(update(Workspace).values(owner_id=owner))
        db.commit()
    url = f"/api/plans/{ready['plan_id']}/generate-project"
    assert other.get(f"/api/plans/{ready['plan_id']}").status_code == 200
    response = other.post(url, json={"dataset_id": mine})
    assert response.status_code == 404 and "Dataset" in response.text


def test_the_sample_run_is_open_to_everyone_signed_in(client, sessions):
    with sessions() as db:
        limits = {"cpus": 1, "memory_mb": 100, "timeout_seconds": 10}
        job = Job(kind="experiment", payload={})
        db.add(job)
        db.flush()
        run = ExperimentRun(
            job_id=job.id,
            name="sample",
            code_hash="x",
            config={},
            limits=limits,
        )
        db.add(run)
        db.commit()
        run_id = run.id
    assert client.get(f"/api/runs/{run_id}").status_code == 200
