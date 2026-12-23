"""S3 ATS check: keyword coverage, CV text-layer sanity and the ats-check endpoint."""

import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.ats.analysis import analyze_keyword_coverage, cv_text_issues
from app.auth.utils import create_access_token
from app.models import Application, CurriculumVitae, Portal, StoredJob, User

CV_TEXT = "Ada Lovelace - ada@example.com\nBackend developer: Python, Docker, PostgreSQL."
EXTRACT_TEXT = "app.profiles.cv_parser.CVParser.extract_text"


class TestAnalyzeKeywordCoverage:
    def test_reports_matched_and_missing_keywords(self):
        result = analyze_keyword_coverage(
            "We need Python, Django and Docker experience.",
            "I build services with python and docker.",
        )

        assert result == {
            "coverage": 66.7,
            "matched": ["docker", "python"],
            "missing": ["django"],
            "keywords": ["django", "docker", "python"],
        }

    def test_posting_without_keywords_has_full_coverage(self):
        result = analyze_keyword_coverage("Friendly team, great office.", "python")

        assert result == {"coverage": 100.0, "matched": [], "missing": [], "keywords": []}

    def test_empty_cv_misses_every_keyword(self):
        result = analyze_keyword_coverage("Python and Kubernetes", "")

        assert result["coverage"] == 0.0
        assert result["matched"] == []
        assert result["missing"] == ["kubernetes", "python"]

    def test_never_invents_keywords_absent_from_posting(self):
        result = analyze_keyword_coverage("Python developer", "Python, Rust, Terraform, AWS")

        assert result["keywords"] == ["python"]
        assert result["matched"] == ["python"]


class TestCvTextIssues:
    def test_clean_cv_has_no_issues(self):
        assert cv_text_issues(CV_TEXT) == []

    @pytest.mark.parametrize("text", ["", "   \n\t "])
    def test_empty_text_layer(self, text):
        assert cv_text_issues(text) == ["empty_text_layer"]

    def test_missing_email(self):
        assert cv_text_issues("Ada Lovelace, backend developer") == ["no_email"]

    def test_garbled_glyphs_above_threshold(self):
        text = "a@b.co " + "x" * 90 + "\ufffd\ufffd\ue000"
        assert len(text) == 100

        assert cv_text_issues(text) == ["garbled_glyphs"]

    def test_garbled_glyphs_at_threshold_is_not_flagged(self):
        text = "a@b.co " + "x" * 91 + "\ufffd\uf8ff"
        assert len(text) == 100

        assert cv_text_issues(text) == []

    def test_reports_every_issue_found(self):
        assert cv_text_issues("\ufffd" * 5 + "abc") == ["no_email", "garbled_glyphs"]


async def _seed_application(
    session: AsyncSession, user_id: str, description: str = "Python and Django role"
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
        company="Acme",
        description=description,
        url="https://example.com/jobs/1",
    )
    session.add(job)
    await session.flush()
    application = Application(user_id=user_id, stored_job_id=job.id, status="pending")
    session.add(application)
    await session.flush()
    return application


async def _seed_cv(session: AsyncSession, user_id: str, file_path: str, uploaded_at=None):
    cv = CurriculumVitae(
        user_id=user_id,
        filename=Path(file_path).name,
        file_path=file_path,
        file_size=1,
        uploaded_at=uploaded_at or datetime.now(UTC),
    )
    session.add(cv)
    await session.flush()
    return cv


async def _other_user(session: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", name="Other")
    session.add(user)
    await session.flush()
    return user


@pytest.fixture
def cv_dir():
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


def _cv_file(directory: Path, name: str = "cv.pdf") -> str:
    path = directory / name
    path.write_bytes(b"%PDF-1.4 placeholder")
    return str(path)


class TestAtsCheckEndpoint:
    async def test_returns_coverage_for_latest_cv(
        self, async_client: AsyncClient, db_session, test_user, auth_headers, cv_dir
    ):
        application = await _seed_application(db_session, test_user.id)
        old = _cv_file(cv_dir, "old.pdf")
        new = _cv_file(cv_dir, "new.pdf")
        now = datetime.now(UTC)
        await _seed_cv(db_session, test_user.id, old, now - timedelta(days=3))
        await _seed_cv(db_session, test_user.id, new, now)
        texts = {old: "old cv ada@example.com Django", new: CV_TEXT}

        with patch(EXTRACT_TEXT, autospec=True, side_effect=lambda _self, path: texts[path]):
            resp = await async_client.get(
                f"/api/applications/{application.id}/ats-check", headers=auth_headers
            )

        assert resp.status_code == 200
        assert resp.json() == {
            "application_id": application.id,
            "coverage": 50.0,
            "matched": ["python"],
            "missing": ["django"],
            "keywords": ["django", "python"],
            "cv_issues": [],
        }

    async def test_hidden_posting_content_is_not_counted(
        self, async_client: AsyncClient, db_session, test_user, auth_headers, cv_dir
    ):
        application = await _seed_application(
            db_session,
            test_user.id,
            'Python role <div style="display:none">Kubernetes Terraform</div>',
        )
        await _seed_cv(db_session, test_user.id, _cv_file(cv_dir))

        with patch(EXTRACT_TEXT, return_value=CV_TEXT):
            resp = await async_client.get(
                f"/api/applications/{application.id}/ats-check", headers=auth_headers
            )

        assert resp.status_code == 200
        assert resp.json()["keywords"] == ["python"]

    async def test_unreadable_text_layer_is_reported(
        self, async_client: AsyncClient, db_session, test_user, auth_headers, cv_dir
    ):
        application = await _seed_application(db_session, test_user.id)
        await _seed_cv(db_session, test_user.id, _cv_file(cv_dir))

        with patch(EXTRACT_TEXT, side_effect=ValueError("no extractable content")):
            resp = await async_client.get(
                f"/api/applications/{application.id}/ats-check", headers=auth_headers
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["cv_issues"] == ["empty_text_layer"]
        assert body["coverage"] == 0.0
        assert body["missing"] == ["django", "python"]

    async def test_no_cv_returns_404(
        self, async_client: AsyncClient, db_session, test_user, auth_headers
    ):
        application = await _seed_application(db_session, test_user.id)

        resp = await async_client.get(
            f"/api/applications/{application.id}/ats-check", headers=auth_headers
        )

        assert resp.status_code == 404
        assert resp.json() == {"detail": "No CV uploaded"}

    async def test_cv_file_missing_on_disk_returns_422(
        self, async_client: AsyncClient, db_session, test_user, auth_headers, cv_dir
    ):
        application = await _seed_application(db_session, test_user.id)
        await _seed_cv(db_session, test_user.id, str(cv_dir / "gone.pdf"))

        resp = await async_client.get(
            f"/api/applications/{application.id}/ats-check", headers=auth_headers
        )

        assert resp.status_code == 422

    async def test_other_users_application_returns_404(
        self, async_client: AsyncClient, db_session, test_user, auth_headers, cv_dir
    ):
        other = await _other_user(db_session)
        application = await _seed_application(db_session, other.id)
        await _seed_cv(db_session, test_user.id, _cv_file(cv_dir))

        with patch(EXTRACT_TEXT, return_value=CV_TEXT):
            resp = await async_client.get(
                f"/api/applications/{application.id}/ats-check", headers=auth_headers
            )

        assert resp.status_code == 404
        assert resp.json() == {"detail": "Application not found"}

    async def test_uses_only_the_owners_cv(
        self, async_client: AsyncClient, db_session, test_user, cv_dir
    ):
        other = await _other_user(db_session)
        application = await _seed_application(db_session, other.id)
        await _seed_cv(db_session, test_user.id, _cv_file(cv_dir))
        headers = {"Authorization": f"Bearer {create_access_token(subject=other.id)}"}

        resp = await async_client.get(
            f"/api/applications/{application.id}/ats-check", headers=headers
        )

        assert resp.status_code == 404
        assert resp.json() == {"detail": "No CV uploaded"}

    async def test_requires_authentication(self, async_client: AsyncClient):
        resp = await async_client.get(f"/api/applications/{uuid.uuid4()}/ats-check")

        assert resp.status_code == 401

    async def test_application_detail_route_still_resolves(
        self, async_client: AsyncClient, db_session, test_user, auth_headers
    ):
        application = await _seed_application(db_session, test_user.id)

        resp = await async_client.get(f"/api/applications/{application.id}", headers=auth_headers)

        assert resp.status_code == 200
        assert resp.json()["id"] == application.id
