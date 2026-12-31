"""Accounts of the people who use this installation. The first one owns what was there before."""

import secrets
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.api.access import COOKIE, SignedIn, Whoever, token_hash
from app.core.passwords import hash_password, matches
from app.db.models import Dataset, User, UserSession, Workspace
from app.db.session import get_db

router = APIRouter(tags=["account"])
Db = Annotated[Session, Depends(get_db)]
STAYS = timedelta(days=30)
TRIES, WINDOW = 10, 15 * 60  # wrong passwords for one name, and the seconds they count for
_wrong: defaultdict[str, list[float]] = defaultdict(list)

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=60)
]
NewPassword = Annotated[str, StringConstraints(min_length=10, max_length=200)]


class NewAccount(BaseModel):
    name: Name
    password: NewPassword


class Credentials(BaseModel):
    name: Name
    password: Annotated[str, StringConstraints(max_length=200)]


class PasswordChange(BaseModel):
    old: Annotated[str, StringConstraints(max_length=200)]
    new: NewPassword


class AccountRead(BaseModel):
    name: str | None  # of the person who is signed in
    exists: bool  # false until the first account is made


def _any(db: Session) -> bool:
    return db.scalar(select(User.id).limit(1)) is not None


def _check(db: Session, name: str, password: str) -> User:
    """Too many wrong passwords for a name have to wait, whether the name exists or not."""
    now = time.monotonic()
    _wrong[name] = [at for at in _wrong[name] if now - at < WINDOW]
    if len(_wrong[name]) >= TRIES:
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
    user = db.scalar(select(User).where(User.name == name))
    if not matches(password, user and user.password_hash):
        _wrong[name].append(now)
        raise HTTPException(401, "The name or password is wrong")
    del _wrong[name]
    return user


def _start_session(db: Session, user: User, response: Response) -> None:
    now = datetime.now(UTC)
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=token_hash(token), user_id=user.id, expires_at=now + STAYS))
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(STAYS.total_seconds()),
        path="/api",
        httponly=True,
        samesite="strict",
    )


@router.get("/account")
def get_account(user: Whoever, db: Db) -> AccountRead:
    return AccountRead(name=user and user.name, exists=user is not None or _any(db))


@router.post("/account", status_code=201)
def create_account(body: NewAccount, user: Whoever, db: Db, response: Response) -> AccountRead:
    """Open to anyone until the first account exists. After that, someone signed in adds others."""
    db.execute(text("LOCK TABLE users IN EXCLUSIVE MODE"))
    first = not _any(db)
    if not first and user is None:
        raise HTTPException(401, "Someone with an account has to add yours")
    if db.scalar(select(User.id).where(User.name == body.name)):
        raise HTTPException(409, "This name is taken")
    made = User(name=body.name, password_hash=hash_password(body.password))
    db.add(made)
    db.flush()
    if first:
        db.execute(update(Workspace).where(Workspace.owner_id.is_(None)).values(owner_id=made.id))
        uploads = (Dataset.owner_id.is_(None), Dataset.catalog_key.is_(None))
        db.execute(update(Dataset).where(*uploads).values(owner_id=made.id))
        _start_session(db, made, response)
    db.commit()
    return AccountRead(name=made.name if user is None else user.name, exists=True)


@router.post("/session", status_code=201)
def sign_in(body: Credentials, db: Db, response: Response) -> AccountRead:
    user = _check(db, body.name, body.password)
    _start_session(db, user, response)
    db.commit()
    return AccountRead(name=user.name, exists=True)


@router.delete("/session", status_code=204)
def sign_out(request: Request, db: Db, response: Response) -> None:
    if token := request.cookies.get(COOKIE):
        db.execute(delete(UserSession).where(UserSession.token_hash == token_hash(token)))
        db.commit()
    response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")


@router.put("/account/password", status_code=204)
def change_password(body: PasswordChange, user: SignedIn, db: Db, response: Response) -> None:
    """Signs this account out everywhere else."""
    _check(db, user.name, body.old)
    user.password_hash = hash_password(body.new)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    _start_session(db, user, response)
    db.commit()
