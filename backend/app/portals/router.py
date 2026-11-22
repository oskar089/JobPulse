import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import not_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.router import get_current_user_id
from app.database import get_session
from app.middleware.rate_limit import limiter
from app.models import Portal, UserPortalPreference
from app.path_params import UUIDPath
from app.portals.dedup import dedupe_portals_by_name
from app.portals.preferences import effective_is_enabled, join_user_preference
from app.portals.schemas import PortalCreate, PortalResponse, PortalUpdate
from app.scrapers.engine import PortalSelectors as EngineSelectors
from app.scrapers.engine import ScraperEngine
from app.security.url_guard import UnsafeURLError, assert_public_url

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/portals", tags=["portals"])


async def _get_portal_or_404(
    portal_id: UUIDPath,
    session: AsyncSession,
) -> Portal:
    """Fetch a portal by ID or raise 404."""
    result = await session.execute(select(Portal).where(Portal.id == portal_id))
    portal = result.scalar_one_or_none()
    if portal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Portal not found",
        )
    return portal


async def _assert_public_urls(*urls: str | None) -> None:
    """Raise 422 if any URL resolves to a private or reserved destination."""
    for url in urls:
        if not url:
            continue
        try:
            await assert_public_url(url)
        except UnsafeURLError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc


def _assert_owner(portal: Portal, user_id: str) -> None:
    """Raise 403 if the current user does not own the portal."""
    if portal.is_builtin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Built-in portals cannot be modified",
        )
    if portal.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not own this portal",
        )


def _response_for(portal: Portal, is_enabled: bool) -> PortalResponse:
    """Serialize a portal with the enabled state the current user sees."""
    return PortalResponse.model_validate(portal).model_copy(update={"is_enabled": is_enabled})


@router.get("", response_model=list[PortalResponse])
async def list_portals(
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """List the current user's portals and all built-in portals, deduplicated by name.

    If a user created their own portal with the same name as a built-in one,
    the user's version wins (they may have customized selectors).
    """
    result = await session.execute(
        join_user_preference(select(Portal, effective_is_enabled()), user_id)
        .where(
            or_(
                Portal.user_id == user_id,
                Portal.user_id.is_(None),
            ),
        )
        .order_by(Portal.name),
    )
    rows = result.all()
    enabled_by_id = {portal.id: is_enabled for portal, is_enabled in rows}
    return [
        _response_for(portal, enabled_by_id[portal.id])
        for portal in dedupe_portals_by_name(portal for portal, _ in rows)
    ]


@router.post("", response_model=PortalResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_portal(
    request: Request,
    body: PortalCreate,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Create a new portal configuration for the current user."""
    await _assert_public_urls(str(body.base_url), str(body.job_listing_url))
    portal = Portal(
        user_id=user_id,
        name=body.name,
        base_url=str(body.base_url),
        job_listing_url=str(body.job_listing_url),
        selectors=body.selectors.model_dump(),
        scrape_interval_min=body.scrape_interval_min,
    )
    session.add(portal)
    await session.flush()
    return portal


@router.get("/{portal_id}", response_model=PortalResponse)
async def get_portal(
    portal_id: UUIDPath,
    session: AsyncSession = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    """Get a single portal configuration by ID."""
    portal = await _get_portal_or_404(portal_id, session)
    _assert_owner(portal, user_id)
    return portal


@router.put("/{portal_id}", response_model=PortalResponse)
async def update_portal(
    portal_id: UUIDPath,
    body: PortalUpdate,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Update a portal configuration (owner only)."""
    portal = await _get_portal_or_404(portal_id, session)
    _assert_owner(portal, user_id)

    await _assert_public_urls(
        str(body.base_url) if body.base_url else None,
        str(body.job_listing_url) if body.job_listing_url else None,
    )

    update_data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    for url_field in ("base_url", "job_listing_url"):
        if update_data.get(url_field) is not None:
            update_data[url_field] = str(update_data[url_field])
    if "selectors" in update_data and body.selectors is not None:
        update_data["selectors"] = body.selectors.model_dump()

    for field, value in update_data.items():
        setattr(portal, field, value)

    await session.flush()
    return portal


@router.delete("/{portal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_portal(
    portal_id: UUIDPath,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Delete a portal configuration (owner only)."""
    portal = await _get_portal_or_404(portal_id, session)
    _assert_owner(portal, user_id)

    await session.delete(portal)
    await session.flush()


async def _flip_preference(session: AsyncSession, user_id: str, portal_id: str) -> bool | None:
    """Atomically negate the user's preference; return the new value, or None if absent."""
    return await session.scalar(
        update(UserPortalPreference)
        .where(
            UserPortalPreference.user_id == user_id,
            UserPortalPreference.portal_id == portal_id,
        )
        .values(is_enabled=not_(UserPortalPreference.is_enabled))
        .returning(UserPortalPreference.is_enabled)
    )


@router.patch("/{portal_id}/toggle", response_model=PortalResponse)
async def toggle_portal(
    portal_id: UUIDPath,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Toggle a portal's enabled state.

    Built-in portals are shared, so the toggle is stored as the current user's
    preference; user-owned portals are toggled directly (owner only).
    """
    portal = await _get_portal_or_404(portal_id, session)
    if portal.is_builtin:
        is_enabled = await _flip_preference(session, user_id, portal.id)
        if is_enabled is None:
            try:
                async with session.begin_nested():
                    session.add(
                        UserPortalPreference(
                            user_id=user_id, portal_id=portal.id, is_enabled=not portal.is_enabled
                        )
                    )
                is_enabled = not portal.is_enabled
            except IntegrityError:
                # A concurrent toggle created the row first; flip that row instead.
                is_enabled = await _flip_preference(session, user_id, portal.id)
        return _response_for(portal, bool(is_enabled))

    _assert_owner(portal, user_id)
    portal.is_enabled = not portal.is_enabled
    await session.flush()
    await session.refresh(portal)
    return portal


@router.post("/{portal_id}/dry-run")
async def dry_run_portal(
    portal_id: UUIDPath,
    test_url: str | None = Query(
        default=None,
        description="Override the portal's job_listing_url for this test run",
    ),
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Run a dry‑run scrape against a portal and return parsed jobs without persisting.

    Accepts an optional `test_url` query parameter to override the portal's
    configured `job_listing_url` — useful for testing with a different search
    or a local HTML fixture.
    """
    portal = await _get_portal_or_404(portal_id, session)
    _assert_owner(portal, user_id)

    await _assert_public_urls(test_url)

    # Build engine‑compatible selectors from the stored JSON
    raw: dict[str, Any] = portal.selectors
    selectors = EngineSelectors(
        job_card=raw.get("job_card", ""),
        title=raw.get("title", ""),
        company=raw.get("company", ""),
        location=raw.get("location"),
        description=raw.get("description", ""),
        url=raw.get("url", ""),
        salary=raw.get("salary"),
        posted_date=raw.get("posted_date"),
        apply_button=raw.get("apply_button"),
    )

    url = test_url or portal.job_listing_url

    try:
        async with ScraperEngine(headless=True, timeout=30000) as engine:
            jobs = await engine.dry_run(url, selectors)
    except Exception as exc:
        logger.error("Dry-run failed for portal %s: %s", portal_id, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Dry-run scrape failed. Check the portal configuration and URL.",
        ) from exc

    if not jobs:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Dry-run returned zero results. Check your selectors or the portal URL.",
        )

    return {
        "portal_id": portal_id,
        "portal_name": portal.name,
        "url": url,
        "jobs": [
            {
                "title": j.title,
                "company": j.company,
                "location": j.location,
                "description": j.description[:500] if j.description else "",
                "url": j.url,
                "salary_range": j.salary_range,
                "posted_at": j.posted_at,
            }
            for j in jobs
        ],
        "total": len(jobs),
    }
