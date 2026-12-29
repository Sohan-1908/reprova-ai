import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Workspace
from app.db.session import get_db
from app.schemas.workspace import WorkspaceCreate, WorkspaceRead

router = APIRouter(prefix="/workspaces", tags=["workspaces"])
Db = Annotated[Session, Depends(get_db)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=WorkspaceRead)
def create_workspace(body: WorkspaceCreate, db: Db) -> Workspace:
    workspace = Workspace(name=body.name)
    db.add(workspace)
    db.commit()
    return workspace


@router.get("", response_model=list[WorkspaceRead])
def list_workspaces(db: Db) -> Sequence[Workspace]:
    return db.scalars(select(Workspace).order_by(Workspace.created_at.desc())).all()


@router.get("/{workspace_id}", response_model=WorkspaceRead)
def get_workspace(workspace_id: uuid.UUID, db: Db) -> Workspace:
    workspace = db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(404, "Workspace not found")
    return workspace
