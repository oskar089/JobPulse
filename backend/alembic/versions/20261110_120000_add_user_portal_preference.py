"""Add user_portal_preference for per-user built-in portal toggles.

Revision ID: 006
Revises: 005
Create Date: 2026-11-10 12:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_portal_preference",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("user.id", name="fk_user_portal_preference_user", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "portal_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("portal.id", name="fk_user_portal_preference_portal", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("user_id", "portal_id", name="uq_user_portal_preference_user_portal"),
    )


def downgrade() -> None:
    op.drop_table("user_portal_preference")
