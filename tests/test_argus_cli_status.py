"""Tests for argus_cli.py `status` command — post-CP31 hub+arm reporting.

Per MAC-198 dispatch §Tests: assert hub+arm reporting line present in output.

The status command pulls from the live `db/argus.db` by default, but we
exercise it against a synthetic in-process DB to avoid coupling to the
production corpus row counts.
"""

from __future__ import annotations

import io
import sqlite3
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import argus_cli

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "db" / "migrations"


def _build_db(db_path: Path, *, with_cp31: bool) -> None:
    """Apply migrations 0001..0024 (optionally +0025) to a file-backed DB.

    The 0001 initial migration seeds the canonical §2.1 manufacturers list;
    Parrot lands at id=25 deterministically across runs.
    """
    conn = sqlite3.connect(str(db_path))
    last = 25 if with_cp31 else 24
    files = sorted(
        p for p in MIGRATIONS_DIR.glob("*.sql")
        if p.name[:4].isdigit() and int(p.name[:4]) <= last
    )
    for f in files:
        conn.executescript(f.read_text())
    conn.close()


def _run_status(db_path: Path, state_path: Path) -> str:
    """Invoke argus_cli.cmd_status directly and capture stdout."""
    import argparse
    ns = argparse.Namespace(db_path=db_path, state_path=state_path)
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = argus_cli.cmd_status(ns)
    assert rc == 0, f"cmd_status returned {rc}"
    return buf.getvalue()


def test_status_hub_arm_line_post_cp31(tmp_path: Path) -> None:
    db_path = tmp_path / "argus.db"
    state_path = tmp_path / "PROJECT_STATE.md"
    state_path.write_text("Current phase: test\n")

    _build_db(db_path, with_cp31=True)

    output = _run_status(db_path, state_path)

    # Hub+arm line shape: "Manufacturers: N visible (hub) + 1 hidden (arm) = N+1 total"
    # Fresh-migration seed yields 34 hubs + 1 Parrot Automotive arm = 35 total.
    assert "Manufacturers:" in output, output
    assert "visible (hub)" in output, output
    assert "hidden (arm)" in output, output
    assert "= 35 total" in output, output
    assert "34 visible (hub)" in output, output
    assert "1 hidden (arm)" in output, output


def test_status_omits_hub_arm_line_pre_cp31(tmp_path: Path) -> None:
    """Pre-CP31 backup DBs lack the new columns; the status command must
    degrade gracefully (no hub+arm line, no exception)."""
    db_path = tmp_path / "argus.db"
    state_path = tmp_path / "PROJECT_STATE.md"
    state_path.write_text("Current phase: test\n")

    _build_db(db_path, with_cp31=False)

    output = _run_status(db_path, state_path)

    # No hub/arm line surfaces against a pre-CP31 DB
    assert "visible (hub)" not in output, output
    assert "hidden (arm)" not in output, output
    # But the row-counts block still includes manufacturers
    assert "manufacturers:" in output, output


# ─── blind-review fixes, 2026-12-12 ───────────────────────────────────────


def test_status_survives_a_db_missing_optional_tables(tmp_path: Path) -> None:
    """A partial DB (no schema_version, no extraction_runs) reports the gap
    instead of raising OperationalError."""
    db = tmp_path / "partial.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE identifiers (id INTEGER, superseded_by INTEGER)")
    conn.close()
    out = _run_status(db, tmp_path / "none.md")
    assert "schema_version: (table missing)" in out
    assert "Last extraction run: (none yet)" in out


# `validate` left this list when it was implemented; its exit codes are
# covered in tests/test_argus_cli_validate.py.
@pytest.mark.parametrize("cmd", ["export"])
def test_unimplemented_commands_exit_nonzero(cmd: str) -> None:
    assert argus_cli.main([cmd]) != 0


def test_superseded_oui_parent_is_labelled(tmp_path: Path) -> None:
    import argparse
    db = tmp_path / "oui.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE identifiers (id INTEGER, identifier TEXT, identifier_type TEXT,
          device_category TEXT, manufacturer TEXT, model TEXT, confidence INTEGER,
          source_url TEXT, source_type TEXT, source_excerpt TEXT,
          geographic_scope TEXT, first_seen TEXT, last_verified TEXT, notes TEXT,
          superseded_by INTEGER);
        INSERT INTO identifiers (id, identifier, identifier_type, superseded_by)
          VALUES (1, 'aa:bb:cc', 'oui', 7);
    """)
    conn.close()
    ns = argparse.Namespace(db_path=db, identifier="aa:bb:cc:00:11:22", source="db")
    buf = io.StringIO()
    with redirect_stdout(buf):
        argus_cli.cmd_query(ns)
    assert "superseded_by=7" in buf.getvalue()
