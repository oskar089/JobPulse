"""Tests for the daily stale-application follow-up task."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest_asyncio
from sqlalchemy import NullPool, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.models import Application, Notification, Portal, Profile, StoredJob, User

SELECTORS = {"job_card": ".card", "title": "h2", "company": ".company", "url": "a"}
STALE = timedelta(days=11)
FRESH = timedelta(days=3)


@pytest_asyncio.fixture
async def session_factory(tmp_path):
    """Isolated database so the global stale-application scan sees only this test's rows."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'followups.db'}", poolclass=NullPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    with patch("app.tasks.followups.async_session_factory", factory):
        yield factory
    await engine.dispose()


async def _create_user(factory, preferences: dict | None = None) -> str:
    async with factory() as session:
        user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", name="Ada Lovelace")
        session.add(user)
        await session.flush()
        session.add(
            Profile(
                user_id=user.id,
                target_roles=["Backend Developer"],
                tech_stack=["Python"],
                experience_level="senior",
                notification_preferences=preferences,
            )
        )
        await session.commit()
        return user.id


async def _create_application(
    factory, user_id: str, language: str = "en", **fields
) -> str:
    async with factory() as session:
        portal = Portal(
            user_id=user_id,
            name=f"portal-{uuid.uuid4().hex}",
            base_url="https://example.com",
            job_listing_url="https://example.com/jobs",
            selectors=SELECTORS,
        )
        session.add(portal)
        await session.flush()
        job = StoredJob(
            portal_id=portal.id,
            title="Backend Developer",
            company="Acme",
            description="Python",
            url=f"https://example.com/jobs/{uuid.uuid4().hex}",
            language=language,
        )
        session.add(job)
        await session.flush()
        fields.setdefault("status", "submitted")
        application = Application(user_id=user_id, stored_job_id=job.id, **fields)
        session.add(application)
        await session.commit()
        return application.id


async def _notifications(factory, application_id: str) -> list[Notification]:
    async with factory() as session:
        result = await session.execute(
            select(Notification).where(Notification.application_id == application_id)
        )
        return list(result.scalars().all())


async def _application(factory, application_id: str) -> Application:
    async with factory() as session:
        return await session.get(Application, application_id)


async def _run() -> dict:
    from app.tasks.followups import _check_stale_applications

    return await _check_stale_applications()


class TestCheckStaleApplications:
    async def test_stale_application_is_notified_once_and_counter_increments(
        self, session_factory
    ) -> None:
        user_id = await _create_user(session_factory)
        submitted_at = datetime.now(UTC) - STALE
        app_id = await _create_application(session_factory, user_id, submitted_at=submitted_at)

        first = await _run()
        second = await _run()

        assert first == {"status": "completed", "notified": 1}
        assert second == {"status": "completed", "notified": 0}
        notifications = await _notifications(session_factory, app_id)
        assert len(notifications) == 1
        notification = notifications[0]
        assert notification.type == "follow_up"
        assert notification.user_id == user_id
        assert notification.channel == "in_app"
        assert "Backend Developer" in notification.title
        assert "Acme" in notification.title
        assert "Hi Acme team" in notification.body
        assert "Backend Developer" in notification.body
        assert submitted_at.date().isoformat() in notification.body
        assert "Ada Lovelace" in notification.body
        application = await _application(session_factory, app_id)
        assert application.follow_up_count == 1
        assert application.last_follow_up_at is not None

    async def test_fresh_application_is_not_notified(self, session_factory) -> None:
        user_id = await _create_user(session_factory)
        app_id = await _create_application(
            session_factory, user_id, submitted_at=datetime.now(UTC) - FRESH
        )

        result = await _run()

        assert result == {"status": "completed", "notified": 0}
        assert await _notifications(session_factory, app_id) == []
        assert (await _application(session_factory, app_id)).follow_up_count == 0

    async def test_recent_follow_up_takes_precedence_over_old_submission(
        self, session_factory
    ) -> None:
        user_id = await _create_user(session_factory)
        app_id = await _create_application(
            session_factory,
            user_id,
            submitted_at=datetime.now(UTC) - timedelta(days=30),
            follow_up_count=1,
            last_follow_up_at=datetime.now(UTC) - FRESH,
        )

        result = await _run()

        assert result == {"status": "completed", "notified": 0}
        assert (await _application(session_factory, app_id)).follow_up_count == 1

    async def test_application_at_max_follow_ups_is_not_notified(self, session_factory) -> None:
        user_id = await _create_user(session_factory)
        app_id = await _create_application(
            session_factory,
            user_id,
            submitted_at=datetime.now(UTC) - timedelta(days=60),
            follow_up_count=2,
            last_follow_up_at=datetime.now(UTC) - timedelta(days=30),
        )

        result = await _run()

        assert result == {"status": "completed", "notified": 0}
        assert await _notifications(session_factory, app_id) == []
        assert (await _application(session_factory, app_id)).follow_up_count == 2

    async def test_second_follow_up_is_sent_when_stale_again(self, session_factory) -> None:
        user_id = await _create_user(session_factory)
        app_id = await _create_application(
            session_factory,
            user_id,
            submitted_at=datetime.now(UTC) - timedelta(days=30),
            follow_up_count=1,
            last_follow_up_at=datetime.now(UTC) - STALE,
        )

        result = await _run()

        assert result == {"status": "completed", "notified": 1}
        assert (await _application(session_factory, app_id)).follow_up_count == 2

    async def test_non_submitted_application_is_not_notified(self, session_factory) -> None:
        user_id = await _create_user(session_factory)
        app_ids = [
            await _create_application(
                session_factory, user_id, status=status, submitted_at=datetime.now(UTC) - STALE
            )
            for status in ("interview", "failed", "rejected", "pending")
        ]

        result = await _run()

        assert result == {"status": "completed", "notified": 0}
        for app_id in app_ids:
            assert await _notifications(session_factory, app_id) == []
            assert (await _application(session_factory, app_id)).follow_up_count == 0

    async def test_spanish_posting_gets_spanish_draft(self, session_factory) -> None:
        user_id = await _create_user(session_factory)
        app_id = await _create_application(
            session_factory,
            user_id,
            language="es",
            submitted_at=datetime.now(UTC) - STALE,
        )

        await _run()

        [notification] = await _notifications(session_factory, app_id)
        assert notification.title.startswith("Seguimiento")
        assert "Hola, equipo de Acme" in notification.body
        assert "Backend Developer" in notification.body
        assert "Ada Lovelace" in notification.body
        assert "Hi Acme team" not in notification.body

    async def test_in_app_disabled_skips_notification_and_keeps_counters(
        self, session_factory
    ) -> None:
        user_id = await _create_user(session_factory, preferences={"in_app": False})
        app_id = await _create_application(
            session_factory, user_id, submitted_at=datetime.now(UTC) - STALE
        )

        result = await _run()

        assert result == {"status": "completed", "notified": 0}
        assert await _notifications(session_factory, app_id) == []
        application = await _application(session_factory, app_id)
        assert application.follow_up_count == 0
        assert application.last_follow_up_at is None

    async def test_failing_row_does_not_stop_the_others(self, session_factory) -> None:
        from app.notifications.service import NotificationService

        user_id = await _create_user(session_factory)
        app_ids = [
            await _create_application(
                session_factory, user_id, submitted_at=datetime.now(UTC) - STALE
            )
            for _ in range(2)
        ]
        real_create = NotificationService.create_in_app
        calls = {"count": 0}

        async def flaky_create(self, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("boom")
            return await real_create(self, **kwargs)

        with patch.object(NotificationService, "create_in_app", flaky_create):
            result = await _run()

        assert result == {"status": "completed", "notified": 1}
        counts = sorted(
            [(await _application(session_factory, app_id)).follow_up_count for app_id in app_ids]
        )
        assert counts == [0, 1]


class TestRegistration:
    def test_task_is_registered_and_scheduled_daily(self) -> None:
        from app.celery_app import celery_app

        task_name = "app.tasks.followups.check_stale_applications"
        assert task_name in celery_app.tasks
        entries = [
            entry
            for entry in celery_app.conf.beat_schedule.values()
            if entry["task"] == task_name
        ]
        assert len(entries) == 1
        schedule = entries[0]["schedule"]
        assert schedule.hour == {9}
        assert schedule.minute == {0}
