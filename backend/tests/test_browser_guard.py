"""The browser request guard must check every hop, including redirects."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest
from playwright.async_api import Browser, async_playwright
from playwright.async_api import Error as PlaywrightError

from app.security import browser_guard
from app.security.browser_guard import install_request_guard
from app.security.url_guard import UnsafeURLError


class _Server:
    def __init__(self, handler: type[BaseHTTPRequestHandler]) -> None:
        self.hits: list[str] = []
        server = self

        class _Handler(handler):  # type: ignore[valid-type,misc]
            def do_GET(self) -> None:  # noqa: N802
                server.hits.append(self.path)
                super().do_GET()

            def log_message(self, *args: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class _SecretHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = b"<html><body>internal-secret</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
async def guarded_browser() -> AsyncIterator[Browser]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        yield browser
        await browser.close()


@pytest.fixture
def servers() -> Iterator[tuple[_Server, _Server]]:
    internal = _Server(_SecretHandler)

    class _RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{internal.port}/secret")
            self.send_header("Content-Length", "0")
            self.end_headers()

    public = _Server(_RedirectHandler)
    yield public, internal
    public.close()
    internal.close()


async def test_redirect_to_non_public_host_is_blocked(
    guarded_browser: Browser, servers: tuple[_Server, _Server]
) -> None:
    public, internal = servers

    async def fake_assert_public_url(url: str) -> None:
        if f":{internal.port}" in url:
            raise UnsafeURLError("private")

    context = await guarded_browser.new_context()
    try:
        with patch.object(browser_guard, "assert_public_url", fake_assert_public_url):
            guard = await install_request_guard(context)
            page = await guard.new_page()
            with pytest.raises(PlaywrightError):
                await page.goto(f"http://127.0.0.1:{public.port}/start", timeout=10_000)
    finally:
        await context.close()

    assert public.hits == ["/start"]
    assert internal.hits == []


async def test_public_page_still_loads(
    guarded_browser: Browser, servers: tuple[_Server, _Server]
) -> None:
    _, internal = servers

    async def allow_all(url: str) -> None:
        return None

    context = await guarded_browser.new_context()
    try:
        with patch.object(browser_guard, "assert_public_url", allow_all):
            guard = await install_request_guard(context)
            page = await guard.new_page()
            await page.goto(f"http://127.0.0.1:{internal.port}/secret", timeout=10_000)
            assert "internal-secret" in await page.content()
    finally:
        await context.close()
