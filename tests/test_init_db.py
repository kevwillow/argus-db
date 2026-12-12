"""db.init_db builds an empty database from db/schema.sql.

The old init_db replayed every migration and failed at 0034 on an empty
database, leaving a partial one behind (review, 2026-12-12).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from db import init_db

REPO = Path(__file__).resolve().parents[1]
CANONICAL = REPO / "db" / "argus.db"


def _objects(db: Path) -> set[tuple[str, str]]:
    con = sqlite3.connect(db)
    try:
        return set(con.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"))
    finally:
        con.close()


def test_fresh_build_has_the_schema_and_no_rows(tmp_path: Path) -> None:
    db = tmp_path / "fresh.db"
    assert init_db.init_db(db) is True
    con = sqlite3.connect(db)
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"identifiers", "manufacturers", "behavioral_signatures", "schema_version"} <= names
    assert con.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] >= 35
    assert con.execute("SELECT COUNT(*) FROM identifiers").fetchone()[0] == 0
    con.close()


def test_second_run_changes_nothing(tmp_path: Path) -> None:
    db = tmp_path / "fresh.db"
    init_db.init_db(db)
    before = _objects(db)
    assert init_db.init_db(db) is False
    assert _objects(db) == before


@pytest.mark.canonical_db
def test_schema_file_matches_the_canonical_database(tmp_path: Path) -> None:
    """Drift guard: a migration that changes the schema must regenerate
    db/schema.sql (python3 -m db.init_db --write-schema-from db/argus.db)."""
    assert init_db.dump_schema(CANONICAL) == init_db.SCHEMA_PATH.read_text(encoding="utf-8")
    fresh = tmp_path / "fresh.db"
    init_db.init_db(fresh)
    assert _objects(fresh) == _objects(CANONICAL)
