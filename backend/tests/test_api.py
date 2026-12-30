import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.main import app


def test_health_reports_pgvector(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["pgvector"]


def test_health_is_503_without_a_database(client):
    dead = create_engine(
        "postgresql+psycopg://x:x@127.0.0.1:1/x", connect_args={"connect_timeout": 1}
    )
    app.dependency_overrides[get_db] = lambda: Session(dead)
    try:
        response = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_workspaces_are_created_and_listed_newest_first(client):
    first = client.post("/api/workspaces", json={"name": "  First  "})
    assert first.status_code == 201
    assert first.json()["name"] == "First"
    client.post("/api/workspaces", json={"name": "Second"})
    assert [w["name"] for w in client.get("/api/workspaces").json()] == ["Second", "First"]


@pytest.mark.parametrize("name", ["", "   ", "x" * 201])
def test_invalid_workspace_names_are_rejected(client, name):
    assert client.post("/api/workspaces", json={"name": name}).status_code == 422
    assert client.get("/api/workspaces").json() == []


def test_a_workspace_can_be_renamed_and_deleted(client):
    path = f"/api/workspaces/{client.post('/api/workspaces', json={'name': 'test'}).json()['id']}"
    assert client.patch(path, json={"name": " Text papers "}).json()["name"] == "Text papers"
    assert client.patch(path, json={"name": " "}).status_code == 422
    (found,) = client.get("/api/workspaces").json()
    assert (found["name"], found["paper_count"]) == ("Text papers", 0)
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == client.delete(path).status_code == 404
