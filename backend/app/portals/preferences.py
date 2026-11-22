"""Per-user enabled state for portals, shared by the portal and pipeline routers."""

from typing import Any

from sqlalchemy import ColumnElement, Select, and_, func

from app.models import Portal, UserPortalPreference


def join_user_preference(query: Select[Any], user_id: str) -> Select[Any]:
    """Outer-join the user's preference row onto a query over Portal."""
    return query.outerjoin(
        UserPortalPreference,
        and_(
            UserPortalPreference.portal_id == Portal.id,
            UserPortalPreference.user_id == user_id,
        ),
    )


def effective_is_enabled() -> ColumnElement[bool]:
    """The user's preference when one exists, otherwise the portal's own flag.

    Requires the query to be built with ``join_user_preference``.
    """
    return func.coalesce(UserPortalPreference.is_enabled, Portal.is_enabled)
