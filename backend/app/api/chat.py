import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import service
from app.api.papers import FoundPaper
from app.core import llm
from app.core.config import get_settings
from app.db.models import Conversation, Exchange
from app.db.session import get_db
from app.schemas.chat import ChatSettings, ConversationRead, ExchangeRead

router = APIRouter(tags=["chat"])
Db = Annotated[Session, Depends(get_db)]


def find_conversation(conversation_id: uuid.UUID, db: Db) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    return conversation


FoundConversation = Annotated[Conversation, Depends(find_conversation)]


@router.get("/chat/settings")
def chat_settings() -> ChatSettings:
    source = llm.provider()
    return ChatSettings(provider=source.name, model=get_settings().llm_model, ready=source.ready)


@router.get("/papers/{paper_id}/conversations", response_model=list[ConversationRead])
def list_conversations(paper: FoundPaper, db: Db) -> Sequence[Conversation]:
    query = select(Conversation).where(Conversation.paper_id == paper.id)
    return db.scalars(query.order_by(Conversation.created_at.desc())).all()


@router.get("/conversations/{conversation_id}", response_model=list[ExchangeRead])
def get_conversation(conversation: FoundConversation, db: Db) -> Sequence[Exchange]:
    return service.exchanges(db, conversation.id)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation: FoundConversation, db: Db) -> None:
    db.delete(conversation)
    db.commit()
