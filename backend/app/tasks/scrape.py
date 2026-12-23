"""Celery task: scrape a portal and persist StoredJob rows."""

import logging
import re

from sqlalchemy import func, select

from app.celery_app import celery_app
from app.database import async_session_factory
from app.models import PipelineRun, Portal, StoredJob
from app.scrapers.engine import PortalSelectors, ScraperEngine
from app.tasks import run_async

logger = logging.getLogger(__name__)

_SCRAPE_FAILED = "Scraping the portal failed. Check its URL and selectors."

# Portals rate-limit posting pages, so each run reads a few and later runs continue
MAX_DESCRIPTIONS_PER_RUN = 10


def sanitize(text: str | None) -> str:
    """Strip control characters from scraped text fields."""
    if not text:
        return text or ""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)


@celery_app.task(
    bind=True, max_retries=3, default_retry_delay=60, acks_late=True, reject_on_worker_lost=True
)
def scrape_portal(
    self,  # noqa: ARG001 — Celery task instance (used by .retry())
    portal_id: str,
    user_id: str,
    pipeline_run_id: str,
) -> dict:
    """Scrape a portal and store job listings.

    Retries up to 3 times (60 s delay) on transient failures.
    """
    return run_async(_scrape_portal(portal_id, user_id, pipeline_run_id))


async def _fill_missing_descriptions(portal_id: str, external_ids: set[str], selector: str) -> None:
    """Complete listed jobs stored without a description from their posting pages."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(StoredJob.id, StoredJob.url)
            .where(
                StoredJob.portal_id == portal_id,
                StoredJob.external_id.in_(external_ids),
                StoredJob.description == "",
            )
            # Random order keeps unreadable postings from blocking the others forever
            .order_by(func.random())
            .limit(MAX_DESCRIPTIONS_PER_RUN)
        )
        pending = {job_id: url for job_id, url in result.all()}
    if not pending:
        return

    try:
        async with ScraperEngine(headless=True, timeout=30000) as engine:
            descriptions = await engine.fetch_descriptions(list(pending.values()), selector)
    except Exception as exc:
        logger.error("Reading postings failed for portal %s: %s", portal_id, exc)
        return

    async with async_session_factory() as session:
        result = await session.execute(select(StoredJob).where(StoredJob.id.in_(pending)))
        for job in result.scalars():
            # Unread postings stay untouched: a concurrent run may have completed them
            if job.url in descriptions:
                job.description = sanitize(descriptions[job.url])
        await session.commit()
    logger.info("Read %d of %d postings from portal %s", len(descriptions), len(pending), portal_id)


async def _scrape_portal(
    portal_id: str,
    user_id: str,
    pipeline_run_id: str,
) -> dict:
    """Async implementation — called by the Celery task or the orchestrator."""

    # --- Load pipeline + portal ---
    async with async_session_factory() as session:
        pipeline = await session.get(PipelineRun, pipeline_run_id)
        if pipeline is None:
            raise ValueError(f"PipelineRun {pipeline_run_id} not found")
        pipeline.status = "scraping"
        pipeline.error_step = None
        pipeline.error_msg = None

        portal = await session.get(Portal, portal_id)
        if portal is None:
            pipeline.status = "failed"
            pipeline.error_step = "scrape"
            pipeline.error_msg = f"Portal {portal_id} not found"
            await session.commit()
            return {"status": "failed", "error": f"Portal {portal_id} not found"}

        raw = portal.selectors
        selectors = PortalSelectors(
            job_card=raw.get("job_card", ""),
            title=raw.get("title", ""),
            company=raw.get("company", ""),
            location=raw.get("location"),
            description=raw.get("description", ""),
            url=raw.get("url", ""),
            salary=raw.get("salary"),
            posted_date=raw.get("posted_date"),
            apply_button=raw.get("apply_button"),
        )
        detail_selector = raw.get("detail_description")
        listing_url = portal.job_listing_url
        await session.commit()

    # --- Run the scraper (I/O-bound, no session held) ---
    try:
        async with ScraperEngine(headless=True, timeout=30000) as engine:
            scraped = await engine.scrape(listing_url, selectors, max_results=50)
    except Exception as exc:
        logger.error("Scrape failed for portal %s: %s", portal_id, exc)
        async with async_session_factory() as session:
            pipeline = await session.get(PipelineRun, pipeline_run_id)
            if pipeline:
                pipeline.status = "failed"
                pipeline.error_step = "scrape"
                pipeline.error_msg = _SCRAPE_FAILED
                await session.commit()
        return {"status": "failed", "error": _SCRAPE_FAILED, "jobs_found": 0}

    # --- Persist new StoredJobs ---
    stored = 0
    seen_external_ids: set[str] = set()
    async with async_session_factory() as session:
        for sj in scraped:
            if sj.external_id:
                if sj.external_id in seen_external_ids:
                    continue
                seen_external_ids.add(sj.external_id)
                existing = await session.execute(
                    select(StoredJob).where(
                        StoredJob.portal_id == portal_id,
                        StoredJob.external_id == sj.external_id,
                    ),
                )
                if existing.scalar_one_or_none():
                    continue

            job = StoredJob(
                portal_id=portal_id,
                external_id=sj.external_id,
                title=sanitize(sj.title),
                company=sanitize(sj.company),
                location=sj.location,
                description=sanitize(sj.description),
                url=sj.url,
                salary_range=sj.salary_range,
                language=sj.language,
            )
            session.add(job)
            stored += 1

        pipeline = await session.get(PipelineRun, pipeline_run_id)
        if pipeline:
            pipeline.steps = {
                **(pipeline.steps or {}),
                "scrape": {
                    "status": "completed",
                    "jobs_found": len(scraped),
                    "jobs_stored": stored,
                },
            }
            await session.commit()

    if detail_selector and seen_external_ids:
        await _fill_missing_descriptions(portal_id, seen_external_ids, detail_selector)

    logger.info("Scraped %d jobs from portal %s (%d new)", len(scraped), portal_id, stored)
    return {"status": "completed", "jobs_found": len(scraped), "jobs_stored": stored}
