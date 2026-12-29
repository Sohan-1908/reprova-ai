import hashlib
import io

import httpx
import pytest

from app.db.models import Dataset
from app.experiments import datasets
from app.jobs.worker import run_one

CSV = '"1","A ""title""","two\nlines"\n"2","B","one"\n'


def upload(client, *files, name="mine"):
    parts = [("files", (file_name, io.BytesIO(content))) for file_name, content in files]
    return client.post("/api/datasets", data={"name": name}, files=parts)


def test_upload_is_described_and_can_be_deleted(client):
    response = upload(client, ("train.csv", CSV.encode()), ("notes.txt", b"a\nb\nc"))
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "ready"
    assert {f["name"]: f["rows"] for f in body["files"]} == {"train.csv": 2, "notes.txt": 3}
    assert body["files"][1]["sha256"] == hashlib.sha256(CSV.encode()).hexdigest()
    root = datasets.folder(body["id"])
    assert (root / "train.csv").read_bytes() == CSV.encode()

    assert client.get("/api/datasets").json() == [body]
    assert client.delete(f"/api/datasets/{body['id']}").status_code == 204
    assert not root.exists()


@pytest.mark.parametrize(
    ("files", "error"),
    [
        ([("../x.csv", b"a")], "File names"),
        ([("a b.csv", b"a")], "File names"),
        ([("a.csv", b"1"), ("A.csv", b"2")], "File names"),
        ([("a.zip", b"PK")], "Only .csv"),
        ([("a.csv", b"")], "is empty"),
        ([("a.csv", b"\xff\xfe\x00")], "UTF-8"),
        ([(f"{i}.txt", b"a") for i in range(11)], "at most 10"),
    ],
)
def test_unusable_uploads_leave_nothing_behind(client, files, error):
    before = set((datasets.folder("x").parent).glob("*"))
    response = upload(client, *files)
    assert response.status_code == 422
    assert error in response.json()["detail"]
    assert set((datasets.folder("x").parent).glob("*")) == before
    assert client.get("/api/datasets").json() == []


def test_upload_size_limit(client, monkeypatch):
    monkeypatch.setattr(datasets.get_settings(), "max_dataset_mb", 1)
    half = b"a" * 600 * 1024
    assert upload(client, ("a.txt", half)).status_code == 201
    response = upload(client, ("a.txt", half), ("b.txt", half))
    assert "larger than 1 MB" in response.json()["detail"]


def test_sample_keeps_whole_records_and_the_first_row(client, sessions, tmp_path):
    rows = [f'"{i}","line\n{i}"\n' for i in range(2500)]
    body = upload(client, ("a.csv", "".join(rows).encode()), ("b.txt", b"x\ny\n")).json()
    with sessions() as db:
        dataset = db.get_one(Dataset, body["id"])
    factor = datasets.write_sample(dataset, tmp_path / "sample")
    kept = (tmp_path / "sample" / "a.csv").read_text("utf-8")
    assert kept == "".join(rows[::3])
    assert (tmp_path / "sample" / "b.txt").read_bytes() == b"x\ny\n"
    assert factor == pytest.approx(2502 / (len(rows[::3]) + 2))
    assert '"0","line\n0"' in datasets.preview(dataset)


@pytest.fixture
def catalog(monkeypatch):
    """A one-file catalog. The server's answer can be changed."""
    content = b'"1","a"\n'
    file = datasets.CatalogFile(
        "train.csv",
        "https://data.test/train.csv",
        len(content),
        hashlib.sha256(content).hexdigest(),
    )
    entry = datasets.CatalogEntry("Tiny", "Small", "Free", (file,))
    monkeypatch.setattr(datasets, "CATALOG", {"tiny": entry})
    answer = {"content": content, "status": 200}

    def stream(method, url, timeout):
        def handler(request):
            assert str(request.url) == file.url
            return httpx.Response(answer["status"], content=answer["content"])

        return httpx.Client(transport=httpx.MockTransport(handler)).stream(method, url)

    monkeypatch.setattr(datasets.httpx, "stream", stream)
    return answer


def test_catalog_download_runs_only_when_asked(client, sessions, catalog):
    entries = client.get("/api/datasets/catalog").json()
    assert (entries[0]["key"], entries[0]["source"]) == ("tiny", "https://data.test")
    assert client.get("/api/datasets").json() == []

    first = client.post("/api/datasets/catalog/tiny")
    assert (first.status_code, first.json()["status"]) == (202, "downloading")
    assert client.post("/api/datasets/catalog/tiny").json()["id"] == first.json()["id"]
    assert run_one(sessions, 60)
    assert not run_one(sessions, 60)  # asking twice does not download twice
    (dataset,) = client.get("/api/datasets").json()
    assert (dataset["status"], dataset["files"][0]["rows"]) == ("ready", 1)
    assert client.post("/api/datasets/catalog/other").status_code == 404


@pytest.mark.parametrize("bad", [b'"2","a"\n', b'"1","a"\nmore', b"short"])
def test_download_with_another_hash_is_not_kept(client, sessions, catalog, bad):
    good = catalog["content"]
    catalog["content"] = bad
    dataset_id = client.post("/api/datasets/catalog/tiny").json()["id"]
    run_one(sessions, 60)
    (dataset,) = client.get("/api/datasets").json()
    assert dataset["status"] == "failed"
    assert "not the expected file" in dataset["error"]
    assert not datasets.folder(dataset_id).exists()

    catalog["content"] = good
    client.post("/api/datasets/catalog/tiny")
    run_one(sessions, 60)
    assert client.get("/api/datasets").json()[0]["status"] == "ready"


def test_unreachable_server_is_reported(client, sessions, catalog):
    catalog["status"] = 503
    client.post("/api/datasets/catalog/tiny")
    run_one(sessions, 60)
    assert "could not be downloaded" in client.get("/api/datasets").json()[0]["error"]
