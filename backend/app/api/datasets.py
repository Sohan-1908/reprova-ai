import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from pydantic import StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.access import SignedIn, may_use
from app.db.models import Dataset
from app.db.session import get_db
from app.experiments import datasets
from app.schemas.project import CatalogRead, DatasetRead

router = APIRouter(prefix="/datasets", tags=["datasets"])
Db = Annotated[Session, Depends(get_db)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


@router.get("", response_model=list[DatasetRead])
def list_datasets(user: SignedIn, db: Db) -> Sequence[Dataset]:
    return db.scalars(select(Dataset).where(may_use(user)).order_by(Dataset.created_at)).all()


@router.post("", status_code=201, response_model=DatasetRead)
def upload_dataset(
    name: Annotated[Name, Form()], files: list[UploadFile], user: SignedIn, db: Db
) -> Dataset:
    given = [(file.filename or "", file.file) for file in files]
    try:
        return datasets.add_upload(db, name, given, user.id)
    except datasets.DatasetError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/catalog")
def list_catalog() -> list[CatalogRead]:
    return [
        CatalogRead(key=key, source=entry.files[0].url.rsplit("/", 1)[0], **vars(entry))
        for key, entry in datasets.CATALOG.items()
    ]


@router.post("/catalog/{key}", status_code=202, response_model=DatasetRead)
def download_dataset(key: str, db: Db) -> Dataset:
    """Nothing is downloaded until the user asks for it here."""
    if key not in datasets.CATALOG:
        raise HTTPException(404, "Dataset not found")
    return datasets.request_download(db, key)


@router.delete("/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: uuid.UUID, user: SignedIn, db: Db) -> None:
    dataset = db.scalar(select(Dataset).where(Dataset.id == dataset_id, may_use(user)))
    if dataset is None:
        raise HTTPException(404, "Dataset not found")
    try:
        datasets.delete(db, dataset)
    except datasets.DatasetInUse as exc:
        raise HTTPException(409, "Generated code uses this dataset. Delete that first.") from exc
