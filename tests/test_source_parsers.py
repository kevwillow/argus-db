"""Offline tests for three Phase 2 source parsers.

Covers db/sources/ieee_oui.py, db/sources/wireshark_manuf.py and
db/sources/eff_atlas.py. Expected values come from each module's docstring
(the documented input format and worked examples), not from whatever the
code returns today. No network access: every ingest() call below reuses a
pre-populated raw_subdir, which is the documented no-fetch path.

All people, phone numbers and places in the Atlas fixtures are invented.
"""
from __future__ import annotations

import csv
import io
import sqlite3
from pathlib import Path

import pytest

from db.sources import eff_atlas, ieee_oui, wireshark_manuf

REPO = Path(__file__).resolve().parents[1]
SCHEMA = REPO / "db" / "schema.sql"

BOM = b"\xef\xbb\xbf"


def _fresh_db(tmp_path: Path) -> Path:
    db = tmp_path / "argus_test.db"
    con = sqlite3.connect(db)
    try:
        con.executescript(SCHEMA.read_text(encoding="utf-8"))
        con.commit()
    finally:
        con.close()
    return db


def _rows(db: Path, sql: str) -> list[tuple]:
    con = sqlite3.connect(db)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def _count(db: Path, table: str) -> int:
    return _rows(db, f"SELECT COUNT(*) FROM {table}")[0][0]


# --- IEEE OUI ---

IEEE_HEADER = "Registry,Assignment,Organization Name,Organization Address\n"


def _ieee(*lines: str, header: str = IEEE_HEADER) -> bytes:
    return (header + "".join(line + "\n" for line in lines)).encode("utf-8")


class TestNormalizeAssignment:
    # Worked examples from the module docstring.
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("286FB9", "28:6f:b9"),
            ("C85CE27", "c8:5c:e2:7"),
            ("8C1F64AFA", "8c:1f:64:af:a"),
        ],
    )
    def test_docstring_examples(self, raw: str, expected: str) -> None:
        assert ieee_oui.normalize_assignment(raw) == expected

    def test_leading_zeros_preserved(self) -> None:
        assert ieee_oui.normalize_assignment("000001") == "00:00:01"

    def test_surrounding_whitespace_ignored(self) -> None:
        assert ieee_oui.normalize_assignment("  286fb9 \t") == "28:6f:b9"

    @pytest.mark.parametrize("raw", ["28-6F-B9", "28:6F:B9", "28.6F.B9", "28 6F B9"])
    def test_separators_dropped(self, raw: str) -> None:
        assert ieee_oui.normalize_assignment(raw) == "28:6f:b9"

    @pytest.mark.parametrize("raw", ["", "   ", "--", "::"])
    def test_empty_gives_empty(self, raw: str) -> None:
        assert ieee_oui.normalize_assignment(raw) == ""

    @pytest.mark.parametrize("raw", ["28G6B9", "ZZ6FB9", "286FBX", "NOTHEX"])
    def test_non_hex_digit_is_rejected_not_silently_dropped(self, raw: str) -> None:
        # Only separators may be dropped. Dropping a letter outside 0-9a-f
        # shifts the remaining digits and names a different assignment.
        assert ieee_oui.normalize_assignment(raw) == ""


class TestParseCsv:
    def test_normal_rows_all_three_blocks(self) -> None:
        rows = list(ieee_oui.parse_csv(
            _ieee('MA-L,286FB9,Example Radio Works,"1 Test Way, Springfield US"'),
            "ma_l",
        ))
        assert len(rows) == 1
        r = rows[0]
        assert r.registry_block == "ma_l"
        assert r.raw_assignment == "286FB9"
        assert r.normalized_identifier == "28:6f:b9"
        assert r.organization_name == "Example Radio Works"
        assert r.organization_address == "1 Test Way, Springfield US"

        mam = list(ieee_oui.parse_csv(_ieee("MA-M,C85CE27,Sample Corp,Addr"), "ma_m"))
        assert [m.normalized_identifier for m in mam] == ["c8:5c:e2:7"]
        mas = list(ieee_oui.parse_csv(_ieee("MA-S,8C1F64AFA,Sample Corp,Addr"), "ma_s"))
        assert [m.normalized_identifier for m in mas] == ["8c:1f:64:af:a"]

    def test_quoted_comma_and_quote_in_name(self) -> None:
        rows = list(ieee_oui.parse_csv(
            _ieee('MA-L,286FB9,"Widgets, Inc. ""Test""",Somewhere'), "ma_l"
        ))
        assert rows[0].organization_name == 'Widgets, Inc. "Test"'
        assert rows[0].organization_address == "Somewhere"
        # The excerpt is a re-quoted CSV row that round-trips to the fields.
        assert next(csv.reader(io.StringIO(rows[0].raw_row))) == [
            "MA-L", "286FB9", 'Widgets, Inc. "Test"', "Somewhere"
        ]

    def test_empty_address_allowed(self) -> None:
        rows = list(ieee_oui.parse_csv(_ieee("MA-L,286FB9,Sample Corp,"), "ma_l"))
        assert rows[0].organization_address == ""

    def test_blank_and_short_rows_skipped(self) -> None:
        rows = list(ieee_oui.parse_csv(
            _ieee("", "MA-L,286FB9", "MA-L,286FB9,OnlyName", ",,,",
                  "MA-L,000001,Kept Corp,Addr"),
            "ma_l",
        ))
        assert [r.normalized_identifier for r in rows] == ["00:00:01"]

    @pytest.mark.parametrize(
        "block, assignment",
        [
            ("ma_l", "286FB"),        # 5 hex digits, MA-L is 24 bits (6)
            ("ma_l", "286FB9A"),      # 7 hex digits
            ("ma_m", "C85CE2"),       # 6 hex digits, MA-M is 28 bits (7)
            ("ma_m", "C85CE27A"),     # 8 hex digits
            ("ma_s", "8C1F64AF"),     # 8 hex digits, MA-S is 36 bits (9)
            ("ma_s", "8C1F64AFA0"),   # 10 hex digits
        ],
    )
    def test_wrong_length_for_block_skipped(self, block: str, assignment: str) -> None:
        tag = block.upper().replace("_", "-")
        rows = list(ieee_oui.parse_csv(_ieee(f"{tag},{assignment},Bad Corp,Addr"), block))
        assert rows == []

    def test_non_hex_assignment_skipped(self) -> None:
        rows = list(ieee_oui.parse_csv(
            _ieee("MA-L,28G6B9A,Bad Corp,Addr", "MA-L,286FB9,Good Corp,Addr"), "ma_l"
        ))
        assert [r.organization_name for r in rows] == ["Good Corp"]

    def test_windows_line_endings(self) -> None:
        body = _ieee("MA-L,286FB9,Sample Corp,Addr", "MA-L,000001,Other Corp,Addr")
        body = body.replace(b"\n", b"\r\n")
        rows = list(ieee_oui.parse_csv(body, "ma_l"))
        assert [(r.normalized_identifier, r.organization_address) for r in rows] == [
            ("28:6f:b9", "Addr"), ("00:00:01", "Addr")
        ]

    def test_byte_order_mark(self) -> None:
        rows = list(ieee_oui.parse_csv(BOM + _ieee("MA-L,286FB9,Sample Corp,Addr"), "ma_l"))
        assert [r.normalized_identifier for r in rows] == ["28:6f:b9"]

    def test_non_utf8_bytes_do_not_abort(self) -> None:
        body = b"Registry,Assignment,Organization Name,Organization Address\n" \
               b"MA-L,286FB9,Caf\xe9 Radio,Addr\nMA-L,000001,Next Corp,Addr\n"
        rows = list(ieee_oui.parse_csv(body, "ma_l"))
        assert [r.normalized_identifier for r in rows] == ["28:6f:b9", "00:00:01"]
        assert rows[0].organization_name == "Caf\ufffd Radio"


def _ieee_raw_dir(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "raw_ieee"
    sub = "20260101T000000Z"
    d = root / sub
    d.mkdir(parents=True)
    (d / "ma_l.csv").write_bytes(_ieee(
        "MA-L,286FB9,Example Radio Works,\"1 Test Way, Springfield US\"",
        "MA-L,000001,Sample Corp,",
    ))
    (d / "ma_m.csv").write_bytes(_ieee("MA-M,C85CE27,Sample Corp,Addr"))
    (d / "ma_s.csv").write_bytes(_ieee("MA-S,8C1F64AFA,Sample Corp,Addr"))
    (d / "ma_l.txt").write_bytes(b"audit copy, not parsed\n")
    return root, sub


_RAW_OBS_COLS = (
    "SELECT s.url, o.source_url, o.candidate_identifier, o.candidate_type, "
    "o.candidate_manufacturer, o.source_excerpt, o.notes "
    "FROM raw_observations o JOIN sources s ON s.id = o.source_id ORDER BY 1, 3"
)


def test_ieee_ingest_twice_adds_nothing(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    root, sub = _ieee_raw_dir(tmp_path)

    first = ieee_oui.ingest(db_path=db, raw_root=root, agent_id="test", raw_subdir=sub)
    assert first.total_rows == 4
    sources_1 = _count(db, "sources")
    obs_1 = _rows(db, _RAW_OBS_COLS)
    assert sources_1 == 3
    assert len(obs_1) == 4
    assert {o[2] for o in obs_1} == {
        "28:6f:b9", "00:00:01", "c8:5c:e2:7", "8c:1f:64:af:a"
    }

    second = ieee_oui.ingest(db_path=db, raw_root=root, agent_id="test", raw_subdir=sub)
    assert second.total_rows == 4
    assert _count(db, "sources") == sources_1
    assert _rows(db, _RAW_OBS_COLS) == obs_1


# --- Wireshark manuf ---


class TestNormalizeAddress:
    # Worked examples from the module docstring.
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("00:00:01", ("00:00:01", "oui")),
            ("00:55:DA:00/28", ("00:55:da:0", "mac_range")),
            ("00:1B:C5:00:00/36", ("00:1b:c5:00:0", "mac_range")),
        ],
    )
    def test_docstring_examples(self, raw: str, expected: tuple[str, str]) -> None:
        assert wireshark_manuf.normalize_address(raw) == expected

    def test_whitespace_around_address_and_mask(self) -> None:
        assert wireshark_manuf.normalize_address("  00:55:DA:00/ 28 ") == (
            "00:55:da:0", "mac_range"
        )

    def test_dash_separators(self) -> None:
        assert wireshark_manuf.normalize_address("00-00-01") == ("00:00:01", "oui")

    def test_full_byte_tail_truncated_to_mask(self) -> None:
        # Documented: truncate to ceil(N/4) hex chars.
        assert wireshark_manuf.normalize_address("00:1B:C5:00:00:00/36") == (
            "00:1b:c5:00:0", "mac_range"
        )
        assert wireshark_manuf.normalize_address("00:55:DA:00:00:00/28") == (
            "00:55:da:0", "mac_range"
        )

    @pytest.mark.parametrize("raw", ["00:00", "00:00:0", "00:55:DA/28", "00:1B:C5:00/36"])
    def test_too_short_raises(self, raw: str) -> None:
        with pytest.raises(ValueError):
            wireshark_manuf.normalize_address(raw)

    @pytest.mark.parametrize("raw", ["00:00:01/16", "00:00:01:00/32", "00:00:01:00:00:00/48"])
    def test_unsupported_mask_raises(self, raw: str) -> None:
        with pytest.raises(ValueError):
            wireshark_manuf.normalize_address(raw)

    @pytest.mark.parametrize("raw", ["00:00:01/", "00:00:01/x", "00:00:01/28/36"])
    def test_non_integer_mask_raises(self, raw: str) -> None:
        with pytest.raises(ValueError):
            wireshark_manuf.normalize_address(raw)

    @pytest.mark.parametrize(
        "raw",
        [
            "00:00:0G",            # too few hex digits once G is ignored
            "0G:00:01:23",         # would otherwise shift to 00:00:12
            "00:00:01:ZZ",
            "XY:00:00:01",
            "00:55:DA:0Z:00/28",
        ],
    )
    def test_non_hex_digit_raises(self, raw: str) -> None:
        # Raises ValueError on anything outside the documented shapes.
        with pytest.raises(ValueError):
            wireshark_manuf.normalize_address(raw)


MANUF_SAMPLE = (
    "# Wireshark manuf test fixture\n"
    "#\n"
    "\n"
    "00:00:01\tSampleCo\tSample Company Ltd\n"
    "00:55:DA:00/28\tExampleR\tExample Radio, Inc.\n"
    "00:1B:C5:00:00/36\tTestDev\tTest Devices\tlab use only\n"
    "00:00:02\tShortOnly\n"
    "   # indented comment\n"
    "00:00:03\n"
    "00:00:0G\tBadAddr\tBad Address Co\n"
    "00:00:04/20\tBadMask\tBad Mask Co\n"
)


class TestParseManuf:
    def test_normal_lines(self) -> None:
        rows = list(wireshark_manuf.parse_manuf(MANUF_SAMPLE.encode("utf-8")))
        got = [
            (r.normalized_identifier, r.candidate_type, r.short_name, r.long_name, r.comment)
            for r in rows
        ]
        assert got == [
            ("00:00:01", "oui", "SampleCo", "Sample Company Ltd", ""),
            ("00:55:da:0", "mac_range", "ExampleR", "Example Radio, Inc.", ""),
            ("00:1b:c5:00:0", "mac_range", "TestDev", "Test Devices", "lab use only"),
            ("00:00:02", "oui", "ShortOnly", "", ""),
        ]
        assert rows[1].raw_address == "00:55:DA:00/28"
        assert rows[1].raw_line == "00:55:DA:00/28\tExampleR\tExample Radio, Inc."

    def test_windows_line_endings(self) -> None:
        body = MANUF_SAMPLE.replace("\n", "\r\n").encode("utf-8")
        rows = list(wireshark_manuf.parse_manuf(body))
        assert [r.normalized_identifier for r in rows] == [
            "00:00:01", "00:55:da:0", "00:1b:c5:00:0", "00:00:02"
        ]
        assert all("\r" not in r.raw_line for r in rows)
        assert rows[0].long_name == "Sample Company Ltd"

    def test_byte_order_mark_before_comment(self) -> None:
        rows = list(wireshark_manuf.parse_manuf(BOM + MANUF_SAMPLE.encode("utf-8")))
        assert len(rows) == 4

    def test_byte_order_mark_before_data(self) -> None:
        body = BOM + b"00:00:01\tSampleCo\tSample Company Ltd\n"
        rows = list(wireshark_manuf.parse_manuf(body))
        assert [r.normalized_identifier for r in rows] == ["00:00:01"]

    def test_non_utf8_bytes_do_not_abort(self) -> None:
        body = b"00:00:01\tCafe\tCaf\xe9 Radio\n00:00:02\tNext\tNext Co\n"
        rows = list(wireshark_manuf.parse_manuf(body))
        assert [r.long_name for r in rows] == ["Caf\ufffd Radio", "Next Co"]

    def test_only_comments_and_blanks(self) -> None:
        assert list(wireshark_manuf.parse_manuf(b"# a\n\n#\tb\tc\n\n")) == []


def test_wireshark_ingest_twice_adds_nothing(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    root = tmp_path / "raw_ws"
    sub = "20260101T000000Z"
    (root / sub).mkdir(parents=True)
    (root / sub / "manuf").write_bytes(MANUF_SAMPLE.encode("utf-8"))

    first = wireshark_manuf.ingest(db_path=db, raw_root=root, agent_id="test", raw_subdir=sub)
    assert first.rows_staged == 4
    assert first.by_type == {"oui": 2, "mac_range": 2}
    obs_1 = _rows(db, _RAW_OBS_COLS)
    assert len(obs_1) == 4
    assert _count(db, "sources") == 1

    second = wireshark_manuf.ingest(db_path=db, raw_root=root, agent_id="test", raw_subdir=sub)
    assert second.rows_staged == 4
    assert _count(db, "sources") == 1
    assert _rows(db, _RAW_OBS_COLS) == obs_1


# --- EFF Atlas ---


class TestRedactPii:
    def test_empty(self) -> None:
        assert eff_atlas.redact_pii("") == ("", 0)

    def test_docstring_shape_two_word_name(self) -> None:
        text, hits = eff_atlas.redact_pii(
            "Cameras were approved, according to Mayor Quillon Brask."
        )
        assert text == "Cameras were approved, according to [REDACTED-PERSON]."
        assert hits == 1
        assert "Quillon" not in text and "Brask" not in text

    def test_one_word_name(self) -> None:
        text, hits = eff_atlas.redact_pii("Sheriff Vellacott said the drones arrived.")
        assert text == "[REDACTED-PERSON] said the drones arrived."
        assert hits == 1

    @pytest.mark.parametrize("rank", eff_atlas.PII_RANK_TOKENS)
    def test_every_rank_token(self, rank: str) -> None:
        text, hits = eff_atlas.redact_pii(f"Per {rank} Orla Fenwick, the unit is active.")
        assert text == "Per [REDACTED-PERSON], the unit is active."
        assert hits == 1

    def test_multiple_people_counted(self) -> None:
        text, hits = eff_atlas.redact_pii(
            "Chief Dorian Malk and Detective Imre Quist reviewed footage; "
            "Trooper Belk agreed."
        )
        assert text == (
            "[REDACTED-PERSON] and [REDACTED-PERSON] reviewed footage; "
            "[REDACTED-PERSON] agreed."
        )
        assert hits == 3

    @pytest.mark.parametrize(
        "text",
        [
            "The department uses automated license plate readers from Flock Safety.",
            "Body-worn cameras (Axon Body 3) were deployed in 2021 across 40 patrol cars.",
            "ShotSpotter acoustic sensors cover 3.5 square miles.",
            "Real-time crime center integrates CCTV, ALPR and drone feeds.",
            "Officers use Cellebrite UFED for phone extraction.",
            "Face recognition via Clearview AI; contract value $10,000.",
            "Drone program (DJI Matrice 300 RTK) operated by the Police Department.",
        ],
    )
    def test_equipment_text_unchanged(self, text: str) -> None:
        assert eff_atlas.redact_pii(text) == (text, 0)

    def test_rank_inside_word_not_matched(self) -> None:
        # Word boundary on the rank token: these are not rank references.
        text = "Majority Report; Colt Firearms; Chiefland Police; Officers Union"
        assert eff_atlas.redact_pii(text) == (text, 0)


def _atlas_header() -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow(eff_atlas.EXPECTED_HEADER)
    return buf.getvalue()


def _atlas_row(aos: str, **over: str) -> list[str]:
    base = {
        eff_atlas.COL_AOSNUMBER: aos,
        eff_atlas.COL_NEWAOSNUMBER: "XX0000000",
        eff_atlas.COL_CITY: "Testville",
        eff_atlas.COL_COUNTY: "Sample County",
        eff_atlas.COL_STATE: "ZZ",
        eff_atlas.COL_AGENCY: "Testville Police Department",
        eff_atlas.COL_TYPE_OF_LEA: "Police",
        eff_atlas.COL_SUMMARY: "The department uses automated license plate readers.",
        eff_atlas.COL_TYPE_OF_JURIS: "Municipal",
        eff_atlas.COL_TECHNOLOGY: "Automated License Plate Readers",
        eff_atlas.COL_TECH_ABV: "ALPR",
        eff_atlas.COL_VENDOR: "Example Vendor",
        eff_atlas.COL_LINK1: "https://example.org/story",
    }
    base.update(over)
    return [base.get(col, "") for col in eff_atlas.EXPECTED_HEADER]


def _atlas_csv(*rows: list[str], header: str | None = None) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for r in rows:
        w.writerow(r)
    return ((header if header is not None else _atlas_header()) + buf.getvalue()).encode(
        "utf-8"
    )


class TestParseAtlas:
    def test_normal_row(self) -> None:
        rows = list(eff_atlas.parse_atlas(_atlas_csv(_atlas_row("AOS000001"))))
        assert len(rows) == 1
        r = rows[0]
        assert r.aos_number == "AOS000001"
        assert r.city == "Testville"
        assert r.state == "ZZ"
        assert r.technology == "Automated License Plate Readers"
        assert r.vendor == "Example Vendor"
        assert r.link1 == "https://example.org/story"
        assert r.summary_redacted == "The department uses automated license plate readers."
        assert r.redaction_hits == 0
        assert r.other_links == ""

    def test_summary_is_redacted_on_row(self) -> None:
        rows = list(eff_atlas.parse_atlas(_atlas_csv(_atlas_row(
            "AOS000002",
            **{eff_atlas.COL_SUMMARY: "Drones bought, according to Mayor Quillon Brask."},
        ))))
        assert rows[0].summary_redacted == "Drones bought, according to [REDACTED-PERSON]."
        assert rows[0].redaction_hits == 1
        assert not hasattr(rows[0], "summary")

    def test_quoted_commas(self) -> None:
        rows = list(eff_atlas.parse_atlas(_atlas_csv(_atlas_row(
            "AOS000003",
            **{
                eff_atlas.COL_AGENCY: "Testville Police Department, Patrol Division",
                eff_atlas.COL_VENDOR: "Example Vendor, Inc.",
                eff_atlas.COL_SUMMARY: 'Uses ALPR, CCTV, and "smart" cameras.',
            },
        ))))
        assert rows[0].agency == "Testville Police Department, Patrol Division"
        assert rows[0].vendor == "Example Vendor, Inc."
        assert rows[0].summary_redacted == 'Uses ALPR, CCTV, and "smart" cameras.'

    def test_blank_and_short_rows_skipped(self) -> None:
        body = _atlas_csv(_atlas_row("AOS000001"))
        body += b"\nAOS000009,short,row\n\n"
        body += _atlas_csv(_atlas_row("AOS000002"), header="")
        rows = list(eff_atlas.parse_atlas(body))
        assert [r.aos_number for r in rows] == ["AOS000001", "AOS000002"]

    def test_long_row_skipped(self) -> None:
        body = _atlas_csv(_atlas_row("AOS000001") + ["extra"], _atlas_row("AOS000002"))
        assert [r.aos_number for r in eff_atlas.parse_atlas(body)] == ["AOS000002"]

    def test_windows_line_endings(self) -> None:
        body = _atlas_csv(_atlas_row("AOS000001"), _atlas_row("AOS000002"))
        body = body.replace(b"\n", b"\r\n")
        rows = list(eff_atlas.parse_atlas(body))
        assert [r.aos_number for r in rows] == ["AOS000001", "AOS000002"]
        assert rows[0].link1 == "https://example.org/story"
        assert rows[1].other_links == ""

    def test_byte_order_mark(self) -> None:
        # A UTF-8 BOM is an encoding marker, not part of the AOSNUMBER
        # column name, so the documented header still matches.
        rows = list(eff_atlas.parse_atlas(BOM + _atlas_csv(_atlas_row("AOS000001"))))
        assert [r.aos_number for r in rows] == ["AOS000001"]

    def test_non_utf8_bytes_do_not_abort(self) -> None:
        body = _atlas_csv(_atlas_row("AOS000001", **{eff_atlas.COL_CITY: "CAFEVILLE"}))
        body = body.replace(b"CAFEVILLE", b"Caf\xe9ville")
        rows = list(eff_atlas.parse_atlas(body))
        assert rows[0].city == "Caf\ufffdville"

    def test_empty_file_raises(self) -> None:
        with pytest.raises(ValueError):
            list(eff_atlas.parse_atlas(b""))

    def test_header_divergence_raises(self) -> None:
        bad = _atlas_header().replace("Vendor", "Supplier")
        with pytest.raises(ValueError):
            list(eff_atlas.parse_atlas(_atlas_csv(_atlas_row("AOS000001"), header=bad)))


def test_atlas_ingest_twice_adds_nothing(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    root = tmp_path / "raw_atlas"
    sub = "20260101T000000Z"
    (root / sub).mkdir(parents=True)
    (root / sub / eff_atlas.SOURCE_FILENAME).write_bytes(_atlas_csv(
        _atlas_row("AOS000001"),
        _atlas_row("AOS000002", **{
            eff_atlas.COL_SUMMARY: "Approved, according to Mayor Quillon Brask.",
        }),
    ))
    cols = (
        "SELECT source_row_key, agency_name, city, state, technology_category, "
        "vendor_raw, citation_url, source_excerpt, notes, license "
        "FROM deployment_observations ORDER BY source_row_key"
    )

    first = eff_atlas.ingest(db_path=db, raw_root=root, agent_id="test", raw_subdir=sub)
    assert first.rows_staged == 2
    assert first.redaction_hits_total == 1
    obs_1 = _rows(db, cols)
    assert len(obs_1) == 2
    assert all("Quillon" not in str(v) and "Brask" not in str(v) for row in obs_1 for v in row)
    assert _count(db, "sources") == 1

    second = eff_atlas.ingest(db_path=db, raw_root=root, agent_id="test", raw_subdir=sub)
    assert second.rows_staged == 2
    assert _count(db, "sources") == 1
    assert _rows(db, cols) == obs_1
