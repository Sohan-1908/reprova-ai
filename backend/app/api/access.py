"""Who is asking, and what belongs to them.

Every item leads to one workspace, and a workspace has one owner. Something that belongs to another
person is "not found", so that nobody learns that it exists.
"""

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Annotated, TypeVar

from fastapi import Depends, HTTPException, Request
from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    AgentRun,
    Base,
    Comparison,
    Conversation,
    Dataset,
    ExperimentPlan,
    ExperimentRun,
    GeneratedProject,
    Paper,
    User,
    UserSession,
    Workspace,
)
from app.db.session import get_db

COOKIE = "reprova_session"
Item = TypeVar("Item", bound=Base)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def whoever(request: Request, db: Annotated[Session, Depends(get_db)]) -> User | None:
    """The person who is signed in, if anyone is."""
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return db.scalar(
        select(User)
        .join(UserSession)
        .where(UserSession.token_hash == token_hash(token))
        .where(UserSession.expires_at > datetime.now(UTC))
    )


Whoever = Annotated[User | None, Depends(whoever)]


def signed_in(user: Whoever) -> User:
    if user is None:
        raise HTTPException(401, "Sign in first")
    return user


SignedIn = Annotated[User, Depends(signed_in)]


def refuse_other_sites(request: Request) -> None:
    """Browsers say where a request comes from. Pages of other sites may change nothing."""
    origin = request.headers.get("sec-fetch-site", "none")
    if request.method not in ("GET", "HEAD") and origin not in ("same-origin", "none"):
        raise HTTPException(403, "This request came from another website")


def _owner(db: Session, item: Base) -> uuid.UUID | None:
    match item:
        case Workspace():
            return item.owner_id
        case Paper() | Comparison() | AgentRun():
            return _owner(db, db.get_one(Workspace, item.workspace_id))
        case Conversation(paper_id=None):
            return _owner(db, db.get_one(Workspace, item.workspace_id))
        case Conversation() | ExperimentPlan():
            return _owner(db, db.get_one(Paper, item.paper_id))
        case GeneratedProject():
            return _owner(db, db.get_one(ExperimentPlan, item.plan_id))
        case ExperimentRun():
            return _owner(db, db.get_one(GeneratedProject, item.project_id))
    raise TypeError(f"nobody can own a {type(item).__name__}")


def find(db: Session, user: User, kind: type[Item], id: uuid.UUID, missing: str) -> Item:
    """The item, if it is there and belongs to this person."""
    item = db.get(kind, id)
    # A run of scripts/run_sample.py belongs to no paper. It holds nothing of anyone.
    sample = isinstance(item, ExperimentRun) and item.project_id is None
    if item is None or not (sample or _owner(db, item) == user.id):
        raise HTTPException(404, missing)
    return item


def may_use(user: User) -> ColumnElement[bool]:
    """Datasets of the catalog are public and shared. An upload is its owner's."""
    return or_(Dataset.owner_id == user.id, Dataset.catalog_key.is_not(None))
