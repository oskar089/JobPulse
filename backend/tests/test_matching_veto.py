"""Matching: deal-breaker veto, deadline/staleness flags, strengths and gaps."""

from datetime import datetime, timedelta, timezone

from app.matching.engine import MatcherEngine

PROFILE = {
    "target_roles": ["Backend Developer"],
    "tech_stack": ["Python", "FastAPI"],
    "experience_level": "senior",
    "locations": ["Madrid"],
    "remote_only": True,
    "deal_breakers": ["on-call", "gambling"],
}


def _job(description: str, **extra) -> dict:
    return {"title": "Backend Developer", "company": "Acme", "description": description, **extra}


def test_deal_breaker_vetoes_the_job():
    result = MatcherEngine().score(PROFILE, _job("Python senior role with on-call rotation."))
    assert result.score == 0.0
    assert result.vetoed is True
    assert result.factors["reason"] == "deal_breaker"
    assert result.factors["deal_breakers"] == ["on-call"]


def test_deal_breaker_matches_whole_words_only():
    result = MatcherEngine().score(PROFILE, _job("Python senior role. Great recall of gamblingly."))
    assert result.vetoed is False and result.score > 0


def test_no_deal_breakers_behaves_as_before():
    profile = {k: v for k, v in PROFILE.items() if k != "deal_breakers"}
    result = MatcherEngine().score(profile, _job("Senior Python and FastAPI role."))
    assert result.vetoed is False and result.score > 0


def test_expired_deadline_zeroes_the_score():
    result = MatcherEngine().score(PROFILE, _job("Python role. Application deadline: 2020-01-15"))
    assert result.score == 0.0
    assert "expired" in result.flags


def test_future_deadline_is_flagged_but_kept():
    future = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d")
    result = MatcherEngine().score(PROFILE, _job(f"Python role. Apply before {future}."))
    assert result.score > 0
    assert f"deadline:{future}" in result.flags


def test_stale_posting_is_flagged_not_vetoed():
    old = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    result = MatcherEngine().score(PROFILE, _job("Python senior role.", posted_at=old))
    assert result.score > 0
    assert "stale" in result.flags


def test_strengths_and_gaps_are_reported():
    result = MatcherEngine().score(PROFILE, _job("Senior role: Python, Kubernetes and Terraform."))
    assert result.strengths == ["python"]
    assert result.gaps == ["kubernetes", "terraform"]
