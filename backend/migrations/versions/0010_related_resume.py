"""related papers, links from plan steps to code, runs that continue an earlier one

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())
NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "related_searches",
        sa.Column("paper_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("found", JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint(
            "status IN ('working', 'done', 'failed')", name=op.f("ck_related_searches_status")
        ),
        sa.ForeignKeyConstraint(
            ["paper_id"],
            ["papers.id"],
            name=op.f("fk_related_searches_paper_id_papers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_related_searches_job_id_jobs")
        ),
        sa.PrimaryKeyConstraint("paper_id", name=op.f("pk_related_searches")),
    )
    op.add_column(
        "generated_projects", sa.Column("step_links", JSON, server_default="[]", nullable=False)
    )
    op.add_column("experiment_runs", sa.Column("resumed", JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("experiment_runs", "resumed")
    op.drop_column("generated_projects", "step_links")
    op.drop_table("related_searches")
