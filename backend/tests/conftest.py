import os
import shutil
import subprocess
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import make_url, text
from sqlalchemy.orm import Session, sessionmaker

from app.core import llm
from app.core.config import REPO_ROOT, get_settings
from app.db.models import Base
from app.db.session import get_engine, get_sessionmaker
from app.ingestion import service as ingestion
from app.ingestion.service import parse_in_subprocess
from app.retrieval import models
from tests import fakes

PARSED = {}


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    return Config(REPO_ROOT / "backend" / "alembic.ini")


@pytest.fixture(scope="session")
def database(tmp_path_factory, alembic_config) -> Iterator[None]:
    """A migrated throwaway database: TEST_DATABASE_URL if set, otherwise embedded Postgres."""
    server = None
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        # Tests truncate every table, so refuse anything not clearly meant for them.
        if "test" not in (make_url(url).database or ""):
            pytest.exit("TEST_DATABASE_URL must name a database containing 'test'", returncode=2)
    else:
        import pgserver

        server = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")
        url = server.get_uri()
        # The data is thrown away, so do not wait for the disk after every commit.
        for setting in ("fsync", "synchronous_commit", "full_page_writes"):
            server.psql(f"ALTER SYSTEM SET {setting} = off")
        server.psql("SELECT pg_reload_conf()")

    os.environ["REPROVA_DATABASE_URL"] = url
    os.environ["REPROVA_STORAGE_DIR"] = str(tmp_path_factory.mktemp("storage"))
    get_settings.cache_clear()
    command.upgrade(alembic_config, "head")
    yield
    get_engine().dispose()
    if server is not None:
        server.cleanup()


@pytest.fixture
def sessions(database) -> Iterator[sessionmaker[Session]]:
    yield get_sessionmaker()
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with get_engine().begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture(scope="session")
def docker() -> None:
    """Skip without Docker on a laptop, but never in CI, where a skip would hide a gap."""
    if (
        shutil.which("docker") is None
        or subprocess.run(["docker", "info"], capture_output=True).returncode != 0
    ):
        if os.environ.get("CI"):
            pytest.fail("Docker is required in CI")
        pytest.skip("Docker is not running")


@pytest.fixture(autouse=True)
def fake_models(request, monkeypatch) -> None:
    """Search models are replaced everywhere except in tests marked real_models."""
    if "real_models" in request.keywords:
        return
    monkeypatch.setattr(models, "download", lambda: None)
    monkeypatch.setattr(models, "_embed", fakes.embed)
    monkeypatch.setattr(models, "rerank", fakes.rerank)


@pytest.fixture(autouse=True)
def parse_once(request, monkeypatch) -> None:
    """Parsing starts a process. Outside the tests about papers, the same file is parsed once."""
    if request.module.__name__.endswith("test_papers"):
        return

    def parse(path):
        content = path.read_bytes()
        if content not in PARSED:
            PARSED[content] = parse_in_subprocess(path)
        return PARSED[content]

    monkeypatch.setattr(ingestion, "parse_in_subprocess", parse)


@pytest.fixture
def fake_llm(monkeypatch) -> fakes.FakeLlm:
    fake = fakes.FakeLlm()
    monkeypatch.setattr(llm, "complete", fake.complete)
    monkeypatch.setattr(llm, "call_tool", fake.call_tool)
    return fake


@pytest.fixture
def visitor(sessions, monkeypatch) -> Iterator[TestClient]:
    """A browser that is not signed in, on an installation without accounts."""
    from app.api import account
    from app.core import passwords
    from app.main import app

    monkeypatch.setattr(passwords, "COST", 2)  # real hashes take 0.1 seconds each
    account._wrong.clear()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client(visitor) -> TestClient:
    """A browser that is signed in."""
    body = {"name": "tester", "password": "a long password"}
    assert visitor.post("/api/account", json=body).status_code == 201
    return visitor
