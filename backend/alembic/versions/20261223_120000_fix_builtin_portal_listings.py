"""Point the LinkedIn and Computrabajo built-in portals at working public listings.

The previous LinkedIn selectors only exist in the signed-in view, and the previous
Computrabajo URL redirects to its home page, so neither ever returned a job.

Revision ID: 008
Revises: 007
Create Date: 2026-12-23 12:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LISTINGS: dict[str, dict[str, dict]] = {
    "LinkedIn": {
        "old": {
            "base_url": "https://www.linkedin.com",
            "job_listing_url": "https://www.linkedin.com/jobs/",
            "selectors": {
                "job_card": "li[data-occludable-job-id]",
                "title": "a.job-card-list__title",
                "company": "a.job-card-container__company-name",
                "location": "li.job-card-container__metadata-item",
                "description": None,
                "url": "a.job-card-list__title",
                "salary": None,
                "posted_date": "time",
                "apply_button": None,
            },
        },
        "new": {
            "base_url": "https://www.linkedin.com",
            "job_listing_url": "https://www.linkedin.com/jobs/search?location=Argentina",
            "selectors": {
                "job_card": "div.base-search-card",
                "title": "h3.base-search-card__title",
                "company": "h4.base-search-card__subtitle",
                "location": "span.job-search-card__location",
                "description": None,
                "url": "a.base-card__full-link",
                "salary": None,
                "posted_date": "time",
                "apply_button": None,
            },
        },
    },
    "Computrabajo": {
        "old": {
            "base_url": "https://www.computrabajo.com.ar",
            "job_listing_url": "https://www.computrabajo.com.ar/empleos",
            "selectors": {
                "job_card": "article[data-id-oferta]",
                "title": "h2 a",
                "company": "p[class*='empr']",
                "location": "p[class*='loc']",
                "description": "div[class*='descripcion']",
                "url": "h2 a",
                "salary": "p[class*='sal']",
                "posted_date": "span[class*='fecha']",
                "apply_button": None,
            },
        },
        "new": {
            "base_url": "https://ar.computrabajo.com",
            "job_listing_url": "https://ar.computrabajo.com/empleos-en-capital-federal",
            "selectors": {
                "job_card": "article.box_offer",
                "title": "h2 a",
                "company": "a[offer-grid-article-company-url]",
                "location": "p.fs16.mt5:not(.dFlex) span.mr10",
                "description": None,
                "url": "h2 a",
                "salary": None,
                "posted_date": None,
                "apply_button": None,
            },
        },
    },
}

portal = sa.table(
    "portal",
    sa.column("name", sa.String),
    sa.column("base_url", sa.String),
    sa.column("job_listing_url", sa.String),
    sa.column("selectors", sa.JSON),
    sa.column("is_builtin", sa.Boolean),
)


def _replace_listings(current: str, target: str) -> None:
    """Swap built-in listings, skipping rows whose URL was edited by hand."""
    for name, versions in LISTINGS.items():
        op.execute(
            portal.update()
            .where(
                portal.c.is_builtin.is_(True),
                portal.c.name == name,
                portal.c.job_listing_url == versions[current]["job_listing_url"],
            )
            .values(**versions[target])
        )


def upgrade() -> None:
    _replace_listings("old", "new")


def downgrade() -> None:
    _replace_listings("new", "old")
