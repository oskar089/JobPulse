"""Migrations 008 and 009 repair the stored LinkedIn and Computrabajo built-in portals."""

from __future__ import annotations

import ast
import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

BACKEND_DIR = Path(__file__).resolve().parents[1]
VERSIONS_DIR = BACKEND_DIR / "alembic" / "versions"
SEED_FILE = BACKEND_DIR / "seed_portals.py"
OLD_LINKEDIN_URL = "https://www.linkedin.com/jobs/"
OLD_COMPUTRABAJO_URL = "https://www.computrabajo.com.ar/empleos"
CUSTOM_URL = "https://www.linkedin.com/jobs/search?keywords=python"

metadata = sa.MetaData()
portal = sa.Table(
    "portal",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("user_id", sa.String),
    sa.Column("name", sa.String),
    sa.Column("base_url", sa.String),
    sa.Column("job_listing_url", sa.String),
    sa.Column("selectors", sa.JSON),
    sa.Column("is_builtin", sa.Boolean),
    sa.Column("is_enabled", sa.Boolean),
)


def _load(filename: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(filename, VERSIONS_DIR / f"{filename}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def migration() -> ModuleType:
    return _load("20261223_120000_fix_builtin_portal_listings")


@pytest.fixture
def detail_migration() -> ModuleType:
    return _load("20261223_130000_add_detail_description_selectors")


@pytest.fixture
def connection() -> Iterator[sa.Connection]:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        metadata.create_all(conn)
        yield conn
    engine.dispose()


def _insert(conn: sa.Connection, portal_id: str, name: str, url: str, **fields) -> None:
    row = {
        "id": portal_id,
        "name": name,
        "base_url": "https://old.example.com",
        "job_listing_url": url,
        "selectors": {"job_card": ".old"},
        "is_builtin": True,
        "is_enabled": False,
        **fields,
    }
    conn.execute(portal.insert().values(**row))


def _rows(conn: sa.Connection) -> dict[str, dict]:
    return {row["id"]: dict(row) for row in conn.execute(sa.select(portal)).mappings()}


def _run(conn: sa.Connection, step) -> None:
    with Operations.context(MigrationContext.configure(conn)):
        step()


def _seeded() -> dict[str, dict]:
    for node in ast.parse(SEED_FILE.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "BUILTIN_PORTALS":
            return {entry["name"]: entry for entry in ast.literal_eval(node.value)}
    pytest.fail("BUILTIN_PORTALS not found")


def test_upgrades_match_the_seed_and_keep_enabled_flag(
    connection, migration, detail_migration
) -> None:
    _insert(connection, "li", "LinkedIn", OLD_LINKEDIN_URL, is_enabled=True)
    _insert(connection, "ct", "Computrabajo", OLD_COMPUTRABAJO_URL)

    _run(connection, migration.upgrade)
    _run(connection, detail_migration.upgrade)

    rows, seeded = _rows(connection), _seeded()
    for portal_id, name in (("li", "LinkedIn"), ("ct", "Computrabajo")):
        for field in ("base_url", "job_listing_url", "selectors"):
            assert rows[portal_id][field] == seeded[name][field]
    assert rows["li"]["is_enabled"] is True
    assert rows["ct"]["is_enabled"] is False


def test_upgrade_leaves_customized_and_unrelated_portals_alone(connection, migration) -> None:
    _insert(connection, "edited", "LinkedIn", CUSTOM_URL)
    _insert(connection, "owned", "LinkedIn", OLD_LINKEDIN_URL, is_builtin=False, user_id="u1")
    _insert(connection, "infojobs", "Infojobs", "https://www.infojobs.net/ofertas-trabajo")
    before = _rows(connection)

    _run(connection, migration.upgrade)

    assert _rows(connection) == before


def test_downgrade_restores_the_previous_listing(connection, migration) -> None:
    _insert(connection, "li", "LinkedIn", OLD_LINKEDIN_URL)
    _insert(connection, "ct", "Computrabajo", OLD_COMPUTRABAJO_URL)
    _run(connection, migration.upgrade)

    _run(connection, migration.downgrade)

    rows = _rows(connection)
    assert rows["li"]["job_listing_url"] == OLD_LINKEDIN_URL
    assert rows["ct"]["job_listing_url"] == OLD_COMPUTRABAJO_URL
    assert "data-occludable-job-id" in json.dumps(rows["li"]["selectors"])
    assert "data-id-oferta" in json.dumps(rows["ct"]["selectors"])


def test_detail_selector_is_reversible_and_skips_other_portals(
    connection, migration, detail_migration
) -> None:
    _insert(connection, "li", "LinkedIn", OLD_LINKEDIN_URL)
    _run(connection, migration.upgrade)
    _insert(connection, "edited", "LinkedIn", CUSTOM_URL)
    _insert(connection, "infojobs", "Infojobs", "https://www.infojobs.net/ofertas-trabajo")
    before = _rows(connection)

    _run(connection, detail_migration.upgrade)
    after = _rows(connection)
    assert after["li"]["selectors"]["detail_description"]
    assert {k: v for k, v in after.items() if k != "li"} == {
        k: v for k, v in before.items() if k != "li"
    }

    _run(connection, detail_migration.downgrade)
    assert _rows(connection) == before
