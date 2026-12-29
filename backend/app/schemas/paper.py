import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.db.models import ChunkType, PaperSource, PaperStatus
from app.ingestion.pdf import Region


class ArxivRequest(BaseModel):
    url: str


class PaperRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    source: PaperSource
    source_url: str | None
    file_name: str | None
    status: PaperStatus
    error: str | None
    title: str | None
    authors: list[str]
    abstract: str | None
    year: int | None
    page_count: int | None
    extraction_warnings: list[str]
    created_at: datetime


class SectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    parent_id: uuid.UUID | None
    heading: str
    page_start: int
    page_end: int


class ChunkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    section_id: uuid.UUID | None
    content_type: ChunkType
    text: str
    page_start: int
    page_end: int
    regions: list[Region]


class PaperContent(BaseModel):
    sections: list[SectionRead]
    chunks: list[ChunkRead]
