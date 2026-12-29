"""Shared by the RAG evaluation scripts: the question set, and a database holding its papers."""

import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PDFS = ROOT / "storage" / "evals"
sys.path.insert(0, str(ROOT / "backend"))

DATA = json.loads((Path(__file__).parent / "questions.json").read_text(encoding="utf-8"))
SPLITS = {name: paper["split"] for name, paper in DATA["papers"].items()}
QUESTIONS = [{**q, "split": SPLITS[q["paper"]]} for q in DATA["questions"]]


def pdf(name: str) -> Path:
    from app.ingestion import arxiv

    arxiv_id = DATA["papers"][name]["arxiv"]
    path = PDFS / f"{arxiv_id}.pdf"
    if not path.is_file():
        PDFS.mkdir(parents=True, exist_ok=True)
        arxiv.fetch(arxiv_id, path, 50 * 1024 * 1024)
    return path


def cache_model_outputs() -> None:
    """Keep each model output on disk under a hash of the model and its exact input.

    The outputs are deterministic, so this changes the running time and nothing else.
    """
    import numpy as np

    from app.retrieval import models

    run = models._run
    folder = PDFS / "model-outputs"
    folder.mkdir(parents=True, exist_ok=True)

    def cached(model, inputs):
        keys = [
            hashlib.sha256(json.dumps([model.repo, model.revision, i]).encode()).hexdigest()
            for i in inputs
        ]
        paths = [folder / f"{key}.npy" for key in keys]
        missing = [i for i, path in enumerate(paths) if not path.is_file()]
        if missing:
            outputs = run(model, [inputs[i] for i in missing])
            for i, output in zip(missing, outputs, strict=True):
                np.save(paths[i], output)
        return np.array([np.load(path) for path in paths])

    models._run = cached


@contextlib.contextmanager
def paper_database() -> Iterator[dict[str, uuid.UUID]]:
    """A throwaway database with every paper processed by the app's own code. Yields paper IDs."""
    import pgserver
    from alembic import command
    from alembic.config import Config

    folder = Path(tempfile.mkdtemp(prefix="reprova-eval-"))
    server = pgserver.get_server(folder / "pg", cleanup_mode="stop")
    os.environ["REPROVA_DATABASE_URL"] = server.get_uri()
    os.environ["REPROVA_STORAGE_DIR"] = str(folder / "storage")
    try:
        command.upgrade(Config(ROOT / "backend" / "alembic.ini"), "head")
        from app.db.models import Paper, PaperStatus, Workspace
        from app.db.session import get_engine, get_sessionmaker
        from app.ingestion import service

        ids = {}
        with get_sessionmaker()() as db:
            workspace = Workspace(name="evaluation")
            db.add(workspace)
            db.commit()
            for name in DATA["papers"]:
                content = pdf(name).read_bytes()
                ids[name] = service.add_upload(db, workspace.id, content, name)[0].id
        with ThreadPoolExecutor(3) as pool:
            jobs = [{"paper_id": str(paper_id)} for paper_id in ids.values()]
            list(pool.map(service.ingest_paper, jobs))
        with get_sessionmaker()() as db:
            for name, paper_id in ids.items():
                paper = db.get(Paper, paper_id)
                if paper.status is not PaperStatus.READY:
                    raise SystemExit(f"{name}: {paper.error}")
        yield ids
        get_engine().dispose()
    finally:
        server.cleanup()
        shutil.rmtree(folder, ignore_errors=True)
