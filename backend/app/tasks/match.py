"""Celery task: match stored jobs against user profile and create applications."""

import logging
import uuid

from sqlalchemy import select

from app.celery_app import celery_app
from app.config import settings
from app.database import async_session_factory
from app.matching.engine import EXPIRED_FLAG, MatcherEngine
from app.models import Application, PipelineRun, Profile, StoredJob
from app.security.posting_integrity import inspect_posting
from app.tasks import run_async

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True, max_retries=2, default_retry_delay=30, acks_late=True, reject_on_worker_lost=True
)
def match_applications(
    self,  # noqa: ARG001
    user_id: str,
    pipeline_run_id: str,
) -> dict:
    """Score scraped jobs against the user's profile and create applications."""
    return run_async(_match_applications(user_id, pipeline_run_id))


async def _match_applications(
    user_id: str,
    pipeline_run_id: str,
) -> dict:
    engine = MatcherEngine()
    threshold = settings.match_threshold

    async with async_session_factory() as session:
        pipeline = await session.get(PipelineRun, pipeline_run_id)
        if pipeline is None:
            raise ValueError(f"PipelineRun {pipeline_run_id} not found")
        pipeline.status = "matching"

        # Load profile
        result = await session.execute(
            select(Profile).where(Profile.user_id == user_id),
        )
        profile = result.scalar_one_or_none()
        if profile is None:
            pipeline.status = "failed"
            pipeline.error_step = "match"
            pipeline.error_msg = "User profile not found"
            await session.commit()
            return {"status": "failed", "error": "Profile not found"}

        profile_dict = {
            "target_roles": profile.target_roles,
            "tech_stack": profile.tech_stack,
            "headline": profile.headline or "",
            "summary": profile.summary or "",
            "skills": profile.skills or [],
            "work_experience": profile.work_experience or [],
            "experience_level": profile.experience_level,
            "locations": profile.locations,
            "remote_only": profile.remote_only,
            "languages": profile.languages,
            "deal_breakers": profile.deal_breakers or [],
        }

        # Load scraped jobs for this pipeline's portal
        portal_id = pipeline.portal_id
        result = await session.execute(
            select(StoredJob).where(
                StoredJob.portal_id == portal_id,
            ),
        )
        jobs = result.scalars().all()

        # Jobs the user already has an application for must not be applied to again
        result = await session.execute(
            select(Application.stored_job_id).where(Application.user_id == user_id),
        )
        already_applied = set(result.scalars().all())
        await session.commit()

    # --- Score each job (no session needed) ---
    scored: list[tuple[StoredJob, float, dict, bool]] = []
    blocked = 0
    for job in jobs:
        if job.id in already_applied:
            continue
        integrity = inspect_posting(job.description)
        if integrity.verdict == "blocked":
            blocked += 1
            logger.warning(
                "Posting %s blocked by integrity gate: %s", job.id, ", ".join(integrity.findings)
            )
            continue
        job_dict = {
            "title": job.title,
            "company": job.company,
            "description": integrity.text,
            "location": job.location,
            "language": job.language,
            "posted_at": job.posted_at,
        }
        match = engine.score(profile_dict, job_dict)
        eligible = not match.vetoed and EXPIRED_FLAG not in match.flags
        details = {
            "factors": match.factors,
            "strengths": match.strengths,
            "gaps": match.gaps,
            "flags": match.flags,
            "integrity": list(integrity.findings),
        }
        scored.append((job, match.score, details, eligible))

    # --- Create Application rows for jobs above threshold ---
    created = 0
    async with async_session_factory() as session:
        pipeline = await session.get(PipelineRun, pipeline_run_id)
        if pipeline is None:
            raise ValueError(f"PipelineRun {pipeline_run_id} not found")

        for job, score, details, eligible in scored:
            accepted = eligible and score >= threshold
            if accepted:
                app = Application(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    stored_job_id=job.id,
                    pipeline_run_id=pipeline_run_id,
                    status="pending",
                    match_score=score,
                    match_details=details,
                )
                session.add(app)
                created += 1

            # Always log score (even below threshold) for analytics
            logger.info(
                "Match: job=%s score=%.1f threshold=%.1f accepted=%s flags=%s",
                job.id,
                score,
                threshold,
                accepted,
                details["flags"],
            )

        pipeline.steps = {
            **(pipeline.steps or {}),
            "match": {
                "status": "completed",
                "jobs_scored": len(scored),
                "jobs_blocked": blocked,
                "applications_created": created,
                "threshold": threshold,
            },
        }
        await session.commit()

    logger.info(
        "Matched %d jobs — %d applications created (threshold=%.1f)",
        len(scored),
        created,
        threshold,
    )
    return {
        "status": "completed",
        "jobs_scored": len(scored),
        "jobs_blocked": blocked,
        "applications_created": created,
    }
