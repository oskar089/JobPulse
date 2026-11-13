"""Add profile deal_breakers, application match_details and follow-up tracking.

Revision ID: 007
Revises: 006
Create Date: 2026-11-13 12:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "profile",
        sa.Column(
            "deal_breakers",
            postgresql.JSON(),
            server_default=sa.text("'[]'::json"),
            nullable=False,
        ),
    )
    op.add_column("application", sa.Column("match_details", postgresql.JSON(), nullable=True))
    op.add_column(
        "application",
        sa.Column("follow_up_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "application",
        sa.Column("last_follow_up_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("application", "last_follow_up_at")
    op.drop_column("application", "follow_up_count")
    op.drop_column("application", "match_details")
    op.drop_column("profile", "deal_breakers")
