"""Network guard for Playwright browser contexts driven on behalf of users.

Two layers keep a Chromium context away from non-public hosts:

* ``context.route`` checks the first request of every page, popup, frame and
  worker from the moment it starts.
* Playwright calls route handlers only for the first URL of a redirect chain,
  so each page also gets a CDP ``Fetch`` session that pauses every request,
  including each redirect hop, and checks it again.

Residual risk: the check and Chromium resolve DNS separately, so a hostname
that changes its answer between the two (DNS rebinding) is not covered.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.security.url_guard import UnsafeURLError, assert_public_url

logger = logging.getLogger(__name__)

_INLINE_SCHEMES = ("data:", "blob:", "about:")


async def _is_allowed(url: str) -> bool:
    if url.startswith(_INLINE_SCHEMES):
        return True
    try:
        await assert_public_url(url)
    except UnsafeURLError:
        logger.warning("Blocked browser request to non-public URL: %s", url)
        return False
    return True


async def _guard_route(route: Any) -> None:
    if await _is_allowed(route.request.url):
        await route.continue_()
    else:
        await route.abort("blockedbyclient")


class RequestGuard:
    """Install with :meth:`install`, then open pages with :meth:`new_page`."""

    def __init__(self, context: Any) -> None:
        self._context = context
        self._attachments: dict[Any, asyncio.Task[None]] = {}

    async def install(self) -> None:
        await self._context.route("**/*", _guard_route)
        # Popups opened by page scripts are guarded as soon as they appear.
        self._context.on("page", self._attachment)

    async def new_page(self) -> Any:
        page = await self._context.new_page()
        await self._attachment(page)
        return page

    def _attachment(self, page: Any) -> asyncio.Task[None]:
        task = self._attachments.get(page)
        if task is None:
            task = asyncio.ensure_future(self._attach(page))
            self._attachments[page] = task
        return task

    async def _attach(self, page: Any) -> None:
        session = await self._context.new_cdp_session(page)

        async def on_paused(event: dict[str, Any]) -> None:
            request_id = event["requestId"]
            try:
                if await _is_allowed(event["request"]["url"]):
                    await session.send("Fetch.continueRequest", {"requestId": request_id})
                else:
                    await session.send(
                        "Fetch.failRequest",
                        {"requestId": request_id, "errorReason": "BlockedByClient"},
                    )
            except Exception as exc:  # the page or request may already be gone
                logger.debug("Request guard could not resolve %s: %s", request_id, exc)

        session.on("Fetch.requestPaused", lambda event: asyncio.ensure_future(on_paused(event)))
        await session.send(
            "Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]}
        )


async def install_request_guard(context: Any) -> RequestGuard:
    """Guard every request of ``context``; open pages through the returned guard."""
    guard = RequestGuard(context)
    await guard.install()
    return guard
