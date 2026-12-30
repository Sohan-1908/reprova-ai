"""paper profiles, comparisons, questions to a whole workspace, tags

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())
NOW = sa.text("now()")


def _agents(names: Sequence[str]) -> None:
    listed = ", ".join(f"'{name}'" for name in names)
    op.drop_constraint(op.f("ck_agent_runs_agent"), "agent_runs", type_="check")
    op.create_check_constraint(op.f("ck_agent_runs_agent"), "agent_runs", f"agent IN ({listed})")


def upgrade() -> None:
    op.create_table(
        "paper_profiles",
        sa.Column("paper_id", sa.Uuid(), nullable=False),
        sa.Column("entries", JSON, nullable=False),
        sa.Column("steps", JSON, nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_paper_profiles_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("paper_id", name=op.f("pk_paper_profiles")),
    )
    op.create_table(
        "comparisons",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("paper_ids", JSON, nullable=False),
        sa.Column("focus", sa.Text(), nullable=True),
        sa.Column("papers", JSON, nullable=False),
        sa.Column("points", JSON, nullable=False),
        sa.Column("removed", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_comparisons_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comparisons")),
    )
    op.create_index("ix_comparisons_workspace_id", "comparisons", ["workspace_id"])
    op.add_column("papers", sa.Column("tags", JSON, server_default="[]", nullable=False))
    op.alter_column("conversations", "paper_id", nullable=True)
    op.add_column("conversations", sa.Column("workspace_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_conversations_workspace_id_workspaces"),
        "conversations",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        op.f("ck_conversations_one_subject"),
        "conversations",
        "(paper_id IS NULL) <> (workspace_id IS NULL)",
    )
    op.add_column("agent_runs", sa.Column("comparison_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_agent_runs_comparison_id_comparisons"),
        "agent_runs",
        "comparisons",
        ["comparison_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column(
        "agent_runs", sa.Column("tokens", sa.Integer(), server_default="0", nullable=False)
    )
    _agents(["supervisor", "research", "analyst", "comparer", "critic"])


def downgrade() -> None:
    op.execute("DELETE FROM agent_runs WHERE agent IN ('analyst', 'comparer')")
    _agents(["supervisor", "research", "critic"])
    op.drop_column("agent_runs", "tokens")
    op.drop_column("agent_runs", "comparison_id")
    op.execute("DELETE FROM conversations WHERE paper_id IS NULL")
    op.drop_constraint(op.f("ck_conversations_one_subject"), "conversations", type_="check")
    op.drop_column("conversations", "workspace_id")
    op.alter_column("conversations", "paper_id", nullable=False)
    op.drop_column("papers", "tags")
    op.drop_table("comparisons")
    op.drop_table("paper_profiles")
