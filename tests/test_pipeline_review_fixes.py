"""Regression tests for pipeline bugs found by the 2026-12-12 blind reviews.

Each test failed on origin/main at cf840e2 and passes with the fix.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from db.extraction import ble_uuid_disambig, fcc_grantees_allowlist
from db.sources import council_minutes, fcc_id
from db.validation import export_behavioral_signatures, export_lynceus


@pytest.mark.parametrize("word", ["table", "enable", "available", "compatible"])
def test_ble_is_not_matched_inside_english_words(word: str) -> None:
    assert ble_uuid_disambig.has_ble_protocol_context(f"the {word} uuid")[0] is False


@pytest.mark.parametrize("text", ["ble uuid", "a ble_uuid", "(ble)", "ble-adv"])
def test_ble_still_matches_as_a_word(text: str) -> None:
    assert ble_uuid_disambig.has_ble_protocol_context(text) == (True, "ble")


def test_public_comment_redaction_needs_capitalised_names() -> None:
    text, counts = council_minutes.redact_text("then the vendor requested a delay")
    assert counts["public_comment"] == 0 and "vendor requested" in text
    text, counts = council_minutes.redact_text("Jane Doe said no")
    assert counts["public_comment"] == 1
    text, counts = council_minutes.redact_text("Jane Doe SAID no")
    assert counts["public_comment"] == 1


def test_fcc_grantee_csv_keeps_quoted_newlines() -> None:
    header = ",".join(fcc_id.EXPECTED_HEADER)
    row = 'ABC,"Acme\nCorp",addr,,city,ST,US,00000,contact,2020-01-01'
    rows = list(fcc_id.parse_grantees(f"{header}\n{row}\n".encode()))
    assert len(rows) == 1 and rows[0].grantee_name == "Acme\nCorp"


@pytest.mark.parametrize("mod", [export_lynceus, export_behavioral_signatures])
def test_pii_guard_halts_before_touching_the_export(mod, tmp_path: Path) -> None:
    out = tmp_path / "export.json"
    out.write_text("previous good export\n", encoding="utf-8")
    with pytest.raises(mod.Halt):
        mod._write_json(out, {"contact": "someone@example.com"})
    assert out.read_text(encoding="utf-8") == "previous good export\n"
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("opener", [
    export_lynceus._open_readonly,
    export_behavioral_signatures._open_readonly,
    lambda p: fcc_grantees_allowlist._grantee_prefix_set(str(p)),
])
def test_readonly_open_of_a_missing_db_creates_no_file(opener, tmp_path: Path) -> None:
    missing = tmp_path / "argus.db"
    with pytest.raises(sqlite3.OperationalError):
        opener(missing)
    assert not missing.exists()
