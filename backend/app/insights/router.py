"""Insights endpoints: skill-gap aggregation and the HTML report."""

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.auth.router import get_current_user_id
from app.database import get_session
from app.insights.report import render_report_html
from app.insights.skill_gaps import aggregate_skill_gaps
from app.models import Application, User

REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"

router = APIRouter(prefix="/insights", tags=["insights"])


async def _user_applications(session: AsyncSession, user_id: str) -> list[Application]:
    result = await session.execute(
        select(Application)
        .options(joinedload(Application.stored_job))
        .where(Application.user_id == user_id)
        .order_by(Application.created_at.desc()),
    )
    return list(result.unique().scalars().all())


@router.get("/skill-gaps")
async def skill_gaps(
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Return the skills most often reported as gaps across the user's applications."""
    applications = await _user_applications(session, user_id)
    return aggregate_skill_gaps([app.match_details for app in applications])


@router.get("/report", response_class=HTMLResponse)
async def report(
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """Return a self-contained HTML dashboard of the user's applications."""
    applications = await _user_applications(session, user_id)
    user = await session.get(User, user_id)
    rows = [
        {
            "company": app.stored_job.company if app.stored_job else "Unknown",
            "title": app.stored_job.title if app.stored_job else "Unknown",
            "status": app.status,
            "match_score": app.match_score,
            "submitted_at": app.submitted_at.isoformat() if app.submitted_at else None,
        }
        for app in applications
    ]
    html = render_report_html(
        (user.name or user.email) if user else "",
        rows,
        aggregate_skill_gaps([app.match_details for app in applications]),
    )
    return HTMLResponse(
        html,
        headers={
            "Content-Disposition": 'inline; filename="job-search-report.html"',
            "Content-Security-Policy": REPORT_CSP,
        },
    )
