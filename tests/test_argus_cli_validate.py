"""Tests for `argus_cli.py validate` (PROJECT_BIBLE.md section 7.4).

Every check is pinned by a fixture holding one bad row: with the check
removed, that row would pass and the test would fail. Fixtures are tiny
synthetic exports written to tmp_path, so the tests run offline and never
depend on the shipped corpus.
"""

from __future__ import annotations

import argparse
import csv
import io
import sqlite3
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

import argus_cli

COLUMNS = [
    "argus_record_id", "id", "identifier", "identifier_type",
    "device_category", "manufacturer", "model", "confidence", "source_type",
    "source_url", "source_excerpt", "geographic_scope", "description",
    "first_seen", "last_verified", "notes",
]


def _row(**over) -> dict:
    base = {
        "argus_record_id": "0123456789abcdef",
        "id": "1",
        "identifier": "e4:aa:ea:80:a1:9b",
        "identifier_type": "mac",
        "device_category": "alpr",
        "manufacturer": "Example Vendor",
        "model": "",
        "confidence": "70",
        "source_type": "crowdsourced",
        "source_url": "https://example.org/doc",
        "source_excerpt": "",
        "geographic_scope": "US",
        "description": "Example Vendor alpr",
        "first_seen": "2026-01-01",
        "last_verified": "",
        "notes": "{}",
    }
    base.update(over)
    return base


def _write_export(exports_dir: Path, rows: list[dict]) -> None:
    exports_dir.mkdir(parents=True, exist_ok=True)
    with (exports_dir / "argus_export.csv").open("w", newline="",
                                                 encoding="utf-8") as fh:
        fh.write(f"# meta: schema_version=35, exported_at=x, "
                 f"record_count={len(rows)}, confidence_threshold=0\n")
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _validate(tmp_path: Path, rows: list[dict], *extra: str):
    exports = tmp_path / "exports"
    _write_export(exports, rows)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = argus_cli.main(["--source", "exports", "--exports-dir",
                             str(exports), "validate", *extra])
    return rc, out.getvalue(), err.getvalue()


def _failing_lines(out: str) -> list[str]:
    return [ln.strip() for ln in out.splitlines()
            if ln.strip().startswith("id=")]


# ─── clean run, exit codes ────────────────────────────────────────────────


def test_clean_export_exits_zero_and_prints_counts(tmp_path: Path) -> None:
    rc, out, _ = _validate(tmp_path, [_row()])
    assert rc == 0, out
    assert "Rows checked: 1" in out
    for check in ("required_fields", "format", "known_fake", "confidence"):
        assert f"{check}:" in out, out
    assert _failing_lines(out) == []


def test_validate_is_no_longer_a_stub(tmp_path: Path) -> None:
    rc, out, err = _validate(tmp_path, [_row()])
    assert "not implemented" not in out + err
    assert rc == 0


def test_missing_export_exits_two(tmp_path: Path) -> None:
    err = io.StringIO()
    with redirect_stderr(err), redirect_stdout(io.StringIO()):
        rc = argus_cli.main(["--source", "exports", "--exports-dir",
                             str(tmp_path / "nope"), "validate"])
    assert rc == 2
    assert "argus_export.csv" in err.getvalue()


def test_missing_named_db_exits_two(tmp_path: Path) -> None:
    err = io.StringIO()
    with redirect_stderr(err), redirect_stdout(io.StringIO()):
        rc = argus_cli.main(["--db-path", str(tmp_path / "none.db"),
                             "validate"])
    assert rc == 2
    assert "database not found" in err.getvalue()


def test_export_missing_a_required_column_exits_two(tmp_path: Path) -> None:
    exports = tmp_path / "exports"
    exports.mkdir()
    (exports / "argus_export.csv").write_text(
        "id,identifier\n1,aa:bb:cc\n", encoding="utf-8")
    err = io.StringIO()
    with redirect_stderr(err), redirect_stdout(io.StringIO()):
        rc = argus_cli.main(["--source", "exports", "--exports-dir",
                             str(exports), "validate"])
    assert rc == 2
    assert "identifier_type" in err.getvalue()


# ─── required fields ──────────────────────────────────────────────────────


@pytest.mark.parametrize("field", ["identifier", "identifier_type",
                                   "device_category", "source_url",
                                   "source_type"])
def test_blank_required_field_fails(tmp_path: Path, field: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="7", **{field: "  "})])
    assert rc == 1, out
    assert any(ln.startswith("id=7 required_fields") and field in ln
               for ln in _failing_lines(out)), out


def test_blank_optional_field_passes(tmp_path: Path) -> None:
    rc, out, _ = _validate(tmp_path, [_row(manufacturer="", model="",
                                           first_seen="")])
    assert rc == 0, out


# ─── identifier format ────────────────────────────────────────────────────


@pytest.mark.parametrize("itype,bad", [
    ("mac", "e4:aa:ea:80:a1"),            # 5 octets
    ("mac", "E4:AA:EA:80:A1:9B"),         # not lowercased (METHODOLOGY 6.1)
    ("mac", "e4-aa-ea-80-a1-9b"),         # not colon separated
    ("bssid", "e4:aa:ea:80:a1:zz"),
    ("oui", "e4:aa:ea:80"),
    ("oui", "E4:AA:EA"),
    ("mac_range", "70:b3:d5:7c:b"),       # no /N mask (METHODOLOGY 6.1)
    ("ble_manufacturer_id", "0x4C"),      # 2-byte value is 4 hex digits
    ("ble_company_id", "004C"),
    ("ble_uuid", "0000FD5A-0000-1000-8000-00805F9B34FB"),  # not lowercased
    ("ble_service_uuid", "{0000fd5a-0000-1000-8000-00805f9b34fb}"),
    ("ble_service", "fd5a"),
    ("ble_characteristic", "0000fd5a00001000800000805f9b34fb"),
    ("firmware_sha256_hash", "abc123"),
    ("icao_24bit_address", "ABF68"),
    ("imei_tac", "3530910"),
])
def test_bad_format_fails(tmp_path: Path, itype: str, bad: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="9", identifier=bad,
                                           identifier_type=itype)])
    assert rc == 1, out
    assert any(ln.startswith("id=9 format") for ln in _failing_lines(out)), out


@pytest.mark.parametrize("itype,good", [
    ("mac", "e4:aa:ea:80:a1:9b"),
    ("bssid", "e4:aa:ea:80:a1:9c"),
    ("oui", "e4:aa:ea"),
    ("mac_range", "70:b3:d5:7c:b/36"),
    ("mac_range", "10:63:a3:1/28"),
    ("mac_range", "aa:bb:c1:00:00:00/24"),
    ("ble_manufacturer_id", "0x09C8"),
    ("ble_manufacturer_id", "0x004c"),
    ("ble_company_id", "0x004C"),
    ("ble_uuid", "0000fd5a-0000-1000-8000-00805f9b34fb"),
    ("firmware_sha256_hash", ("8bcdd2fd8042ba91af2e94db044f301a"
                              "293936980821a23564a85dfae41a7b12")),
    ("icao_24bit_address", "ABF68A"),
    ("imei_tac", "35309108"),
])
def test_good_format_passes(tmp_path: Path, itype: str, good: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(identifier=good,
                                           identifier_type=itype)])
    assert rc == 0, out


def test_type_without_format_is_counted_as_not_checked(tmp_path: Path) -> None:
    rows = [_row(id="1", identifier="anything at all",
                 identifier_type="network_endpoint"),
            _row(id="2", identifier="x", identifier_type="drone_id_prefix"),
            _row(id="3", identifier="y", identifier_type="drone_id_prefix")]
    rc, out, _ = _validate(tmp_path, rows)
    assert rc == 0, out
    assert "not checked: 3" in out, out
    assert "drone_id_prefix: 2" in out, out
    assert "network_endpoint: 1" in out, out


# ─── known-fake list (PROJECT_BIBLE 7.3) ──────────────────────────────────


@pytest.mark.parametrize("itype,fake", [
    ("mac", "00:00:5e:00:53:00"),
    ("mac", "00:00:5e:00:53:ff"),
    ("mac", "aa:bb:cc:dd:ee:ff"),
    ("mac", "00:11:22:33:44:55"),
    ("mac", "12:34:56:78:9a:bc"),
    ("mac", "de:ad:be:ef:01:23"),
    ("mac", "ca:fe:ba:be:99:00"),
    ("bssid", "ba:db:00:b5:10:20"),
    ("mac", "00:00:00:00:00:00"),
    ("mac", "ff:ff:ff:ff:ff:ff"),
    ("mac", "11:11:11:11:11:11"),
    ("mac", "01:02:03:04:05:06"),
    ("oui", "aa:bb:cc"),
    ("oui", "00:11:22"),
    ("oui", "12:34:56"),
    ("oui", "de:ad:be"),
    ("oui", "ca:fe:ba"),
    ("oui", "ba:db:00"),
    ("oui", "00:00:00"),
    ("oui", "ff:ff:ff"),
    ("oui", "77:77:77"),
    ("oui", "0a:0b:0c"),
])
def test_known_fake_fails(tmp_path: Path, itype: str, fake: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="5", identifier=fake,
                                           identifier_type=itype)])
    assert rc == 1, out
    assert any(ln.startswith("id=5 known_fake")
               for ln in _failing_lines(out)), out


def test_known_fake_is_case_insensitive(tmp_path: Path) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="5",
                                           identifier="DE:AD:BE:EF:00:01")])
    assert rc == 1, out
    assert any(ln.startswith("id=5 known_fake")
               for ln in _failing_lines(out)), out


@pytest.mark.parametrize("ident", ["02:00:5e:10:00:00:00:01",
                                   "02:00:5e:10:00:00:00:ff"])
def test_rfc7042_ipv6_documentation_range_is_fake(tmp_path: Path,
                                                  ident: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="6", identifier=ident)])
    assert rc == 1, out
    assert any(ln.startswith("id=6 known_fake")
               for ln in _failing_lines(out)), out


@pytest.mark.parametrize("ident", ["00:00:5e:00:54:00", "01:02:03:04:05:07",
                                   "de:ad:bf:ef:00:01"])
def test_near_miss_is_not_fake(tmp_path: Path, ident: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(identifier=ident)])
    assert rc == 0, out


# ─── confidence (METHODOLOGY 5) ───────────────────────────────────────────


@pytest.mark.parametrize("conf", ["100", "-1", "abc", "85.5"])
def test_confidence_off_scale_fails(tmp_path: Path, conf: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="3", confidence=conf,
                                           source_type="official")])
    assert rc == 1, out
    assert any(ln.startswith("id=3 confidence") and "scale" in ln
               for ln in _failing_lines(out)), out


@pytest.mark.parametrize("stype,conf", [
    ("crowdsourced", "76"), ("crowdsourced", "49"),
    ("inferred", "71"), ("inferred", "29"),
    ("academic", "91"), ("regulatory", "79"),
    ("judicial_filing", "96"), ("manufacturer_doc", "74"),
    ("manufacturer_app", "0"), ("procurement", "86"),
    ("foia", "64"), ("official", "85"),
    ("primary_registry", "69"), ("primary_registry", "86"),
    ("primary_registry", "97"),
])
def test_confidence_outside_band_fails(tmp_path: Path, stype: str,
                                       conf: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="4", source_type=stype,
                                           confidence=conf)])
    assert rc == 1, out
    assert any(ln.startswith("id=4 confidence") and stype in ln
               for ln in _failing_lines(out)), out


@pytest.mark.parametrize("stype,conf", [
    ("crowdsourced", "50"), ("crowdsourced", "75"),
    ("inferred", "30"), ("academic", "90"), ("official", "99"),
    ("manufacturer_app", "60"), ("manufacturer_app", "95"),
    ("primary_registry", "85"), ("disclosure_filing", "80"),
    ("procurement_disclosure", "95"),
])
def test_confidence_inside_band_passes(tmp_path: Path, stype: str,
                                       conf: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(source_type=stype,
                                           confidence=conf)])
    assert rc == 0, out


def test_unknown_source_type_fails_confidence(tmp_path: Path) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="8", source_type="blog")])
    assert rc == 1, out
    assert any(ln.startswith("id=8 confidence") and "blog" in ln
               for ln in _failing_lines(out)), out


def test_blank_confidence_is_unscored_not_failed(tmp_path: Path) -> None:
    """DATA_DICTIONARY 4.1: blank means UNSCORED, a documented state."""
    rc, out, _ = _validate(tmp_path, [_row(confidence="")])
    assert rc == 0, out
    assert "unscored (blank, documented, not failed): 1" in out, out


def test_primary_registry_above_85_needs_corroboration_marker(
        tmp_path: Path) -> None:
    ok = _row(id="1", source_type="primary_registry", confidence="95",
              notes='{"cross_source_corroboration": [{"src": "x"}]}')
    bad = _row(id="2", source_type="primary_registry", confidence="95",
               notes="{}")
    rc, out, _ = _validate(tmp_path, [ok, bad])
    assert rc == 1, out
    lines = _failing_lines(out)
    assert not any(ln.startswith("id=1 ") for ln in lines), out
    assert any(ln.startswith("id=2 confidence") for ln in lines), out


def test_corroborated_primary_registry_still_capped_at_95(
        tmp_path: Path) -> None:
    rc, out, _ = _validate(tmp_path, [_row(
        id="2", source_type="primary_registry", confidence="96",
        notes='{"cross_source_corroboration": [1]}')])
    assert rc == 1, out


def test_laa_bit_cap_exception_below_floor(tmp_path: Path) -> None:
    """PROJECT_BIBLE 7.3: an LAA MAC without attestation is capped at 40
    and noted `lab_bit_set`; that row may sit below its band floor."""
    noted = _row(id="1", identifier="02:1a:2b:3c:4d:5e",
                 source_type="academic", confidence="40",
                 notes="lab_bit_set: likely synthetic/randomized")
    unnoted = _row(id="2", identifier="02:1a:2b:3c:4d:5f",
                   source_type="academic", confidence="40")
    over_cap = _row(id="3", identifier="02:1a:2b:3c:4d:60",
                    source_type="academic", confidence="41",
                    notes="lab_bit_set: likely synthetic/randomized")
    rc, out, _ = _validate(tmp_path, [noted, unnoted, over_cap])
    assert rc == 1, out
    lines = _failing_lines(out)
    assert not any(ln.startswith("id=1 ") for ln in lines), out
    assert any(ln.startswith("id=2 confidence") for ln in lines), out
    assert any(ln.startswith("id=3 confidence") for ln in lines), out
    assert "lab_bit_set cap: 1" in out, out


# ─── listing ──────────────────────────────────────────────────────────────


def test_every_failure_is_listed_by_default(tmp_path: Path) -> None:
    rows = [_row(id=str(i), confidence="1") for i in range(1, 31)]
    rc, out, _ = _validate(tmp_path, rows)
    assert rc == 1
    assert len(_failing_lines(out)) == 30, out
    assert "not shown" not in out


def test_limit_reports_how_many_were_left_out(tmp_path: Path) -> None:
    rows = [_row(id=str(i), confidence="1") for i in range(1, 31)]
    rc, out, _ = _validate(tmp_path, rows, "--limit", "10")
    assert rc == 1
    assert len(_failing_lines(out)) == 10, out
    assert "20 more failing row(s) not shown" in out, out


def test_failures_listed_in_id_order(tmp_path: Path) -> None:
    rows = [_row(id="10", confidence="1"), _row(id="9", confidence="1")]
    _, out, _ = _validate(tmp_path, rows)
    assert [ln.split()[0] for ln in _failing_lines(out)] == ["id=9", "id=10"]


def test_row_with_two_failures_lists_both_reasons(tmp_path: Path) -> None:
    rc, out, _ = _validate(tmp_path, [_row(id="4", identifier="aa:bb:cc:dd:ee:ff",
                                           confidence="1")])
    assert rc == 1, out
    lines = _failing_lines(out)
    assert any(ln.startswith("id=4 known_fake") for ln in lines), out
    assert any(ln.startswith("id=4 confidence") for ln in lines), out
    assert "Failing rows: 1" in out, out


# ─── database source ──────────────────────────────────────────────────────


def _make_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE identifiers (id INTEGER PRIMARY KEY, identifier TEXT,
          identifier_type TEXT, device_category TEXT, manufacturer TEXT,
          model TEXT, confidence INTEGER, source_url TEXT, source_type TEXT,
          source_excerpt TEXT, geographic_scope TEXT, first_seen TEXT,
          last_verified TEXT, notes TEXT, superseded_by INTEGER);
        INSERT INTO identifiers VALUES
          (1, 'e4:aa:ea:80:a1:9b', 'mac', 'alpr', 'V', NULL, 70,
           'https://e.org', 'crowdsourced', NULL, 'US', NULL, NULL, '{}', NULL),
          (2, 'aa:bb:cc:dd:ee:ff', 'mac', 'alpr', 'V', NULL, 70,
           'https://e.org', 'crowdsourced', NULL, 'US', NULL, NULL, '{}', NULL),
          (3, 'de:ad:be:ef:00:00', 'mac', 'alpr', 'V', NULL, 70,
           'https://e.org', 'crowdsourced', NULL, 'US', NULL, NULL, '{}', 1),
          (4, 'e4:aa:ea:80:a1:9c', 'mac', 'alpr', 'V', NULL, NULL,
           'https://e.org', 'crowdsourced', NULL, 'US', NULL, NULL, '{}', NULL);
    """)
    conn.close()


def test_db_source_validates_active_rows_only(tmp_path: Path) -> None:
    db = tmp_path / "argus.db"
    _make_db(db)
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        rc = argus_cli.main(["--db-path", str(db), "validate"])
    text = out.getvalue()
    assert rc == 1, text
    assert "Rows checked: 3" in text, text
    lines = _failing_lines(text)
    assert any(ln.startswith("id=2 known_fake") for ln in lines), text
    assert not any(ln.startswith("id=3 ") for ln in lines), text
    assert "unscored (blank, documented, not failed): 1" in text, text


def test_auto_source_falls_back_to_exports(tmp_path: Path) -> None:
    exports = tmp_path / "exports"
    _write_export(exports, [_row()])
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = argus_cli.cmd_validate(argparse.Namespace(
            source="auto", db_path=tmp_path / "absent.db",
            db_path_explicit=False, exports_dir=exports, limit=None))
    assert rc == 0, out.getvalue()
    assert "reading shipped exports/" in err.getvalue()


# ─── METHODOLOGY 11.2: CP29 per-type ladder for hostname types ────────────


@pytest.mark.parametrize("itype,conf", [
    ("vendor_controlled_hostname", "75"),
    ("vendor_controlled_hostname", "90"),
    ("vendor_controlled_hostname", "99"),
    ("vendor_cloud_endpoint_url", "97"),
    ("vendor_controlled_hostname_deprecated", "87"),
])
def test_cp29_ladder_overrides_source_band(tmp_path: Path, itype: str,
                                           conf: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(
        identifier="api.example.com", identifier_type=itype,
        source_type="primary_registry", confidence=conf)])
    assert rc == 0, out
    assert "CP29 hostname ladder (METHODOLOGY 11.2): 1" in out, out


@pytest.mark.parametrize("itype,conf", [
    ("vendor_controlled_hostname", "74"),
    ("vendor_controlled_hostname", "0"),
    ("vendor_cloud_endpoint_url", "98"),
    ("vendor_cloud_endpoint_url", "79"),
    ("vendor_controlled_hostname_deprecated", "88"),
])
def test_cp29_ladder_bounds_fail(tmp_path: Path, itype: str,
                                 conf: str) -> None:
    rc, out, _ = _validate(tmp_path, [_row(
        id="12", identifier="api.example.com", identifier_type=itype,
        source_type="manufacturer_app", confidence=conf)])
    assert rc == 1, out
    assert any(ln.startswith("id=12 confidence") and itype in ln
               for ln in _failing_lines(out)), out
