import asyncio
import hashlib
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from app.scrapers.stealth import apply_stealth, calculate_backoff
from app.security.browser_guard import install_request_guard
from app.security.url_guard import assert_public_url

logger = logging.getLogger(__name__)

# Browser-internal URLs that never leave the page, so they cannot reach the network.

# Query parameters that vary between page loads without identifying the job.
_TRACKING_PARAMS = frozenset({"ebp", "lc", "pagenum", "position", "refid", "trackingid", "trk"})
_TRACKING_PREFIXES = ("utm_",)

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

_POSTING_TIMEOUT_MS = 15000
_POSTING_PAUSE_SECONDS = 3
_HTTP_ERROR = 400
_HTTP_TOO_MANY_REQUESTS = 429


@dataclass
class PortalSelectors:
    """Selectors used by the scraper to extract job fields from a portal page."""

    job_card: str
    title: str
    company: str
    location: str | None = None
    description: str = ""
    url: str = ""
    salary: str | None = None
    posted_date: str | None = None
    apply_button: str | None = None


@dataclass
class ScrapedJob:
    """Structured result from a single job listing scrape."""

    external_id: str | None = None
    title: str = ""
    company: str = ""
    location: str | None = None
    description: str = ""
    url: str = ""
    salary_range: str | None = None
    posted_at: str | None = None  # Kept as string for flexibility across portals
    language: str = "en"


def _is_tracking_param(name: str) -> bool:
    lowered = name.lower()
    return lowered in _TRACKING_PARAMS or lowered.startswith(_TRACKING_PREFIXES)


def resolve_job_identity(job: ScrapedJob, base_url: str) -> ScrapedJob:
    """Make the job URL absolute and derive a stable ``external_id`` from it.

    The identifier ignores the fragment and tracking parameters so the same
    posting scraped twice is recognised as one job.
    """
    if not job.url:
        return job
    job.url = urljoin(base_url, job.url)
    parts = urlsplit(job.url)
    query = sorted(
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(name)
    )
    canonical = urlunsplit(
        (parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), "")
    )
    job.external_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return job


class ScraperEngine:
    """Async Playwright-based scraping engine with configurable selectors.

    Usage:
        async with ScraperEngine(headless=True, timeout=30000) as engine:
            jobs = await engine.scrape(url, selectors, max_results=25)
    """

    def __init__(
        self,
        headless: bool = True,
        timeout: int = 30000,
    ) -> None:
        self.headless = headless
        self.timeout = timeout
        self._browser: Any | None = None
        self._playwright: Any | None = None

    async def _get_browser(self) -> Any:
        """Lazy-init the Playwright browser instance."""
        if self._browser is None:
            from playwright.async_api import async_playwright

            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=self.headless,
            )
        return self._browser

    async def scrape(
        self,
        url: str,
        selectors: PortalSelectors,
        max_results: int = 25,
    ) -> list[ScrapedJob]:
        """Scrape a portal page and return parsed job listings.

        Retries up to 5 times with exponential backoff and jitter.
        If all stealth retries fail, falls back to non-stealth mode once.
        """
        await assert_public_url(url)

        last_error: Exception | None = None
        use_stealth = True

        for attempt in range(5):
            try:
                return await self._scrape_page(url, selectors, max_results, use_stealth=use_stealth)
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Scrape attempt %d/5 failed for %s: %s",
                    attempt + 1,
                    url,
                    exc,
                )
                if attempt < 4:
                    delay = calculate_backoff(attempt)
                    await asyncio.sleep(delay / 1000.0)

                    # Fallback: on last stealth retry failure, retry once without stealth
                    if use_stealth and attempt == 2:
                        logger.warning(
                            "Stealth retries exhausted for %s — falling back to non-stealth mode",
                            url,
                        )
                        use_stealth = False

        raise RuntimeError(
            f"Scrape failed after 5 retries for {url}: {last_error}",
        ) from last_error

    async def dry_run(
        self,
        url: str,
        selectors: PortalSelectors,
    ) -> list[ScrapedJob]:
        """Run a dry-run scrape for testing purposes.

        Identical to scrape() but explicitly named to signal that results
        should NOT be persisted by the caller.
        """
        return await self.scrape(url, selectors, max_results=10)

    async def _scrape_page(
        self,
        url: str,
        selectors: PortalSelectors,
        max_results: int,
        use_stealth: bool = True,
    ) -> list[ScrapedJob]:
        """Perform a single scrape attempt against the given URL.

        Args:
            url: The portal URL to scrape.
            selectors: CSS selectors for extracting job fields.
            max_results: Maximum number of job listings to return.
            use_stealth: Whether to inject Playwright stealth scripts
                         before navigation. Set False for fallback mode.
        """
        browser = await self._get_browser()
        context = await browser.new_context(user_agent=_USER_AGENT)

        try:
            guard = await install_request_guard(context)

            # Inject stealth before any navigation (Task 5.2)
            if use_stealth:
                try:
                    await apply_stealth(context)
                except Exception as exc:
                    logger.warning("Stealth injection failed: %s", exc)
                    # Continue without stealth — don't break the scrape

            page = None
            try:
                page = await guard.new_page()
                await page.goto(url, timeout=self.timeout, wait_until="domcontentloaded")

                # Wait for the job card container to appear
                await page.wait_for_selector(selectors.job_card, timeout=self.timeout)

                cards = await page.query_selector_all(selectors.job_card)
                cards = cards[:max_results]

                jobs: list[ScrapedJob] = []
                for card in cards:
                    try:
                        job = resolve_job_identity(await self._extract_job(card, selectors), url)
                        if job.title and job.company:
                            jobs.append(job)
                    except Exception as exc:
                        logger.debug("Skipping malformed card: %s", exc)
                        continue

                return jobs
            finally:
                if page is not None:
                    await page.close()
        finally:
            await context.close()

    async def fetch_descriptions(self, urls: list[str], selector: str) -> dict[str, str]:
        """Read the description of each posting page, one at a time.

        Postings that cannot be read are left out of the result. Stops at the
        first rate-limit response instead of insisting.
        """
        browser = await self._get_browser()
        context = await browser.new_context(user_agent=_USER_AGENT)
        descriptions: dict[str, str] = {}
        try:
            guard = await install_request_guard(context)
            page = await guard.new_page()
            for index, url in enumerate(urls):
                if index:
                    await asyncio.sleep(_POSTING_PAUSE_SECONDS)
                try:
                    response = await page.goto(
                        url, timeout=_POSTING_TIMEOUT_MS, wait_until="domcontentloaded"
                    )
                    status = response.status if response else 0
                    if status == _HTTP_TOO_MANY_REQUESTS:
                        logger.warning(
                            "Rate limited after %d of %d postings; the rest wait for the next run",
                            index,
                            len(urls),
                        )
                        break
                    if status >= _HTTP_ERROR:
                        logger.warning("Posting %s returned HTTP %d", url, status)
                        continue
                    element = await page.wait_for_selector(selector, timeout=_POSTING_TIMEOUT_MS)
                    text = (await element.inner_text()).strip()
                except Exception as exc:
                    logger.warning("Could not read the posting %s: %s", url, exc)
                    continue
                if text:
                    descriptions[url] = text
        finally:
            await context.close()
        return descriptions

    async def _extract_job(
        self,
        card: Any,
        selectors: PortalSelectors,
    ) -> ScrapedJob:
        """Extract job fields from a single card element using the given selectors."""
        title_el = await card.query_selector(selectors.title)
        company_el = await card.query_selector(selectors.company)
        url_el = await card.query_selector(selectors.url) if selectors.url else None

        title = await title_el.inner_text() if title_el else ""
        company = await company_el.inner_text() if company_el else ""
        href = await url_el.get_attribute("href") if url_el else ""

        location = None
        if selectors.location:
            loc_el = await card.query_selector(selectors.location)
            if loc_el:
                location = (await loc_el.inner_text()).strip()

        description = ""
        if selectors.description:
            desc_el = await card.query_selector(selectors.description)
            if desc_el:
                description = await desc_el.inner_text()

        salary_range = None
        if selectors.salary:
            sal_el = await card.query_selector(selectors.salary)
            if sal_el:
                salary_range = (await sal_el.inner_text()).strip()

        posted_at = None
        if selectors.posted_date:
            date_el = await card.query_selector(selectors.posted_date)
            if date_el:
                posted_attr = await date_el.get_attribute("datetime")
                posted_at = posted_attr or (await date_el.inner_text()).strip()

        return ScrapedJob(
            title=title.strip(),
            company=company.strip(),
            location=location,
            description=description.strip() if description else "",
            url=href.strip() if href else "",
            salary_range=salary_range,
            posted_at=posted_at,
            language="en",
        )

    async def close(self) -> None:
        """Close the browser and Playwright instance."""
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

    async def __aenter__(self) -> "ScraperEngine":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()
