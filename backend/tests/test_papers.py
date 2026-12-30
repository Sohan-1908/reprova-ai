import subprocess
import uuid

import httpx
import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.models import Paper, PaperChunk, PaperStatus
from app.ingestion import arxiv, service
from app.jobs import queue
from app.jobs.worker import run_one
from tests.pdfs import make_paper, make_scan

FEED = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/1234.56789v2</id><title>A Test\n  Paper</title>
<summary> Short, on a~CPU. </summary><published>2016-07-06T19:40:15Z</published>
<author><name>Ada Example</name></author><author><name>Bo Example</name></author>
</entry></feed>"""


@pytest.fixture
def workspace(client):
    return client.post("/api/workspaces", json={"name": "w"}).json()["id"]


def upload(client, workspace, content, name="paper.pdf"):
    return client.post(f"/api/workspaces/{workspace}/papers", files={"file": (name, content)})


@pytest.fixture
def fake_arxiv(monkeypatch):
    """Serves arXiv answers locally. Set `answers` to change them."""
    answers = {
        "/api/query": httpx.Response(200, text=FEED),
        "/pdf/1234.56789v2": httpx.Response(200, content=make_paper()),
    }
    real_client = httpx.Client

    def handle(request):
        return answers[request.url.path]

    monkeypatch.setattr(
        arxiv.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handle))
    )
    monkeypatch.setattr(arxiv, "PAUSE_SECONDS", 0)
    return answers


def test_upload_is_processed_and_readable(client, sessions, workspace):
    content = make_paper()
    response = upload(client, workspace, content)
    assert response.status_code == 201
    paper = response.json()
    assert (paper["status"], paper["file_name"]) == ("pending", "paper.pdf")

    assert run_one(sessions, 60)
    paper = client.get(f"/api/papers/{paper['id']}").json()
    assert paper["status"] == "ready", paper["error"]
    assert paper["title"] == "A Small Paper About Classifiers"
    assert paper["page_count"] == 3

    body = client.get(f"/api/papers/{paper['id']}/content").json()
    sections = {s["id"]: s["heading"] for s in body["sections"]}
    [chunk] = [c for c in body["chunks"] if "learning rate of 0.25" in c["text"]]
    assert sections[chunk["section_id"]] == "2.1 Setup"
    assert chunk["page_start"] == chunk["page_end"] == chunk["regions"][0]["page"] == 1

    file = client.get(f"/api/papers/{paper['id']}/file")
    assert file.headers["content-type"] == "application/pdf"
    assert file.content == content
    assert [p["id"] for p in client.get(f"/api/workspaces/{workspace}/papers").json()] == [
        paper["id"]
    ]


def test_processing_twice_does_not_duplicate_content(client, sessions, workspace):
    paper_id = upload(client, workspace, make_paper()).json()["id"]
    counts = []
    for _ in range(2):
        service.ingest_paper({"paper_id": paper_id})
        with sessions() as db:
            counts.append(db.scalar(select(func.count()).select_from(PaperChunk)))
    assert counts[0] == counts[1] > 0


def test_same_file_is_added_once_per_workspace(client, workspace):
    content = make_paper()
    first = upload(client, workspace, content)
    again = upload(client, workspace, content, "copy.pdf")
    assert (again.status_code, again.json()["id"]) == (200, first.json()["id"])
    other = client.post("/api/workspaces", json={"name": "other"}).json()["id"]
    assert upload(client, other, content).status_code == 201


def test_bad_uploads_are_refused(client, workspace, monkeypatch):
    assert upload(client, workspace, b"<html>").status_code == 415
    assert upload(client, uuid.uuid4(), make_paper()).status_code == 404
    monkeypatch.setattr(get_settings(), "max_pdf_mb", 0)
    assert upload(client, workspace, make_paper()).status_code == 413


def test_hostile_file_name_is_only_a_label(client, workspace):
    paper = upload(client, workspace, make_paper(), "../../evil.pdf").json()
    assert service.pdf_path(uuid.UUID(paper["id"])).is_file()
    assert not list(get_settings().storage_dir.parent.rglob("evil.pdf"))


def test_failure_is_explained_and_can_be_retried(client, sessions, workspace):
    paper_id = upload(client, workspace, make_scan()).json()["id"]
    assert client.post(f"/api/papers/{paper_id}/retry").status_code == 409
    run_one(sessions, 60)
    paper = client.get(f"/api/papers/{paper_id}").json()
    assert paper["status"] == "failed"
    assert "scanned" in paper["error"]

    service.pdf_path(uuid.UUID(paper_id)).write_bytes(make_paper())
    assert client.post(f"/api/papers/{paper_id}/retry").json()["status"] == "pending"
    run_one(sessions, 60)
    paper = client.get(f"/api/papers/{paper_id}").json()
    assert (paper["status"], paper["error"]) == ("ready", None)


def test_slow_and_crashing_parsers_fail_only_the_paper(client, sessions, workspace, monkeypatch):
    def time_out(*args, **kwargs):
        raise subprocess.TimeoutExpired("parser", 1)

    def crash(*args, **kwargs):
        return subprocess.CompletedProcess(args, -11, "", "segfault")

    for index, (fake, message) in enumerate([(time_out, "too long"), (crash, "could not be")]):
        content = make_paper() + b"\n" * index
        paper_id = upload(client, workspace, content).json()["id"]
        with monkeypatch.context() as patch:
            patch.setattr(service.subprocess, "run", fake)
            run_one(sessions, 60)
        assert message in client.get(f"/api/papers/{paper_id}").json()["error"]


def test_delete_removes_rows_and_files(client, sessions, workspace):
    paper_id = upload(client, workspace, make_paper()).json()["id"]
    run_one(sessions, 60)
    assert client.delete(f"/api/papers/{paper_id}").status_code == 204
    assert client.get(f"/api/papers/{paper_id}").status_code == 404
    assert not service.paper_dir(uuid.UUID(paper_id)).exists()
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(PaperChunk)) == 0


def test_paper_deleted_while_queued_is_skipped(client, sessions, workspace):
    paper_id = upload(client, workspace, make_paper()).json()["id"]
    client.delete(f"/api/papers/{paper_id}")
    assert run_one(sessions, 60)
    assert not service.paper_dir(uuid.UUID(paper_id)).exists()


def test_paper_whose_worker_kept_dying_is_failed(client, sessions, workspace):
    paper_id = upload(client, workspace, make_paper()).json()["id"]
    with sessions() as db:
        for _ in range(3):
            assert queue.claim_next(db, -1)
        assert queue.claim_next(db, 60) is None
    service.fail_lost_papers()
    assert client.get(f"/api/papers/{paper_id}").json()["status"] == "failed"


def add_arxiv(client, workspace, url="https://arxiv.org/abs/1234.56789"):
    return client.post(f"/api/workspaces/{workspace}/papers/from-arxiv", json={"url": url})


def test_arxiv_paper_uses_arxiv_metadata(client, sessions, workspace, fake_arxiv):
    paper_id = add_arxiv(client, workspace).json()["id"]
    run_one(sessions, 60)
    paper = client.get(f"/api/papers/{paper_id}").json()
    assert paper["status"] == "ready", paper["error"]
    assert paper["title"] == "A Test Paper"
    assert paper["authors"] == ["Ada Example", "Bo Example"]
    assert (paper["abstract"], paper["year"]) == ("Short, on a CPU.", 2016)
    assert paper["source_url"] == "https://arxiv.org/abs/1234.56789v2"  # the version actually read
    again = add_arxiv(client, workspace, "arXiv:1234.56789")
    assert (again.status_code, again.json()["id"]) == (200, paper_id)


def test_arxiv_copy_of_an_uploaded_file_is_reported(client, sessions, workspace, fake_arxiv):
    fake_arxiv["/pdf/1234.56789v2"] = httpx.Response(200, content=(same := make_paper()))
    upload(client, workspace, same)
    paper_id = add_arxiv(client, workspace).json()["id"]
    run_one(sessions, 60)
    run_one(sessions, 60)
    paper = client.get(f"/api/papers/{paper_id}").json()
    assert (paper["status"], paper["error"]) == (
        "failed",
        "This paper is already in the workspace.",
    )


@pytest.mark.parametrize(
    ("path", "answer", "message"),
    [
        ("/api/query", httpx.Response(200, text='<feed xmlns="x"/>'), "no paper with this ID"),
        ("/api/query", httpx.Response(200, text="<oops"), "unreadable answer"),
        ("/api/query", httpx.Response(503), "could not be reached"),
        ("/pdf/1234.56789v2", httpx.Response(404), "could not be downloaded"),
        ("/pdf/1234.56789v2", httpx.Response(200, text="<html>"), "did not return a PDF"),
        (
            "/pdf/1234.56789v2",
            httpx.Response(302, headers={"location": "http://169.254.169.254/x"}),
            "unexpected address",
        ),
    ],
)
def test_arxiv_problems_are_explained(
    client, sessions, workspace, fake_arxiv, path, answer, message
):
    fake_arxiv[path] = answer
    paper_id = add_arxiv(client, workspace).json()["id"]
    run_one(sessions, 60)
    paper = client.get(f"/api/papers/{paper_id}").json()
    assert paper["status"] == "failed"
    assert message in paper["error"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1607.01759", "1607.01759"),
        (" arXiv:1607.01759v3 ", "1607.01759v3"),
        ("https://arxiv.org/abs/1607.01759v3", "1607.01759v3"),
        ("https://arxiv.org/pdf/1607.01759.pdf?x=1", "1607.01759"),
        ("arxiv.org/html/1607.01759/", "1607.01759"),
        ("https://arxiv.org/abs/cs/0112017", "cs/0112017"),
        ("https://evil.example/abs/1607.01759", None),
        ("https://arxiv.org.evil.example/abs/1607.01759", None),
        ("https://arxiv.org/abs/../../x", None),
        ("", None),
    ],
)
def test_arxiv_ids(text, expected):
    assert arxiv.parse_arxiv_id(text) == expected


def test_invalid_arxiv_link_is_refused(client, workspace):
    assert add_arxiv(client, workspace, "https://example.com/x.pdf").status_code == 422


def test_unknown_host_names_are_refused(client):
    assert client.get("/api/workspaces", headers={"host": "evil.example"}).status_code == 400


def test_downloading_status_is_allowed_by_the_database(client, sessions, workspace):
    paper_id = uuid.UUID(upload(client, workspace, make_paper()).json()["id"])
    with sessions() as db:
        db.get_one(Paper, paper_id).status = PaperStatus.DOWNLOADING
        db.commit()
