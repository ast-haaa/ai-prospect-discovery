"""add discovery trace to search history

Revision ID: c7ab12e9d421
Revises: fa996bbbb62b
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7ab12e9d421"
down_revision: str | Sequence[str] | None = "fa996bbbb62b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("search_history", sa.Column("trace", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("search_history", "trace")
