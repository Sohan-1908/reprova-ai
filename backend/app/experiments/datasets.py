"""Data files for experiments. Runs have no network, so data is fetched before and mounted.

A dataset is either uploaded by the user or downloaded from the catalog, which only holds files
with a known size and hash. Its files never change once it is ready.
"""

import csv
import hashlib
import json
import logging
import shutil
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Dataset, DatasetStatus, Job, JobStatus
from app.db.session import get_sessionmaker
from app.experiments.sandbox import MB, SAFE_NAME, WINDOWS_DEVICE
from app.jobs import queue

log = logging.getLogger("reprova.datasets")

SUFFIXES = (".csv", ".tsv", ".txt", ".jsonl")
MAX_FILES = 10
SAMPLE_ROWS = 1000  # per file, for the trial run


class DatasetError(Exception):
    """The dataset cannot be used. The message is shown to the user."""


class DatasetInUse(Exception):
    pass


@dataclass(frozen=True)
class CatalogFile:
    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    description: str
    terms: str
    files: tuple[CatalogFile, ...]


_AG = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/"
    "03836ce08fce38daac53e9b4255ef16e0b9f6303/data/ag_news_csv/"
)
CATALOG = {
    "ag_news": CatalogEntry(
        name="AG News",
        description="News topics, 4 classes. 120,000 training and 7,600 test articles, in the "
        "version by Zhang et al. (2015).",
        terms="Provided for research and other non-commercial use.",
        files=(
            CatalogFile(
                "train.csv",
                _AG + "train.csv",
                29470338,
                "76a0a2d2f92b286371fe4d4044640910a04a803fdd2538e0f3f29a5c6f6b672e",
            ),
            CatalogFile(
                "test.csv",
                _AG + "test.csv",
                1857427,
                "521465c2428ed7f02f8d6db6ffdd4b5447c1c701962353eb2c40d548c3c85699",
            ),
        ),
    )
}


def folder(dataset_id: uuid.UUID | str) -> Path:
    return get_settings().storage_dir / "datasets" / str(dataset_id)


def make_readable(root: Path) -> None:
    """The sandbox has its own user, which matters on Linux."""
    for path in [root, *root.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)


def records(path: Path) -> Iterator[str]:
    """The rows of a file as text. A quoted CSV field may span lines."""
    with open(path, encoding="utf-8", newline="") as file:
        if path.suffix.lower() != ".csv":
            yield from file
            return
        raw: list[str] = []

        def lines() -> Iterator[str]:
            for line in file:
                raw.append(line)
                yield line

        for _ in csv.reader(lines()):
            yield "".join(raw)
            raw.clear()


def _hash_file(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _describe(path: Path) -> dict[str, Any]:
    try:
        rows = sum(1 for _ in records(path))
    except UnicodeDecodeError as exc:
        raise DatasetError(f"{path.name} is not UTF-8 text.") from exc
    except csv.Error as exc:
        raise DatasetError(f"{path.name} is not valid CSV: {exc}.") from exc
    if rows == 0:
        raise DatasetError(f"{path.name} is empty.")
    size = path.stat().st_size
    return {"name": path.name, "size": size, "sha256": _hash_file(path), "rows": rows}


def _manifest_hash(files: list[dict[str, Any]]) -> str:
    pairs = sorted([file["name"], file["sha256"]] for file in files)
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()


def verify(dataset_id: str, files: list[dict[str, Any]]) -> None:
    """Refuse data that is not exactly what the user approved."""
    root = folder(dataset_id)
    found = sorted(path.name for path in root.iterdir()) if root.is_dir() else []
    if found != sorted(file["name"] for file in files) or any(
        _hash_file(root / file["name"]) != file["sha256"] for file in files
    ):
        raise ValueError("The data changed after the run was approved, so it was not executed")


def write_sample(dataset: Dataset, target: Path) -> float:
    """Copy evenly spaced rows of every file. Returns how much larger the full data is."""
    target.mkdir(parents=True)
    total = kept = 0
    for file in dataset.files:
        step = -(-file["rows"] // SAMPLE_ROWS)
        with open(target / file["name"], "w", encoding="utf-8", newline="") as out:
            # The first row is always kept, because it can be a header.
            for number, record in enumerate(records(folder(dataset.id) / file["name"])):
                if number % step == 0:
                    out.write(record)
                    kept += 1
        total += file["rows"]
    return total / kept


def preview(dataset: Dataset, rows: int = 2, width: int = 300) -> str:
    """What the LLM is told about the files."""
    parts = []
    for file in dataset.files:
        first = []
        for record, _ in zip(records(folder(dataset.id) / file["name"]), range(rows), strict=False):
            text = record.rstrip("\r\n")
            first.append(text if len(text) <= width else text[:width] + "… (cut)")
        parts.append(f"{file['name']}: {file['rows']} rows. First rows:\n" + "\n".join(first))
    return "\n\n".join(parts)


def add_upload(
    db: Session,
    name: str,
    uploads: Iterable[tuple[str, IO[bytes]]],
    owner_id: uuid.UUID | None = None,
) -> Dataset:
    """Commits."""
    limit = get_settings().max_dataset_mb
    dataset = Dataset(id=uuid.uuid4(), owner_id=owner_id, name=name, status=DatasetStatus.READY)
    root = folder(dataset.id)
    root.mkdir(parents=True)
    try:
        room = limit * MB
        seen: set[str] = set()
        for file_name, stream in uploads:
            if (
                not SAFE_NAME.fullmatch(file_name)
                or WINDOWS_DEVICE.fullmatch(file_name)
                or file_name.lower() in seen
            ):
                raise DatasetError(
                    "File names must be unique and use only letters, digits, dots, - and _."
                )
            if not file_name.lower().endswith(SUFFIXES):
                raise DatasetError(f"Only {', '.join(SUFFIXES)} files can be used.")
            seen.add(file_name.lower())
            if len(seen) > MAX_FILES:
                raise DatasetError(f"A dataset can have at most {MAX_FILES} files.")
            with open(root / file_name, "wb") as out:
                while block := stream.read(MB):
                    room -= len(block)
                    if room < 0:
                        raise DatasetError(f"The files are larger than {limit} MB together.")
                    out.write(block)
        if not seen:
            raise DatasetError("Choose at least one file.")
        dataset.files = [_describe(path) for path in sorted(root.iterdir())]
        dataset.content_hash = _manifest_hash(dataset.files)
        make_readable(root)
        db.add(dataset)
        db.commit()
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return dataset


def request_download(db: Session, key: str) -> Dataset:
    """Queue a catalog dataset, unless it is there or on its way already. Commits."""
    db.execute(
        insert(Dataset)
        .values(
            id=uuid.uuid4(),
            catalog_key=key,
            name=CATALOG[key].name,
            status=DatasetStatus.FAILED,
            files=[],
        )
        .on_conflict_do_nothing(index_elements=["catalog_key"])
    )
    dataset = db.scalars(select(Dataset).where(Dataset.catalog_key == key).with_for_update()).one()
    if dataset.status is DatasetStatus.FAILED:
        dataset.status, dataset.error = DatasetStatus.DOWNLOADING, None
        payload = {"dataset_id": str(dataset.id)}
        dataset.job_id = queue.enqueue(db, "download_dataset", payload).id
    db.commit()
    return dataset


def download_dataset(payload: dict[str, Any]) -> None:
    """Job handler. Safe to repeat: it starts over."""
    dataset_id = uuid.UUID(payload["dataset_id"])
    with get_sessionmaker()() as db:
        dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.status is not DatasetStatus.DOWNLOADING:
        return
    root = folder(dataset_id)
    try:
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        for file in CATALOG[dataset.catalog_key].files:
            _download(file, root / file.name)
        files = [_describe(path) for path in sorted(root.iterdir())]
        make_readable(root)
        values = {
            "status": DatasetStatus.READY,
            "files": files,
            "content_hash": _manifest_hash(files),
        }
    except Exception as exc:
        if not isinstance(exc, DatasetError):
            log.exception("could not download dataset %s", dataset_id)
        shutil.rmtree(root, ignore_errors=True)
        known = isinstance(exc, DatasetError)
        error = str(exc) if known else "Unexpected error. See the worker log."
        values = {"status": DatasetStatus.FAILED, "error": error}
    with get_sessionmaker()() as db:
        changed = db.execute(update(Dataset).where(Dataset.id == dataset_id).values(**values))
        db.commit()
    if changed.rowcount == 0:  # deleted meanwhile
        shutil.rmtree(root, ignore_errors=True)


def _download(file: CatalogFile, target: Path) -> None:
    digest, size = hashlib.sha256(), 0
    try:
        with httpx.stream("GET", file.url, timeout=30) as response, open(target, "wb") as out:
            response.raise_for_status()
            for block in response.iter_bytes():
                size += len(block)
                if size > file.size:
                    break
                digest.update(block)
                out.write(block)
    except httpx.HTTPError as exc:
        raise DatasetError(f"{file.name} could not be downloaded. Try again later.") from exc
    if size != file.size or digest.hexdigest() != file.sha256:
        raise DatasetError(f"{file.name} is not the expected file, so it was not kept.")


def delete(db: Session, dataset: Dataset) -> None:
    """Commits. Refused while generated code refers to it."""
    dataset_id = dataset.id
    db.delete(dataset)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DatasetInUse from exc
    shutil.rmtree(folder(dataset_id), ignore_errors=True)


def fail_lost_downloads() -> None:
    lost = select(Job.id).where(Job.status == JobStatus.FAILED)
    with get_sessionmaker()() as db:
        db.execute(
            update(Dataset)
            .where(Dataset.status == DatasetStatus.DOWNLOADING, Dataset.job_id.in_(lost))
            .values(status=DatasetStatus.FAILED, error="The download stopped unexpectedly.")
        )
        db.commit()
