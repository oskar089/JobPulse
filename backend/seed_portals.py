"""Seed the database with built-in job portals for Argentina."""
import asyncio
import sys

# Windows consoles default to cp1252, which cannot encode the emoji used in
# the success prints. Force UTF-8 so the script completes cleanly.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

# Same DB URL as the app config
DATABASE_URL = settings.database_url

from app.models.portal import Portal

BUILTIN_PORTALS = [
    {
        "name": "Bumeran",
        "base_url": "https://www.bumeran.com.ar",
        "job_listing_url": "https://www.bumeran.com.ar/empleos/",
        "selectors": {
            "job_card": "a[href*='/empleos/'][href$='.html']",
            "title": "h2",
            "company": "h3",
            "location": None,
            "description": "p",
            "url": "a[href*='/empleos/']",
            "salary": None,
            "posted_date": None,
            "apply_button": None,
        },
    },
    {
        "name": "Computrabajo",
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
            "detail_description": "div[div-link='oferta']",
        },
        "is_enabled": False,
    },
    {
        "name": "Infojobs",
        "base_url": "https://www.infojobs.net",
        "job_listing_url": "https://www.infojobs.net/ofertas-trabajo",
        "selectors": {
            "job_card": "div.ij-OfferCardContent",
            "title": "a.ij-OfferCardContent-description-link span.ij-OfferCardContent-description-title-link",
            "company": "a.ij-OfferCardContent-description-subtitle-link",
            "location": "ul.ij-OfferCardContent-description-list li",
            "description": "p.ij-OfferCardContent-description-description",
            "url": "a.ij-OfferCardContent-description-link",
            "salary": None,
            "posted_date": None,
            "apply_button": None,
        },
    },
    {
        "name": "LinkedIn",
        "base_url": "https://www.linkedin.com",
        "job_listing_url": "https://www.linkedin.com/jobs/search?location=Argentina",
        # Public (signed-out) search results: scraping never logs into LinkedIn.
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
            "detail_description": "div.show-more-less-html__markup",
        },
    },
]


async def seed() -> None:
    engine = create_async_engine(DATABASE_URL, echo=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        result = await session.execute(select(Portal.name).where(Portal.is_builtin.is_(True)))
        existing_names = set(result.scalars().all())
        missing = [p for p in BUILTIN_PORTALS if p["name"] not in existing_names]

        if not missing:
            print("✅ Built-in portals already exist, skipping seed.")
            await engine.dispose()
            return

        for p in missing:
            portal = Portal(
                name=p["name"],
                base_url=p["base_url"],
                job_listing_url=p["job_listing_url"],
                selectors=p["selectors"],
                is_builtin=True,
                is_enabled=p.get("is_enabled", True),
                scrape_interval_min=60,
            )
            session.add(portal)
            print(f"  + {p['name']} ({'enabled' if portal.is_enabled else 'disabled'})")

        await session.commit()
        print(f"\n✅ Seeded {len(missing)} built-in portals.")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
