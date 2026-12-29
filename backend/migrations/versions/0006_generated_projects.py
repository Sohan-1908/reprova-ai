"""generated projects

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-29 20:54:05.284673

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "datasets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("catalog_key", sa.String(length=64), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "downloading",
                "ready",
                "failed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("files", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_datasets_job_id_jobs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
        sa.UniqueConstraint("catalog_key", name=op.f("uq_datasets_catalog_key")),
    )
    op.create_table(
        "generated_projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("plan_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "writing",
                "checking",
                "review",
                "failed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=True),
        sa.Column("files", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("choices", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("check_result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("repairs_left", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_generated_projects_dataset_id_datasets")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_generated_projects_job_id_jobs")
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["experiment_plans.id"],
            name=op.f("fk_generated_projects_plan_id_experiment_plans"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_generated_projects")),
    )
    op.create_index(
        "ix_generated_projects_plan_id", "generated_projects", ["plan_id"], unique=False
    )
    op.add_column("experiment_runs", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.add_column(
        "experiment_runs", sa.Column("approved_hash", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "experiment_runs", sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.create_index(
        "ix_experiment_runs_project_id", "experiment_runs", ["project_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_experiment_runs_project_id_generated_projects"),
        "experiment_runs",
        "generated_projects",
        ["project_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("fk_experiment_runs_project_id_generated_projects"),
        "experiment_runs",
        type_="foreignkey",
    )
    op.drop_index("ix_experiment_runs_project_id", table_name="experiment_runs")
    op.drop_column("experiment_runs", "data")
    op.drop_column("experiment_runs", "approved_hash")
    op.drop_column("experiment_runs", "project_id")
    op.drop_index("ix_generated_projects_plan_id", table_name="generated_projects")
    op.drop_table("generated_projects")
    op.drop_table("datasets")
