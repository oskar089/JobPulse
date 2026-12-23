"""S7 insights: skill-gap aggregation, the HTML report and their endpoints."""

import re
import uuid
from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.insights.report import render_report_html
from app.insights.skill_gaps import aggregate_skill_gaps
from app.models import Application, Portal, StoredJob, User

REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
XSS = "<script>alert('x')</script>"


class TestAggregateSkillGaps:
    def test_counts_and_shares_sorted_by_count_then_name(self):
        details = [
            {"gaps": ["docker", "kubernetes"]},
            {"gaps": ["kubernetes", "aws"]},
            {"gaps": ["kubernetes"]},
            {"strengths": ["python"]},
        ]

        assert aggregate_skill_gaps(details) == [
            {"skill": "kubernetes", "count": 3, "share": 0.75},
            {"skill": "aws", "count": 1, "share": 0.25},
            {"skill": "docker", "count": 1, "share": 0.25},
        ]

    def test_ignores_missing_and_malformed_entries(self):
        details = [
            None,
            "not-a-dict",
            {"gaps": None},
            {"gaps": "docker"},
            {"gaps": ["docker", 42, None, "  ", "docker"]},
        ]

        assert aggregate_skill_gaps(details) == [
            {"skill": "docker", "count": 1, "share": 0.333},
        ]

    def test_limit_truncates_after_sorting(self):
        details = [{"gaps": ["b", "a", "c"]}, {"gaps": ["c"]}]

        assert [row["skill"] for row in aggregate_skill_gaps(details, limit=2)] == ["c", "a"]

    def test_empty_input(self):
        assert aggregate_skill_gaps([]) == []
        assert aggregate_skill_gaps([None]) == []


APPLICATION_ROW = {
    "company": "Acme",
    "title": "Backend Developer",
    "status": "submitted",
    "match_score": 82.5,
    "submitted_at": "2026-11-01T10:00:00+00:00",
}


class TestRenderReportHtml:
    def test_renders_table_and_svg_charts(self):
        html = render_report_html(
            "Ada",
            [APPLICATION_ROW, {**APPLICATION_ROW, "status": "pending", "submitted_at": None}],
            [{"skill": "kubernetes", "count": 2, "share": 1.0}],
        )

        assert html.startswith("<!DOCTYPE html>")
        assert "<style>" in html
        assert html.count("<svg") == 2
        assert "Acme" in html and "Backend Developer" in html and "82.5" in html
        assert "2026-11-01" in html
        assert "kubernetes" in html
        assert "submitted" in html and "pending" in html

    def test_escapes_every_dynamic_value(self):
        html = render_report_html(
            XSS,
            [
                {
                    "company": XSS,
                    "title": XSS,
                    "status": XSS,
                    "match_score": None,
                    "submitted_at": XSS,
                }
            ],
            [{"skill": XSS, "count": 1, "share": 1.0}],
        )

        assert "<script" not in html.lower()
        assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;" in html

    def test_makes_no_external_requests(self):
        html = render_report_html(
            "Ada",
            [{**APPLICATION_ROW, "company": "https://evil.example/x.png"}],
            [],
        )

        assert not re.search(r"""(src|href)\s*=\s*["']?\s*(https?:)?//""", html, re.IGNORECASE)
        assert "@import" not in html and "url(" not in html

    def test_renders_empty_state(self):
        html = render_report_html("Ada", [], [])

        assert "<table" in html
        assert html.count("<svg") == 2


async def _seed(
    session: AsyncSession,
    user_id: str,
    company: str,
    gaps: list[str] | None,
    status: str = "submitted",
) -> Application:
    portal = Portal(
        user_id=user_id,
        name=f"portal-{uuid.uuid4().hex}",
        base_url="https://example.com",
        job_listing_url="https://example.com/jobs",
        selectors={"job_card": "div", "title": "h2", "company": "span", "url": "a"},
    )
    session.add(portal)
    await session.flush()
    job = StoredJob(
        portal_id=portal.id,
        title="Backend Developer",
        company=company,
        description="Python role",
        url=f"https://example.com/jobs/{uuid.uuid4().hex}",
    )
    session.add(job)
    await session.flush()
    application = Application(
        user_id=user_id,
        stored_job_id=job.id,
        status=status,
        match_score=70.0,
        match_details=None if gaps is None else {"gaps": gaps, "strengths": []},
        submitted_at=datetime(2026, 11, 2, tzinfo=UTC) if status == "submitted" else None,
    )
    session.add(application)
    await session.flush()
    return application


async def _other_user(session: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", name="Other")
    session.add(user)
    await session.flush()
    return user


class TestSkillGapsEndpoint:
    async def test_aggregates_only_current_users_applications(
        self, async_client: AsyncClient, db_session, test_user, auth_headers
    ):
        other = await _other_user(db_session)
        await _seed(db_session, test_user.id, "Acme", ["docker", "kubernetes"])
        await _seed(db_session, test_user.id, "Globex", ["kubernetes"])
        await _seed(db_session, test_user.id, "Initech", None)
        await _seed(db_session, other.id, "Umbrella", ["aws", "aws-only-other"])

        resp = await async_client.get("/api/insights/skill-gaps", headers=auth_headers)

        assert resp.status_code == 200
        assert resp.json() == [
            {"skill": "kubernetes", "count": 2, "share": 1.0},
            {"skill": "docker", "count": 1, "share": 0.5},
        ]

    async def test_empty_for_user_without_applications(
        self, async_client: AsyncClient, auth_headers
    ):
        resp = await async_client.get("/api/insights/skill-gaps", headers=auth_headers)

        assert resp.status_code == 200
        assert resp.json() == []

    async def test_requires_authentication(self, async_client: AsyncClient):
        resp = await async_client.get("/api/insights/skill-gaps")

        assert resp.status_code == 401


class TestReportEndpoint:
    async def test_returns_self_contained_html_for_current_user(
        self, async_client: AsyncClient, db_session, test_user, auth_headers
    ):
        other = await _other_user(db_session)
        await _seed(db_session, test_user.id, XSS, ["kubernetes"])
        await _seed(db_session, test_user.id, "Globex", ["docker"], status="pending")
        await _seed(db_session, other.id, "Umbrella", ["terraform"])

        resp = await async_client.get("/api/insights/report", headers=auth_headers)

        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/html")
        assert resp.headers["content-disposition"].startswith("inline")
        assert resp.headers["content-security-policy"] == REPORT_CSP
        body = resp.text
        assert "Globex" in body and "kubernetes" in body and "docker" in body
        assert "&lt;script&gt;" in body and "<script" not in body.lower()
        assert "Umbrella" not in body and "terraform" not in body

    async def test_requires_authentication(self, async_client: AsyncClient):
        resp = await async_client.get("/api/insights/report")

        assert resp.status_code == 401

    async def test_other_endpoints_keep_the_global_csp(
        self, async_client: AsyncClient, auth_headers
    ):
        from app.main import app
        from app.middleware.request_id import SecurityHeadersMiddleware

        global_csp = next(
            m.kwargs.get("csp_policy") or SecurityHeadersMiddleware(app=app).csp_policy
            for m in app.user_middleware
            if m.cls is SecurityHeadersMiddleware
        )

        json_resp = await async_client.get("/api/insights/skill-gaps", headers=auth_headers)
        openapi_resp = await async_client.get("/api/openapi.json")

        assert global_csp.startswith("default-src 'self'")
        assert json_resp.headers["content-security-policy"] == global_csp
        assert openapi_resp.headers["content-security-policy"] == global_csp
