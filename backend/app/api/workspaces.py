import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.access import SignedIn, find
from app.api.papers import remove_paper
from app.db.models import Paper, Workspace
from app.db.session import get_db
from app.schemas.workspace import WorkspaceCreate, WorkspaceRead, WorkspaceSummary

router = APIRouter(prefix="/workspaces", tags=["workspaces"])
Db = Annotated[Session, Depends(get_db)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=WorkspaceRead)
def create_workspace(body: WorkspaceCreate, user: SignedIn, db: Db) -> Workspace:
    workspace = Workspace(name=body.name, owner_id=user.id)
    db.add(workspace)
    db.commit()
    return workspace


@router.get("")
def list_workspaces(user: SignedIn, db: Db) -> list[WorkspaceSummary]:
    query = (
        select(Workspace, func.count(Paper.id))
        .outerjoin(Paper)
        .where(Workspace.owner_id == user.id)
        .group_by(Workspace.id)
        .order_by(Workspace.created_at.desc())
    )
    return [
        WorkspaceSummary.model_validate({**workspace.__dict__, "paper_count": count})
        for workspace, count in db.execute(query)
    ]


def find_workspace(workspace_id: uuid.UUID, user: SignedIn, db: Db) -> Workspace:
    return find(db, user, Workspace, workspace_id, "Workspace not found")


FoundWorkspace = Annotated[Workspace, Depends(find_workspace)]


@router.get("/{workspace_id}", response_model=WorkspaceRead)
def get_workspace(workspace: FoundWorkspace) -> Workspace:
    return workspace


@router.patch("/{workspace_id}", response_model=WorkspaceRead)
def rename_workspace(workspace: FoundWorkspace, body: WorkspaceCreate, db: Db) -> Workspace:
    workspace.name = body.name
    db.commit()
    return workspace


@router.delete("/{workspace_id}", status_code=204)
def delete_workspace(workspace: FoundWorkspace, db: Db) -> None:
    """Also deletes its papers with everything that belongs to them, including files."""
    for paper in db.scalars(select(Paper).where(Paper.workspace_id == workspace.id)).all():
        remove_paper(db, paper)
    db.delete(workspace)
    db.commit()
