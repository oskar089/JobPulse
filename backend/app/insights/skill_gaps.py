"""Aggregate the skill gaps recorded in each application's match details."""

from collections import Counter

DEFAULT_LIMIT = 20
SHARE_DECIMALS = 3


def aggregate_skill_gaps(match_details_list: list[dict], limit: int = DEFAULT_LIMIT) -> list[dict]:
    """Count how many applications list each skill as a gap.

    Only dict details count as applications with details; non-list ``gaps`` and
    non-string or blank entries are ignored, and a skill counts once per application.
    """
    details = [entry for entry in match_details_list if isinstance(entry, dict)]
    counts: Counter[str] = Counter()
    for entry in details:
        gaps = entry.get("gaps")
        if not isinstance(gaps, list):
            continue
        counts.update({gap.strip() for gap in gaps if isinstance(gap, str) and gap.strip()})

    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [
        {"skill": skill, "count": count, "share": round(count / len(details), SHARE_DECIMALS)}
        for skill, count in ranked
    ]
