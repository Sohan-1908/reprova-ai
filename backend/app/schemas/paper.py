import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.db.models import ChunkType, PaperSource, PaperStatus, SearchStatus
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
    tags: list[str]
    created_at: datetime


class PaperEdit(BaseModel):
    tags: Annotated[
        list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]],
        Field(max_length=10),
    ]


class RelatedRequest(BaseModel):
    words: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]


class RelatedPaper(BaseModel):
    arxiv_id: str
    title: str
    authors: list[str]
    abstract: str
    year: int
    cited: bool  # by the paper it was found for
    paper_id: uuid.UUID | None = None  # if it is in the library already


class RelatedRead(BaseModel):
    words: str  # of the latest search, or a suggestion for the first
    status: SearchStatus | None  # none before the first search
    error: str | None
    found: list[RelatedPaper]


class FoundPassage(BaseModel):
    paper_id: uuid.UUID
    paper_title: str
    chunk_id: uuid.UUID
    page: int
    section: str | None
    text: str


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
