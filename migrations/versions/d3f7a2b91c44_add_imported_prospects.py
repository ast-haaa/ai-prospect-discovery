"""add imported prospects

Revision ID: d3f7a2b91c44
Revises: c7ab12e9d421
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d3f7a2b91c44"
down_revision: str | Sequence[str] | None = "c7ab12e9d421"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "imported_prospects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("identity", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_value", sa.String(length=254), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("prospect", sa.JSON(), nullable=True),
        sa.Column("trace", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "identity", name="uq_import_owner_identity"),
    )
    op.create_index(
        "ix_import_user_created",
        "imported_prospects",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_imported_prospects_user_id"),
        "imported_prospects",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_imported_prospects_user_id"),
        table_name="imported_prospects",
    )
    op.drop_index("ix_import_user_created", table_name="imported_prospects")
    op.drop_table("imported_prospects")
