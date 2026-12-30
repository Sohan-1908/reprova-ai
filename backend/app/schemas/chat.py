import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.agents.loop import Step
from app.retrieval.quotes import CheckedStatement


class AskRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)
    ]
    conversation_id: uuid.UUID | None = None  # none starts a new conversation


class ExchangeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    question: str
    search_query: str
    statements: list[CheckedStatement]
    missing: str | None
    removed: int
    passages: list[uuid.UUID]
    model: str
    steps: list[Step]  # what the research agent did
    created_at: datetime


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    created_at: datetime


class ChatSettings(BaseModel):
    provider: str
    model: str
    ready: bool
