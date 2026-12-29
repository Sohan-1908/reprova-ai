import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db

log = logging.getLogger("reprova.api")
router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    pgvector: str | None = None


@router.get("/health")
def health(response: Response, db: Annotated[Session, Depends(get_db)]) -> Health:
    try:
        version = db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    except SQLAlchemyError:
        log.exception("health check could not reach the database")
        version = None
    if version is None:
        response.status_code = 503
        return Health(status="unavailable")
    return Health(status="ok", pgvector=version)
