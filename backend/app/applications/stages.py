"""Application stages and the transitions a user may perform between them.

pending, applying, submitted and failed are set by the pipeline; the user
moves an application through the hiring process from submitted onwards.
"""

from enum import StrEnum


class ApplicationStage(StrEnum):
    PENDING = "pending"
    APPLYING = "applying"
    SUBMITTED = "submitted"
    FAILED = "failed"
    INTERVIEW = "interview"
    OFFER = "offer"
    HIRED = "hired"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


ALLOWED_TRANSITIONS: dict[ApplicationStage, frozenset[ApplicationStage]] = {
    ApplicationStage.PENDING: frozenset(),
    ApplicationStage.APPLYING: frozenset(),
    ApplicationStage.SUBMITTED: frozenset(
        {
            ApplicationStage.INTERVIEW,
            ApplicationStage.OFFER,
            ApplicationStage.REJECTED,
            ApplicationStage.WITHDRAWN,
        }
    ),
    # interview -> interview records a new interview round
    ApplicationStage.INTERVIEW: frozenset(
        {
            ApplicationStage.INTERVIEW,
            ApplicationStage.OFFER,
            ApplicationStage.REJECTED,
            ApplicationStage.WITHDRAWN,
        }
    ),
    ApplicationStage.OFFER: frozenset(
        {ApplicationStage.HIRED, ApplicationStage.REJECTED, ApplicationStage.WITHDRAWN}
    ),
    ApplicationStage.FAILED: frozenset({ApplicationStage.WITHDRAWN}),
    ApplicationStage.HIRED: frozenset(),
    ApplicationStage.REJECTED: frozenset(),
    ApplicationStage.WITHDRAWN: frozenset(),
}


def can_transition(current: str, new: str) -> bool:
    """Return whether a user may move an application from ``current`` to ``new``."""
    if current not in ApplicationStage or new not in ApplicationStage:
        return False
    return ApplicationStage(new) in ALLOWED_TRANSITIONS[ApplicationStage(current)]
