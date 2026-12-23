"""Per-user enable/disable of shared built-in portals."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.utils import create_access_token
from app.models import PipelineRun, Portal, User

SELECTORS = {
    "job_card": ".card",
    "title": "h2",
    "company": ".company",
    "description": ".description",
    "url": "a",
}
PORTAL_PAYLOAD = {
    "name": "Renamed",
    "base_url": "https://example.com",
    "job_listing_url": "https://example.com/jobs",
    "selectors": SELECTORS,
}


def _portal(user_id: str | None, *, is_builtin: bool = False, is_enabled: bool = True) -> Portal:
    return Portal(
        user_id=user_id,
        name=f"portal-{uuid.uuid4().hex}",
        base_url="https://example.com",
        job_listing_url="https://example.com/jobs",
        selectors=SELECTORS,
        is_builtin=is_builtin,
        is_enabled=is_enabled,
    )


async def _add(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.flush()


@pytest_asyncio.fixture
async def other_user(db_session: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", name="Bob")
    await _add(db_session, user)
    return user


@pytest_asyncio.fixture
async def other_headers(other_user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(subject=other_user.id)}"}


@pytest_asyncio.fixture
async def builtin_portal(db_session: AsyncSession) -> Portal:
    portal = _portal(None, is_builtin=True)
    await _add(db_session, portal)
    return portal


async def _listed(client: AsyncClient, headers: dict[str, str], portal_id: str) -> dict:
    response = await client.get("/api/portals", headers=headers)
    assert response.status_code == 200
    return next(p for p in response.json() if p["id"] == portal_id)


class TestBuiltinToggle:
    async def test_toggle_only_changes_current_user_view(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict[str, str],
        other_headers: dict[str, str],
        builtin_portal: Portal,
    ) -> None:
        url = f"/api/portals/{builtin_portal.id}/toggle"

        response = await async_client.patch(url, headers=auth_headers)

        assert response.status_code == 200
        assert response.json()["is_enabled"] is False
        assert (await _listed(async_client, other_headers, builtin_portal.id))["is_enabled"]
        await db_session.refresh(builtin_portal)
        assert builtin_portal.is_enabled is True

        response = await async_client.patch(url, headers=auth_headers)

        assert response.status_code == 200
        assert response.json()["is_enabled"] is True

    async def test_list_reflects_effective_state(
        self,
        async_client: AsyncClient,
        auth_headers: dict[str, str],
        builtin_portal: Portal,
    ) -> None:
        before = await _listed(async_client, auth_headers, builtin_portal.id)
        await async_client.patch(f"/api/portals/{builtin_portal.id}/toggle", headers=auth_headers)

        after = await _listed(async_client, auth_headers, builtin_portal.id)

        assert before["is_enabled"] is True
        assert after["is_enabled"] is False
        assert after == {**before, "is_enabled": False}

    async def test_globally_disabled_builtin_can_be_enabled_per_user(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict[str, str],
        other_headers: dict[str, str],
    ) -> None:
        portal = _portal(None, is_builtin=True, is_enabled=False)
        await _add(db_session, portal)

        response = await async_client.patch(
            f"/api/portals/{portal.id}/toggle", headers=auth_headers
        )

        assert response.json()["is_enabled"] is True
        assert (await _listed(async_client, auth_headers, portal.id))["is_enabled"] is True
        assert (await _listed(async_client, other_headers, portal.id))["is_enabled"] is False

    async def test_put_and_delete_builtin_are_forbidden(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict[str, str],
        builtin_portal: Portal,
    ) -> None:
        url = f"/api/portals/{builtin_portal.id}"

        put = await async_client.put(url, json=PORTAL_PAYLOAD, headers=auth_headers)
        delete = await async_client.delete(url, headers=auth_headers)

        for response in (put, delete):
            assert response.status_code == 403
            assert response.json()["detail"] == "Built-in portals cannot be modified"
        await db_session.refresh(builtin_portal)
        assert builtin_portal.name != PORTAL_PAYLOAD["name"]


class TestOwnedPortalToggle:
    async def test_non_owner_cannot_toggle(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        auth_headers: dict[str, str],
        other_user: User,
    ) -> None:
        portal = _portal(other_user.id)
        await _add(db_session, portal)

        response = await async_client.patch(
            f"/api/portals/{portal.id}/toggle", headers=auth_headers
        )

        assert response.status_code == 403
        assert response.json()["detail"] == "You do not own this portal"
        await db_session.refresh(portal)
        assert portal.is_enabled is True

    async def test_owner_toggle_flips_portal_state(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        other_user: User,
        other_headers: dict[str, str],
    ) -> None:
        portal = _portal(other_user.id)
        await _add(db_session, portal)

        response = await async_client.patch(
            f"/api/portals/{portal.id}/toggle", headers=other_headers
        )

        assert response.status_code == 200
        assert response.json()["is_enabled"] is False
        await db_session.refresh(portal)
        assert portal.is_enabled is False


class TestPipelineRespectsPreference:
    async def test_manual_run_skips_builtin_disabled_by_user(
        self,
        async_client: AsyncClient,
        auth_headers: dict[str, str],
        other_headers: dict[str, str],
        builtin_portal: Portal,
    ) -> None:
        await async_client.patch(f"/api/portals/{builtin_portal.id}/toggle", headers=auth_headers)

        with patch("app.pipeline.router.run_pipeline_task", MagicMock()):
            mine = await async_client.post("/api/pipeline/run", headers=auth_headers)
            theirs = await async_client.post("/api/pipeline/run", headers=other_headers)

        assert builtin_portal.id not in {r["portal_id"] for r in mine.json().get("runs", [])}
        assert theirs.status_code == 200
        assert builtin_portal.id in {r["portal_id"] for r in theirs.json()["runs"]}

    async def test_scheduled_check_uses_each_users_preference(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        test_user,
        auth_headers: dict[str, str],
        other_user: User,
        builtin_portal: Portal,
    ) -> None:
        from app.tasks.scheduler import _scheduled_pipeline_check

        disabled_builtin = _portal(None, is_builtin=True, is_enabled=False)
        await _add(db_session, disabled_builtin, _portal(test_user.id), _portal(other_user.id))
        for portal in (builtin_portal, disabled_builtin):
            await async_client.patch(f"/api/portals/{portal.id}/toggle", headers=auth_headers)

        factory = async_sessionmaker(bind=db_session.bind, expire_on_commit=False)
        with (
            patch("app.tasks.scheduler.async_session_factory", factory),
            patch("app.tasks.orchestrator.run_pipeline", MagicMock()),
        ):
            await _scheduled_pipeline_check()

        result = await db_session.execute(
            select(PipelineRun.portal_id, PipelineRun.user_id).where(
                PipelineRun.user_id.in_([test_user.id, other_user.id]),
                PipelineRun.portal_id.in_([builtin_portal.id, disabled_builtin.id]),
            )
        )
        assert set(result.all()) == {
            (builtin_portal.id, other_user.id),
            (disabled_builtin.id, test_user.id),
        }

    async def test_scheduled_check_includes_users_with_only_builtin_preferences(
        self,
        async_client: AsyncClient,
        db_session: AsyncSession,
        test_user,
        auth_headers: dict[str, str],
    ) -> None:
        from app.tasks.scheduler import _scheduled_pipeline_check

        disabled_builtin = _portal(None, is_builtin=True, is_enabled=False)
        await _add(db_session, disabled_builtin)
        await async_client.patch(f"/api/portals/{disabled_builtin.id}/toggle", headers=auth_headers)

        factory = async_sessionmaker(bind=db_session.bind, expire_on_commit=False)
        with (
            patch("app.tasks.scheduler.async_session_factory", factory),
            patch("app.tasks.orchestrator.run_pipeline", MagicMock()),
        ):
            await _scheduled_pipeline_check()

        result = await db_session.execute(
            select(PipelineRun.user_id).where(PipelineRun.portal_id == disabled_builtin.id)
        )
        assert result.scalars().all() == [test_user.id]
