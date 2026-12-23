"""ATS check endpoint: posting keyword coverage against the user's latest CV."""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.ats.analysis import analyze_keyword_coverage, cv_text_issues
from app.auth.router import get_current_user_id
from app.database import get_session
from app.models import Application, CurriculumVitae
from app.path_params import UUIDPath
from app.profiles.cv_parser import CVParser
from app.security.posting_integrity import inspect_posting

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/applications", tags=["ats"])


@router.get("/{application_id}/ats-check")
async def ats_check(
    application_id: UUIDPath,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Report which posting keywords the user's latest CV covers and which are missing."""
    result = await session.execute(
        select(Application)
        .options(joinedload(Application.stored_job))
        .where(Application.id == application_id, Application.user_id == user_id),
    )
    application = result.unique().scalar_one_or_none()
    if application is None or application.stored_job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    cv = (
        await session.execute(
            select(CurriculumVitae)
            .where(CurriculumVitae.user_id == user_id)
            .order_by(CurriculumVitae.uploaded_at.desc())
            .limit(1),
        )
    ).scalar_one_or_none()
    if cv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No CV uploaded")

    try:
        cv_text = await asyncio.to_thread(CVParser().extract_text, cv.file_path)
    except FileNotFoundError as exc:
        logger.warning("CV file missing on disk for cv %s", cv.id)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="CV file is missing; upload it again",
        ) from exc
    except ValueError:
        cv_text = ""

    job = application.stored_job
    posting = inspect_posting(f"{job.title}\n{job.description}")
    return {
        "application_id": application.id,
        **analyze_keyword_coverage(posting.text, cv_text),
        "cv_issues": cv_text_issues(cv_text),
    }
