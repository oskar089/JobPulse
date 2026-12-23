"""Built-in portal contract.

Every built-in portal (the ``selectors`` of each entry in
``seed_portals.BUILTIN_PORTALS``) is a flat mapping from field name to CSS selector, consumed by
``app.scrapers.engine.ScraperEngine``:

Required keys (non-empty string):
    ``job_card``  repeated element wrapping one job in the listing page
    ``title``     job title, queried inside the card
    ``company``   company name, queried inside the card
    ``url``       link to the posting, queried inside the card

Optional keys (string or ``None``; ``None`` or ``""`` means "not available"):
    ``description``, ``location``, ``salary``, ``posted_date``, ``apply_button``
    ``detail_description``  description on the posting page itself, for portals whose
                            cards have none; read by ``app.tasks.scrape``

Any other key is a violation. Every non-empty selector must be a plausible CSS
selector: not blank, with balanced ``[]``/``()`` and closed quotes. Brackets
inside quoted attribute values are ignored and ``\\`` escapes the next char.

``tests/test_portal_contract.py`` enforces this over every built-in portal, so a
new built-in portal that breaks the contract fails the suite.
"""

REQUIRED_KEYS: tuple[str, ...] = ("job_card", "title", "company", "url")
OPTIONAL_KEYS: tuple[str, ...] = (
    "description",
    "location",
    "salary",
    "posted_date",
    "apply_button",
    "detail_description",
)
_CLOSING = {"]": "[", ")": "("}
_QUOTES = ("'", '"')


def _syntax_violation(selector: str) -> str | None:
    if not selector.strip():
        return "selector must not be blank"
    stack: list[str] = []
    quote: str | None = None
    escaped = False
    for char in selector:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
                quote = None
        elif char in _QUOTES:
            quote = char
        elif char in "[(":
            stack.append(char)
        elif char in _CLOSING:
            if not stack or stack.pop() != _CLOSING[char]:
                return "unbalanced brackets or parentheses"
    if quote:
        return "unbalanced quotes"
    if stack:
        return "unbalanced brackets or parentheses"
    return None


def validate_selectors(selectors: dict) -> list[str]:
    """Return every contract violation in ``selectors`` (empty list when valid)."""
    if not isinstance(selectors, dict):
        return ["selectors: must be a mapping"]

    violations = [
        f"{key}: required selector is missing" for key in REQUIRED_KEYS if key not in selectors
    ]
    for key, value in selectors.items():
        if key in REQUIRED_KEYS:
            if not isinstance(value, str) or not value.strip():
                violations.append(f"{key}: required selector must be a non-empty string")
                continue
        elif key in OPTIONAL_KEYS:
            if value is not None and not isinstance(value, str):
                violations.append(f"{key}: optional selector must be a string or None")
                continue
            if not value:
                continue
        else:
            violations.append(f"{key}: unknown selector key")
            continue
        problem = _syntax_violation(value)
        if problem:
            violations.append(f"{key}: {problem}")
    return violations
