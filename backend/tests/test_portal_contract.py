"""S5 portal contract: every built-in portal must satisfy app.scrapers.contract."""

import ast
import importlib
import pkgutil
from pathlib import Path

import pytest

import app.scrapers.builtin as builtin_package
from app.scrapers.contract import validate_selectors

SEED_FILE = Path(__file__).resolve().parents[1] / "seed_portals.py"
VALID = {
    "job_card": "article.card",
    "title": "h2 a",
    "company": "[data-testid=company]",
    "url": "a[href*='/jobs/']",
    "description": None,
    "location": "span.loc",
}


def _builtin_selector_sets() -> list[tuple[str, dict]]:
    found = []
    for module_info in pkgutil.iter_modules(builtin_package.__path__):
        module = importlib.import_module(f"{builtin_package.__name__}.{module_info.name}")
        for attr, value in vars(module).items():
            if attr.endswith("_SELECTORS"):
                found.append((f"{module_info.name}.{attr}", value))
    return found


def _seed_portals() -> list[dict]:
    """Read BUILTIN_PORTALS as a literal so the seed script's side effects never run."""
    if not SEED_FILE.exists():
        pytest.skip(f"{SEED_FILE} not present in this checkout")
    tree = ast.parse(SEED_FILE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "BUILTIN_PORTALS"
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    pytest.fail("seed_portals.py no longer defines a literal BUILTIN_PORTALS list")


BUILTIN_SETS = _builtin_selector_sets()


def test_builtin_modules_are_discovered():
    names = {name.split(".")[0] for name, _ in BUILTIN_SETS}
    assert {"bumeran", "computrabajo", "infojobs", "linkedin"} <= names


@pytest.mark.parametrize(("name", "selectors"), BUILTIN_SETS, ids=[n for n, _ in BUILTIN_SETS])
def test_builtin_selectors_satisfy_contract(name, selectors):
    assert validate_selectors(selectors) == []


def test_seeded_builtin_portals_satisfy_contract():
    portals = _seed_portals()

    assert portals
    for portal in portals:
        assert validate_selectors(portal["selectors"]) == [], portal["name"]


class TestValidateSelectors:
    def test_valid_selectors(self):
        assert validate_selectors(VALID) == []

    def test_optional_keys_may_be_omitted_none_or_empty(self):
        minimal = {key: VALID[key] for key in ("job_card", "title", "company", "url")}

        assert validate_selectors(minimal) == []
        assert validate_selectors({**minimal, "salary": None, "posted_date": ""}) == []

    def test_not_a_mapping(self):
        assert validate_selectors(["job_card"]) == ["selectors: must be a mapping"]

    def test_missing_required_key(self):
        selectors = {k: v for k, v in VALID.items() if k != "company"}

        assert validate_selectors(selectors) == ["company: required selector is missing"]

    @pytest.mark.parametrize("value", [None, "", "   ", 3])
    def test_required_key_must_be_non_empty_string(self, value):
        assert validate_selectors({**VALID, "title": value}) == [
            "title: required selector must be a non-empty string"
        ]

    def test_optional_key_must_be_string_or_none(self):
        assert validate_selectors({**VALID, "salary": ["span"]}) == [
            "salary: optional selector must be a string or None"
        ]

    def test_blank_optional_selector(self):
        assert validate_selectors({**VALID, "salary": "  "}) == [
            "salary: selector must not be blank"
        ]

    def test_unknown_key(self):
        assert validate_selectors({**VALID, "logo": "img"}) == ["logo: unknown selector key"]

    @pytest.mark.parametrize(
        "selector",
        ["a[href='x'", "div:not(.x", "a]", "div)", "a[href='x)']]", "[data-x=a)"],
    )
    def test_unbalanced_brackets(self, selector):
        assert validate_selectors({**VALID, "url": selector}) == [
            "url: unbalanced brackets or parentheses"
        ]

    @pytest.mark.parametrize("selector", ["a[href='x]", 'a[title="x]'])
    def test_unbalanced_quotes(self, selector):
        assert validate_selectors({**VALID, "url": selector}) == ["url: unbalanced quotes"]

    def test_brackets_inside_quotes_are_ignored(self):
        assert validate_selectors({**VALID, "url": "a[title='[x)']"}) == []

    def test_reports_every_violation(self):
        selectors = {"job_card": "div(", "title": "h2", "url": "a", "extra": "p"}

        assert validate_selectors(selectors) == [
            "company: required selector is missing",
            "job_card: unbalanced brackets or parentheses",
            "extra: unknown selector key",
        ]
