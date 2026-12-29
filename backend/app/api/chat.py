import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.papers import FoundPaper
from app.chat import graph
from app.core import llm
from app.core.config import get_settings
from app.db.models import Conversation, Exchange, PaperStatus
from app.db.session import get_db
from app.schemas.chat import AskRequest, ChatSettings, ConversationRead, ExchangeRead

router = APIRouter(tags=["chat"])
Db = Annotated[Session, Depends(get_db)]


def find_conversation(conversation_id: uuid.UUID, db: Db) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    return conversation


FoundConversation = Annotated[Conversation, Depends(find_conversation)]


def exchanges(db: Session, conversation_id: uuid.UUID) -> Sequence[Exchange]:
    query = select(Exchange).where(Exchange.conversation_id == conversation_id)
    return db.scalars(query.order_by(Exchange.created_at)).all()


@router.get("/chat/settings")
def chat_settings() -> ChatSettings:
    source = llm.provider()
    return ChatSettings(provider=source.name, model=get_settings().llm_model, ready=source.ready)


@router.post("/papers/{paper_id}/questions", status_code=201, response_model=ExchangeRead)
def ask_question(paper: FoundPaper, body: AskRequest, db: Db) -> Exchange:
    """Answers from the paper's own passages. Takes a few seconds, more if the LLM is busy."""
    if paper.status is not PaperStatus.READY:
        raise HTTPException(409, "This paper is still being processed")
    conversation = None
    history: list[tuple[str, str]] = []
    if body.conversation_id:
        conversation = find_conversation(body.conversation_id, db)
        if conversation.paper_id != paper.id:
            raise HTTPException(404, "Conversation not found")
        history = [
            (e.question, " ".join(s["text"] for s in e.statements) or "No answer was found.")
            for e in exchanges(db, conversation.id)
        ]
    db.commit()  # do not hold a database connection while waiting for the LLM

    try:
        result = graph.ask(paper.id, paper.title, body.question, history)
    except llm.LlmError as exc:
        raise HTTPException(503, str(exc)) from exc

    try:
        if conversation is None:
            conversation = Conversation(paper_id=paper.id, title=body.question)
            db.add(conversation)
            db.flush()
        exchange = Exchange(
            conversation_id=conversation.id,
            question=body.question,
            search_query=result["query"],
            statements=[s.model_dump(mode="json") for s in result["statements"]],
            missing=result["reply"].missing,
            removed=len(result["removed"]),
            passages=[str(p.chunk_id) for p in result["passages"]],
            model=get_settings().llm_model,
        )
        db.add(exchange)
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(404, "The paper or conversation was deleted") from exc
    db.refresh(exchange)
    return exchange


@router.get("/papers/{paper_id}/conversations", response_model=list[ConversationRead])
def list_conversations(paper: FoundPaper, db: Db) -> Sequence[Conversation]:
    query = select(Conversation).where(Conversation.paper_id == paper.id)
    return db.scalars(query.order_by(Conversation.created_at.desc())).all()


@router.get("/conversations/{conversation_id}", response_model=list[ExchangeRead])
def get_conversation(conversation: FoundConversation, db: Db) -> Sequence[Exchange]:
    return exchanges(db, conversation.id)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation: FoundConversation, db: Db) -> None:
    db.delete(conversation)
    db.commit()
