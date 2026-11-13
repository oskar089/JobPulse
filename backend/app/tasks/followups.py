"""Celery Beat task: remind users to follow up on stale submitted applications.

A submitted application is stale when nothing happened for STALE_AFTER_DAYS
since the last follow-up (or the submission). Each reminder carries a
deterministic draft message built only from known facts: company, role and
submission date.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.applications.stages import ApplicationStage
from app.celery_app import celery_app
from app.database import async_session_factory
from app.models import Application, Profile
from app.tasks import run_async

logger = logging.getLogger(__name__)

STALE_AFTER_DAYS = 10
MAX_FOLLOW_UPS = 2
FOLLOW_UP_NOTIFICATION_TYPE = "follow_up"
NOTIFICATION_TITLE_MAX_LENGTH = 255


@celery_app.task(acks_late=True, reject_on_worker_lost=True)
def check_stale_applications() -> dict:
    """Entry point called by Celery Beat once a day."""
    return run_async(_check_stale_applications())


def _follow_up_message(
    language: str | None,
    company: str,
    job_title: str,
    user_name: str | None,
    submitted_at: datetime | None,
) -> tuple[str, str]:
    """Return (title, body) with a follow-up draft in the posting's language."""
    signature = user_name or ""
    submitted_on = submitted_at.date().isoformat() if submitted_at else None

    if (language or "").lower().startswith("es"):
        applied = (
            f"El {submitted_on} envié mi candidatura para el puesto de {job_title}."
            if submitted_on
            else f"Envié mi candidatura para el puesto de {job_title}."
        )
        title = f"Seguimiento: {job_title} en {company}"
        body = (
            "Tu candidatura no tiene novedades. Borrador de seguimiento:\n\n"
            f"Hola, equipo de {company}:\n\n"
            f"{applied} Sigo con mucho interés en la posición y agradecería cualquier "
            "novedad sobre el estado del proceso.\n\n"
            f"Un saludo,\n{signature}"
        )
    else:
        applied = (
            f"I applied for the {job_title} position on {submitted_on}."
            if submitted_on
            else f"I applied for the {job_title} position."
        )
        title = f"Follow up: {job_title} at {company}"
        body = (
            "Your application has had no updates. Follow-up draft:\n\n"
            f"Hi {company} team,\n\n"
            f"{applied} I remain very interested in the role and would appreciate "
            "any update on the status of my application.\n\n"
            f"Best regards,\n{signature}"
        )
    return title[:NOTIFICATION_TITLE_MAX_LENGTH], body.rstrip()


async def _check_stale_applications() -> dict:
    """Notify every stale submitted application once per stale period."""
    from app.notifications.service import DEFAULT_PREFERENCES, NotificationService

    now = datetime.now(UTC)
    reference_time = func.coalesce(
        Application.last_follow_up_at, Application.submitted_at, Application.updated_at
    )
    async with async_session_factory() as session:
        result = await session.execute(
            select(Application)
            .options(joinedload(Application.stored_job), joinedload(Application.user))
            .where(
                Application.status == ApplicationStage.SUBMITTED.value,
                Application.follow_up_count < MAX_FOLLOW_UPS,
                reference_time < now - timedelta(days=STALE_AFTER_DAYS),
            )
        )
        applications = result.unique().scalars().all()
        user_ids = {app.user_id for app in applications}
        preferences_result = await session.execute(
            select(Profile.user_id, Profile.notification_preferences).where(
                Profile.user_id.in_(user_ids)
            )
        )
        preferences_by_user = {
            user_id: {**DEFAULT_PREFERENCES, **(preferences or {})}
            for user_id, preferences in preferences_result.all()
        }

    service = NotificationService(async_session_factory)
    notified = 0
    for app in applications:
        try:
            preferences = preferences_by_user.get(app.user_id, DEFAULT_PREFERENCES)
            if not preferences["in_app"]:
                logger.info("Skipping follow-up for app %s — in_app disabled", app.id)
                continue

            job = app.stored_job
            title, body = _follow_up_message(
                job.language, job.company, job.title, app.user.name, app.submitted_at
            )
            await service.create_in_app(
                user_id=app.user_id,
                type=FOLLOW_UP_NOTIFICATION_TYPE,
                title=title,
                body=body,
                application_id=app.id,
            )
            async with async_session_factory() as session:
                row = await session.get(Application, app.id)
                row.follow_up_count += 1
                row.last_follow_up_at = datetime.now(UTC)
                await session.commit()
            notified += 1
        except Exception:
            logger.exception("Follow-up failed for application %s", app.id)

    return {"status": "completed", "notified": notified}
