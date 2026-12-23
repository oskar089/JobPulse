"""Read LinkedIn and Computrabajo descriptions from the posting page.

Their listing cards have no description, which kept every match score too low.

Revision ID: 009
Revises: 008
Create Date: 2026-12-23 13:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

KEY = "detail_description"
# Built-in listing URL -> description selector on its posting pages
DETAIL_SELECTORS: dict[str, str] = {
    "https://www.linkedin.com/jobs/search?location=Argentina": "div.show-more-less-html__markup",
    "https://ar.computrabajo.com/empleos-en-capital-federal": "div[div-link='oferta']",
}

portal = sa.table(
    "portal",
    sa.column("id", sa.String),
    sa.column("job_listing_url", sa.String),
    sa.column("selectors", sa.JSON),
    sa.column("is_builtin", sa.Boolean),
)


def _set_detail_selector(enabled: bool) -> None:
    """Add or remove the detail selector, keeping every other stored selector."""
    connection = op.get_bind()
    rows = connection.execute(
        sa.select(
            sa.cast(portal.c.id, sa.String), portal.c.job_listing_url, portal.c.selectors
        ).where(portal.c.is_builtin.is_(True), portal.c.job_listing_url.in_(DETAIL_SELECTORS))
    ).all()
    for portal_id, url, stored in rows:
        selectors = {key: value for key, value in stored.items() if key != KEY}
        if enabled:
            selectors[KEY] = DETAIL_SELECTORS[url]
        connection.execute(
            portal.update()
            .where(sa.cast(portal.c.id, sa.String) == portal_id)
            .values(selectors=selectors)
        )


def upgrade() -> None:
    _set_detail_selector(enabled=True)


def downgrade() -> None:
    _set_detail_selector(enabled=False)
