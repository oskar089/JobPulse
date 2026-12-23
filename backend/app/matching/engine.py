import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from app.matching.vocabulary import find_terms, profile_text

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(days=60)
EXPIRED_FLAG = "expired"
STALE_FLAG = "stale"

_DEADLINE_RE = re.compile(
    r"(?:deadline|closing date|apply (?:before|by)|fecha l[ií]mite|cierre)"
    r"[^\n\d]{0,40}?"
    r"(?:(?P<iso>\d{4}-\d{2}-\d{2})|(?P<dmy>\d{1,2}/\d{1,2}/\d{4}))",
    re.IGNORECASE,
)


@dataclass
class MatchResult:
    """Result of scoring a job posting against a user profile."""

    score: float = 0.0  # 0–100
    factors: dict = field(default_factory=dict)  # per-factor breakdown
    strengths: list[str] = field(default_factory=list)  # posting terms the profile supports
    gaps: list[str] = field(default_factory=list)  # posting terms the profile lacks
    flags: list[str] = field(default_factory=list)  # "expired", "stale", "deadline:YYYY-MM-DD"
    vetoed: bool = False  # a profile deal-breaker appears in the posting


def find_deal_breakers(deal_breakers: list[str], text: str) -> list[str]:
    """Deal-breaker keywords present in ``text`` (whole-word, case-insensitive)."""
    found = []
    for keyword in deal_breakers:
        keyword = keyword.strip()
        if keyword and re.search(
            rf"(?<![\w-]){re.escape(keyword)}(?![\w-])", text or "", re.IGNORECASE
        ):
            found.append(keyword)
    return found


def _find_deadline(description: str) -> date | None:
    """First parseable deadline date announced in the posting, if any."""
    for match in _DEADLINE_RE.finditer(description or ""):
        try:
            if match.group("iso"):
                return date.fromisoformat(match.group("iso"))
            return datetime.strptime(match.group("dmy"), "%d/%m/%Y").date()
        except ValueError:
            continue
    return None


def _parse_posted_at(posted_at: object) -> datetime | None:
    if isinstance(posted_at, str):
        try:
            posted_at = datetime.fromisoformat(posted_at)
        except ValueError:
            return None
    if not isinstance(posted_at, datetime):
        return None
    return posted_at if posted_at.tzinfo else posted_at.replace(tzinfo=timezone.utc)


def posting_flags(description: str, posted_at: object = None) -> list[str]:
    """Deadline and staleness flags for a posting."""
    now = datetime.now(timezone.utc)
    flags = []
    deadline = _find_deadline(description)
    if deadline is not None:
        flags.append(EXPIRED_FLAG if deadline < now.date() else f"deadline:{deadline.isoformat()}")
    published = _parse_posted_at(posted_at)
    if published is not None and now - published > STALE_AFTER:
        flags.append(STALE_FLAG)
    return flags


class MatcherEngine:
    """Scoring engine that matches job postings against user profiles.

    Scores are computed from four weighted factors:
      - Role match (35%): how well the job title matches target roles
      - Tech stack match (30%): keyword overlap in job description
      - Location match (20%): city proximity and remote preference
      - Experience match (15%): seniority level alignment
    """

    WEIGHTS: dict[str, float] = {
        "role_match": 0.35,
        "tech_match": 0.30,
        "location_match": 0.20,
        "experience_match": 0.15,
    }

    def score(self, profile: dict, job: dict) -> MatchResult:
        """Compute a 0–100 match score.

        Returns a score of 0 immediately when the profile has no target
        roles or tech stack defined (per spec — no auto-apply without criteria).
        Uses headline, summary, skills, and work experience descriptions
        to enrich matching when provided via CV import.

        A profile deal-breaker found in the title or description vetoes the
        job (score 0, ``vetoed``). An expired deadline also zeroes the score;
        future deadlines and stale postings are only flagged.
        """
        target_roles = profile.get("target_roles") or []
        tech_stack = profile.get("tech_stack") or []
        job_title = job.get("title", "") or ""
        job_description = job.get("description", "") or ""

        posting_terms = find_terms(job_description)
        supported = posting_terms & find_terms(profile_text(profile))
        details = {
            "strengths": sorted(supported),
            "gaps": sorted(posting_terms - supported),
            "flags": posting_flags(job_description, job.get("posted_at")),
        }

        vetoes = find_deal_breakers(
            profile.get("deal_breakers") or [], f"{job_title}\n{job_description}"
        )
        if vetoes:
            return MatchResult(
                score=0.0,
                factors={"reason": "deal_breaker", "deal_breakers": vetoes},
                vetoed=True,
                **details,
            )

        if not target_roles or not tech_stack:
            logger.info("Profile has no target roles or tech stack — score = 0")
            return MatchResult(
                score=0.0,
                factors={"reason": "No target roles or tech stack defined"},
                **details,
            )

        role_match = self._score_role_match(
            target_roles,
            job_title,
            headline=profile.get("headline", ""),
            summary=profile.get("summary", ""),
        )
        tech_match = self._score_tech_match(
            tech_stack,
            job_description,
            skills=profile.get("skills") or [],
        )
        location_match = self._score_location(profile, job.get("location"))
        experience_match = self._score_experience(
            profile.get("experience_level", ""),
            job_description,
            work_experience=profile.get("work_experience") or [],
        )

        raw_score = (
            role_match * self.WEIGHTS["role_match"]
            + tech_match * self.WEIGHTS["tech_match"]
            + location_match * self.WEIGHTS["location_match"]
            + experience_match * self.WEIGHTS["experience_match"]
        )

        score = round(min(max(raw_score * 100, 0.0), 100.0), 1)
        if EXPIRED_FLAG in details["flags"]:
            score = 0.0

        return MatchResult(
            score=score,
            factors={
                "role_match": round(role_match, 3),
                "tech_match": round(tech_match, 3),
                "location_match": round(location_match, 3),
                "experience_match": round(experience_match, 3),
            },
            **details,
        )

    def _score_role_match(
        self,
        target_roles: list[str],
        job_title: str,
        headline: str = "",
        summary: str = "",
    ) -> float:
        """Score 0–1 based on title overlap with target roles + headline/summary.

        If the job title doesn't directly match a target role, checks whether
        the profile's headline or summary (e.g. "Full Stack Developer") aligns
        with the job title as a fallback.
        """
        if not job_title:
            return 0.0
        title_lower = job_title.lower()

        # Direct role match: an exact match on any role beats a partial one
        title_tokens = set(title_lower.split())
        partial_match = False
        for role in target_roles:
            role_lower = role.lower()
            if role_lower in title_lower or title_lower in role_lower:
                return 1.0
            if set(role_lower.split()) & title_tokens:
                partial_match = True
        if partial_match:
            return 0.5

        # Fallback: check headline/summary against job title
        profile_text = f"{headline} {summary}".lower()
        if profile_text:
            profile_tokens = set(profile_text.split())
            if profile_tokens & title_tokens:
                return 0.3

        return 0.0

    def _score_tech_match(
        self,
        tech_stack: list[str],
        description: str,
        skills: list | None = None,
    ) -> float:
        """Score 0–1 as ratio of tech keywords (+ CV skills) found in description."""
        all_tech = list(tech_stack)
        if skills:
            # Flatten skills: could be strings or {name, level} objects
            for s in skills:
                if isinstance(s, dict):
                    name = s.get("name", "")
                    if name:
                        all_tech.append(name)
                elif isinstance(s, str):
                    all_tech.append(s)

        if not all_tech or not description:
            return 0.0
        desc_lower = description.lower()
        matched = sum(1 for tech in all_tech if tech.lower() in desc_lower)
        return min(matched / len(all_tech), 1.0)

    def _score_location(self, profile: dict, job_location: str | None) -> float:
        """Score 0–1 based on location compatibility."""
        if not job_location:
            return 0.5
        if profile.get("remote_only", False):
            return 1.0
        preferred = profile.get("locations") or []
        if not preferred:
            return 0.5
        loc_lower = job_location.lower()
        for pref in preferred:
            if pref.lower() in loc_lower or loc_lower in pref.lower():
                return 1.0
        return 0.0

    def _score_experience(
        self,
        experience_level: str,
        description: str,
        work_experience: list | None = None,
    ) -> float:
        """Score 0–1 based on seniority alignment + work history.

        Uses the user's experience level and optionally checks work
        experience descriptions for seniority keywords.
        """
        if not experience_level:
            return 0.5

        levels = {"junior": 1, "mid": 2, "senior": 3, "lead": 4}
        user_lvl = levels.get(experience_level.lower(), 0)
        if user_lvl == 0:
            return 0.5

        # Build a combined text from the job description + work history
        combined = (description or "").lower()
        if work_experience:
            for exp in work_experience:
                if isinstance(exp, dict):
                    desc = exp.get("description", "") or ""
                    role = exp.get("role", "") or ""
                    combined += f" {desc} {role}".lower()

        for lvl_name, lvl_val in levels.items():
            if re.search(rf"\b{lvl_name}\b", combined):
                diff = abs(user_lvl - lvl_val)
                if diff == 0:
                    return 1.0
                if diff == 1:
                    return 0.5
                return 0.0
        return 0.5
