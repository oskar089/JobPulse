"""Tests for application stages: transition table and PATCH /status endpoint."""

from __future__ import annotations

import itertools
import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from app.applications.stages import ALLOWED_TRANSITIONS, ApplicationStage, can_transition
from app.models import Application, Portal, StoredJob, User

ALL_STAGES = [stage.value for stage in ApplicationStage]
EXPECTED_ALLOWED = {
    ("submitted", "interview"),
    ("submitted", "rejected"),
    ("submitted", "withdrawn"),
    ("submitted", "offer"),
    ("interview", "interview"),
    ("interview", "offer"),
    ("interview", "rejected"),
    ("interview", "withdrawn"),
    ("offer", "hired"),
    ("offer", "rejected"),
    ("offer", "withdrawn"),
    ("failed", "withdrawn"),
}
SELECTORS = {"job_card": ".card", "title": "h2", "company": ".company", "url": "a"}


class TestStageSet:
    def test_stage_set_is_explicit(self) -> None:
        assert set(ALL_STAGES) == {
            "pending",
            "applying",
            "submitted",
            "failed",
            "interview",
            "offer",
            "hired",
            "rejected",
            "withdrawn",
        }

    def test_transition_table_covers_every_stage(self) -> None:
        assert set(ALLOWED_TRANSITIONS) == set(ApplicationStage)


class TestCanTransition:
    @pytest.mark.parametrize(("current", "new"), sorted(EXPECTED_ALLOWED))
    def test_allowed_transitions(self, current: str, new: str) -> None:
        assert can_transition(current, new) is True

    @pytest.mark.parametrize(
        ("current", "new"),
        [
            pair
            for pair in itertools.product(ALL_STAGES, ALL_STAGES)
            if pair not in EXPECTED_ALLOWED
        ],
    )
    def test_every_other_pair_is_forbidden(self, current: str, new: str) -> None:
        assert can_transition(current, new) is False

    @pytest.mark.parametrize("current", ALL_STAGES)
    @pytest.mark.parametrize("system_stage", ["pending", "applying"])
    def test_system_stages_are_not_user_settable(self, current: str, system_stage: str) -> None:
        assert can_transition(current, system_stage) is False

    @pytest.mark.parametrize("terminal", ["hired", "rejected", "withdrawn"])
    @pytest.mark.parametrize("new", ALL_STAGES)
    def test_terminal_stages_have_no_outgoing_transitions(self, terminal: str, new: str) -> None:
        assert can_transition(terminal, new) is False

    @pytest.mark.parametrize("stage", [s for s in ALL_STAGES if s != "interview"])
    def test_same_stage_only_allowed_for_interview(self, stage: str) -> None:
        assert can_transition(stage, stage) is False

    @pytest.mark.parametrize(("current", "new"), [("ghosted", "interview"), ("submitted", "x")])
    def test_unknown_stages_are_forbidden(self, current: str, new: str) -> None:
        assert can_transition(current, new) is False


async def _create_application(db_session, user_id: str, **fields) -> Application:
    portal = Portal(
        user_id=user_id,
        name=f"portal-{uuid.uuid4().hex}",
        base_url="https://example.com",
        job_listing_url="https://example.com/jobs",
        selectors=SELECTORS,
    )
    db_session.add(portal)
    await db_session.flush()
    job = StoredJob(
        portal_id=portal.id,
        title="Backend Developer",
        company="Acme",
        description="Python",
        url=f"https://example.com/jobs/{uuid.uuid4().hex}",
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(user_id=user_id, stored_job_id=job.id, **fields)
    db_session.add(application)
    await db_session.commit()
    return application


class TestStatusEndpoint:
    async def test_valid_transition_updates_stage_and_resets_follow_ups(
        self, async_client: AsyncClient, auth_headers: dict[str, str], db_session, test_user
    ) -> None:
        application = await _create_application(
            db_session,
            test_user.id,
            status="submitted",
            submitted_at=datetime.now(UTC),
            follow_up_count=2,
            last_follow_up_at=datetime.now(UTC),
            match_details={"strengths": ["python"]},
        )

        response = await async_client.patch(
            f"/api/applications/{application.id}/status",
            json={"status": "interview"},
            headers=auth_headers,
        )
        detail = await async_client.get(f"/api/applications/{application.id}", headers=auth_headers)

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "interview"
        assert set(body) == set(detail.json())
        assert body["match_details"] == {"strengths": ["python"]}
        await db_session.refresh(application)
        assert application.status == "interview"
        assert application.follow_up_count == 0
        assert application.last_follow_up_at is None

    async def test_new_interview_round_is_allowed(
        self, async_client: AsyncClient, auth_headers: dict[str, str], db_session, test_user
    ) -> None:
        application = await _create_application(db_session, test_user.id, status="interview")

        response = await async_client.patch(
            f"/api/applications/{application.id}/status",
            json={"status": "interview"},
            headers=auth_headers,
        )

        assert response.status_code == 200
        assert response.json()["status"] == "interview"

    async def test_invalid_transition_returns_409_and_keeps_state(
        self, async_client: AsyncClient, auth_headers: dict[str, str], db_session, test_user
    ) -> None:
        application = await _create_application(
            db_session, test_user.id, status="submitted", follow_up_count=1
        )

        response = await async_client.patch(
            f"/api/applications/{application.id}/status",
            json={"status": "hired"},
            headers=auth_headers,
        )

        assert response.status_code == 409
        assert (
            response.json()["detail"] == "Cannot change application status from submitted to hired"
        )
        await db_session.refresh(application)
        assert application.status == "submitted"
        assert application.follow_up_count == 1

    async def test_system_stage_cannot_be_set_by_user(
        self, async_client: AsyncClient, auth_headers: dict[str, str], db_session, test_user
    ) -> None:
        application = await _create_application(db_session, test_user.id, status="submitted")

        response = await async_client.patch(
            f"/api/applications/{application.id}/status",
            json={"status": "pending"},
            headers=auth_headers,
        )

        assert response.status_code == 409
        await db_session.refresh(application)
        assert application.status == "submitted"

    async def test_unknown_stage_returns_422(
        self, async_client: AsyncClient, auth_headers: dict[str, str], db_session, test_user
    ) -> None:
        application = await _create_application(db_session, test_user.id, status="submitted")

        response = await async_client.patch(
            f"/api/applications/{application.id}/status",
            json={"status": "ghosted"},
            headers=auth_headers,
        )

        assert response.status_code == 422
        await db_session.refresh(application)
        assert application.status == "submitted"

    async def test_other_users_application_returns_404(
        self, async_client: AsyncClient, auth_headers: dict[str, str], db_session
    ) -> None:
        other = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", name="Other")
        db_session.add(other)
        await db_session.flush()
        application = await _create_application(db_session, other.id, status="submitted")

        response = await async_client.patch(
            f"/api/applications/{application.id}/status",
            json={"status": "interview"},
            headers=auth_headers,
        )

        assert response.status_code == 404
        assert response.json()["detail"] == "Application not found"
        await db_session.refresh(application)
        assert application.status == "submitted"

    async def test_requires_authentication(self, async_client: AsyncClient) -> None:
        response = await async_client.patch(
            f"/api/applications/{uuid.uuid4()}/status", json={"status": "interview"}
        )
        assert response.status_code == 401


class TestListFilterWithNewStages:
    async def test_status_filter_accepts_new_stages(
        self, async_client: AsyncClient, auth_headers: dict[str, str], db_session, test_user
    ) -> None:
        interview = await _create_application(db_session, test_user.id, status="interview")
        await _create_application(db_session, test_user.id, status="submitted")

        response = await async_client.get(
            "/api/applications", params={"status_filter": "interview"}, headers=auth_headers
        )

        assert response.status_code == 200
        assert [item["id"] for item in response.json()] == [interview.id]
