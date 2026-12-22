"""Argus operational CLI (Phase 1 surface).

Subcommands per PROJECT_BIBLE.md §6 Phase 1 step 2:

  status              Print row counts per table, schema version, and current
                      project phase pulled from PROJECT_STATE.md.
  query <identifier>  Look up a normalized identifier in the `identifiers`
                      table. Tries exact match first, then OUI-prefix match.
  export              Stub — full implementation lands in Phase 5 (§7.5).
  validate            Offline, read-only checks per PROJECT_BIBLE.md §7.4:
                      identifier format, known-fake list, confidence band,
                      required fields. Exit 0 clean, 1 rows fail, 2 could
                      not run. Same --source rules as status and query.

Data source resolution (`--source`, default `auto`):

  auto      Probe the DEFAULT db/argus.db; when it is absent, fall back to
            the tracked exports/ directory and say so on stderr. A fresh
            public clone has no db/argus.db (it is gitignored), so `auto` is
            what makes `status` and `query` work out of the box.

            The fallback covers the DEFAULT PROBE ONLY. Naming a path with
            `--db-path` is an explicit demand for THAT database: a missing
            one hard-fails with the same "database not found" message the
            CLI gave before the fallback existed. Serving export data to
            someone who asked for a specific DB is the worst degradation
            available — the answer looks authoritative and came from
            somewhere else entirely.
  db        Require the canonical DB. Hard-fails if absent — existing
            DB-backed workflows keep their strict behaviour and never
            silently degrade.
  exports   Read exports/ even when the canonical DB is present.

Option abbreviation is DISABLED (`allow_abbrev=False`). The accepted option
surface is exactly what `--help` lists, so adding an option can never change
the meaning of an existing invocation. See build_parser() for the cost.

The exports fallback is strictly narrower than the DB: exports/ carries the
emitted identifier rows only, so per-table counts, the superseded tail, the
migration name and the extraction-run log are reported as
"unavailable (requires canonical DB)" rather than guessed at.

Usage:
    python3 argus_cli.py status
    python3 argus_cli.py query aa:bb:cc:dd:ee:ff
    python3 argus_cli.py --source exports status
    python3 argus_cli.py --source db status
    python3 argus_cli.py export
    python3 argus_cli.py validate
    python3 argus_cli.py validate --limit 50
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import re
import sqlite3
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_DB_PATH = REPO_ROOT / "db" / "argus.db"
DEFAULT_STATE_PATH = REPO_ROOT / "PROJECT_STATE.md"
DEFAULT_EXPORTS_DIR = REPO_ROOT / "exports"

SOURCE_CHOICES = ("auto", "db", "exports")

# The identifier feed the exports fallback reads. Line 1 is a `# meta:`
# comment, NOT the CSV header — see _csv_rows().
EXPORT_CSV_NAME = "argus_export.csv"
CSV_META_PREFIX = "# meta: "

# JSON feeds surfaced by `status` in exports mode. Every one is a top-level
# object of shape {"_meta": {...}, "entries": [...]} — never a bare list.
EXPORT_JSON_NAMES = (
    "argus_export.json",
    "argus_export_high_confidence.json",
    "argus_export_behavioral_signatures.json",
)

# Printed instead of a count the exports feed genuinely cannot see. A false
# zero reads as "measured and empty", which is worse than an honest gap.
UNAVAILABLE = "unavailable (requires canonical DB)"

# Tables we expect to exist after the 0001 migration. Order chosen so
# `status` output reads naturally (canonical first, then registries, then logs).
EXPECTED_TABLES = (
    "identifiers",
    "procurement_records",
    "manufacturers",
    "sources",
    "raw_observations",
    "deployment_observations",
    "extraction_runs",
    "conflicts",
    "schema_version",
)


# ─── helpers ───────────────────────────────────────────────────────────────


def _open(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        raise SystemExit(
            f"argus_cli: database not found at {db_path}. "
            "The canonical DB is not distributed; pass --source exports to "
            "read the exports/ directory instead (see docs/engineering/SETUP.md)."
        )
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _read_phase_from_state(state_path: Path) -> str:
    if not state_path.exists():
        return "(PROJECT_STATE.md not found)"
    for line in state_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\*\*Current phase:\*\*\s*(.+?)\s*$", line)
        if m:
            # Return only the phase marker (first sentence) — the trailing
            # prose in PROJECT_STATE.md historically embedded schema_version
            # and identifier counts that drifted out of sync with the live DB.
            # The empirical anchors are now derived in cmd_status via SQL.
            full = m.group(1)
            first_sentence_end = full.find(". ")
            return full[:first_sentence_end + 1] if first_sentence_end > 0 else full
    return "(phase not found in PROJECT_STATE.md)"


def _normalize_identifier(value: str) -> str:
    return value.strip().lower()


def _mac_form(needle: str) -> str | None:
    """A MAC in any common spelling as aa:bb:cc:dd:ee:ff, else None.

    Accepts colon, hyphen and dotted (Cisco) separators and the bare 12-hex
    form, so `AA-BB-CC-DD-EE-FF` and `aabbccddeeff` reach the colon form Argus
    stores (review, 2026-12-12). The caller still matches the raw needle too,
    because a 12-hex string can be a non-MAC identifier.
    """
    if re.fullmatch(r"[0-9a-f]{2}([:-][0-9a-f]{2}){5}|[0-9a-f]{12}|[0-9a-f]{4}(\.[0-9a-f]{4}){2}", needle):
        hexes = re.sub(r"[^0-9a-f]", "", needle)
        return ":".join(hexes[i:i + 2] for i in range(0, 12, 2))
    return None


# ─── exports fallback ──────────────────────────────────────────────────────
#
# A fresh public clone has exports/ (tracked) but no db/argus.db (gitignored)
# and no raw/ (gitignored). Everything below reads only tracked files.


def _resolve_source(args: argparse.Namespace) -> str:
    """Decide whether this invocation reads the DB or the shipped exports.

    Returns "db" or "exports". Never raises: the strict path is enforced
    later by _open(), which owns the canonical "database not found" message
    so its behaviour is byte-identical to the pre-fallback CLI.

    The decision has TWO inputs, not one. Whether db/argus.db exists is not
    enough — what matters first is whether the user NAMED a database:

      * `--db-path X` given   -> "user asked for X". Read X, or die saying
                                 X is missing. Never substitute exports/.
      * `--db-path` omitted   -> "default probe". Falling back is the whole
                                 point: it is what makes a fresh clone work.

    Reads `source` / `db_path_explicit` / `exports_dir` via getattr so that
    callers constructing a bare Namespace(db_path=..., state_path=...) — as
    tests/test_argus_cli_status.py does — keep working untouched. Such a
    Namespace has no `db_path_explicit`, and defaults to the probe.
    """
    requested = getattr(args, "source", "auto")
    db_path = Path(getattr(args, "db_path", DEFAULT_DB_PATH))
    db_path_named = bool(getattr(args, "db_path_explicit", False))

    if requested == "db":
        return "db"
    if requested == "exports":
        print(
            "argus_cli: --source exports: reading shipped exports/ "
            "(canonical DB not consulted).",
            file=sys.stderr,
        )
        return "exports"

    # auto
    if db_path_named:
        # An explicit --db-path is an explicit demand. Return "db" WITHOUT
        # testing existence: _open() then raises the canonical
        # "argus_cli: database not found at <path>" and the process exits 1,
        # exactly as at 9b32212. Testing existence here is the regression
        # this branch repairs — it turned a demand into a suggestion.
        return "db"
    if db_path.exists():
        return "db"
    print(
        "argus_cli: canonical DB not found, reading shipped exports/ instead "
        "(see docs/engineering/SETUP.md).",
        file=sys.stderr,
    )
    print(
        f"argus_cli: (looked for {db_path}; pass --source db to require it, "
        "--source exports to silence this.)",
        file=sys.stderr,
    )
    return "exports"


def _exports_dir(args: argparse.Namespace) -> Path:
    return Path(getattr(args, "exports_dir", DEFAULT_EXPORTS_DIR))


def _require_export_csv(exports_dir: Path) -> Path:
    csv_path = exports_dir / EXPORT_CSV_NAME
    if not csv_path.exists():
        raise SystemExit(
            f"argus_cli: no canonical DB and no export feed at {csv_path}. "
            "Expected the tracked exports/ directory — see "
            "docs/engineering/SETUP.md."
        )
    return csv_path


def _parse_meta_line(line: str) -> dict[str, str]:
    """Parse the CSV's leading `# meta: k=v, k=v` comment into a dict.

    Returns {} for any line that is not a meta comment, which is the signal
    to treat line 1 as the header instead.
    """
    if not line.startswith(CSV_META_PREFIX):
        return {}
    out: dict[str, str] = {}
    for token in line[len(CSV_META_PREFIX):].strip().split(", "):
        if "=" in token:
            key, value = token.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def _csv_meta(csv_path: Path) -> dict[str, str]:
    with csv_path.open(newline="", encoding="utf-8") as fh:
        return _parse_meta_line(fh.readline())


def _csv_rows(csv_path: Path):
    """Yield the CSV's data rows as dicts, skipping the `# meta:` line.

    The skip is mandatory: without it csv.DictReader takes the meta comment
    as the header and produces 4 bogus columns, overflowing every 16-field
    data row into restkey. Fields (source_excerpt, notes) contain embedded
    newlines, so this must go through the csv module — never read line-wise.
    """
    with csv_path.open(newline="", encoding="utf-8") as fh:
        first = fh.readline()
        if not _parse_meta_line(first):
            fh.seek(0)  # no meta comment: line 1 really is the header
        yield from csv.DictReader(fh)


def _csv_record(row: dict) -> dict:
    """Normalize a CSV row for printing: empty string -> None.

    The CSV writes SQL NULL as an empty field (174 rows have a blank
    confidence, 35,510 a blank geographic_scope). Mapping "" back to None
    makes the exports path print `manufacturer=None` exactly as the DB path
    does, instead of a bare trailing `manufacturer=`.
    """
    return {k: (v if v not in ("", None) else None) for k, v in row.items()}


def _row_sort_key(record: dict):
    """Mirror the DB path's `ORDER BY id` over a text CSV column."""
    raw = record.get("id")
    try:
        return (0, int(raw))
    except (TypeError, ValueError):
        return (1, str(raw))


def _json_export_summary(path: Path) -> dict | None:
    """Return {'count', 'meta_count', 'exported_at'} for an export feed.

    None when the file is absent or unreadable — reported as unavailable
    rather than as a zero.
    """
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    meta = doc.get("_meta")
    meta = meta if isinstance(meta, dict) else {}
    entries = doc.get("entries")
    return {
        "count": len(entries) if isinstance(entries, list) else None,
        "meta_count": meta.get("record_count"),
        "exported_at": meta.get("exported_at"),
    }


def _status_from_exports(args: argparse.Namespace) -> int:
    exports_dir = _exports_dir(args)
    state_path: Path = args.state_path
    csv_path = _require_export_csv(exports_dir)

    meta = _csv_meta(csv_path)
    csv_rows = sum(1 for _ in _csv_rows(csv_path))

    print("Argus source: shipped exports (no canonical DB consulted)")
    print(f"Exports dir: {exports_dir}")

    schema_version = meta.get("schema_version")
    if schema_version:
        print(
            f"Schema version: {schema_version} (from {EXPORT_CSV_NAME} meta "
            "line; migration name and applied_at require the canonical DB)"
        )
    else:
        print(f"Schema version: {UNAVAILABLE}")

    exported_at = meta.get("exported_at")
    print(
        f"Exported at: {exported_at} ({EXPORT_CSV_NAME})"
        if exported_at
        else f"Exported at: {UNAVAILABLE}"
    )

    # Only the emitted rows are visible here. The superseded/withdrawn tail
    # is not in the export at all, so the total is genuinely unknown.
    print(f"Identifiers: {csv_rows} rows in {EXPORT_CSV_NAME} / "
          f"total (incl. superseded) {UNAVAILABLE}")
    # Deliberately NOT derived from the CSV: `manufacturer` is free text per
    # identifier row (18,748 distinct strings) and is not the manufacturers
    # registry (261 rows); `source_url` (1,511 distinct) is not the sources
    # registry (98 rows). Printing either would be wrong by ~70x.
    print(f"Manufacturers: {UNAVAILABLE}")
    print(f"Sources: {UNAVAILABLE}")
    print(f"Current phase: {_read_phase_from_state(state_path)}")
    print()

    print("Export record counts:")
    meta_count = meta.get("record_count")
    suffix = ""
    if meta_count is not None and str(meta_count) != str(csv_rows):
        suffix = f"  [WARNING: meta line claims record_count={meta_count}]"
    print(f"  {EXPORT_CSV_NAME}: {csv_rows}{suffix}")
    for name in EXPORT_JSON_NAMES:
        summary = _json_export_summary(exports_dir / name)
        if summary is None or summary["count"] is None:
            print(f"  {name}: unavailable (file missing or unreadable)")
            continue
        stamp = summary["exported_at"]
        note = f" (exported_at {stamp})" if stamp else ""
        mismatch = ""
        if (summary["meta_count"] is not None
                and str(summary["meta_count"]) != str(summary["count"])):
            note_count = summary["meta_count"]
            mismatch = f"  [WARNING: meta line claims record_count={note_count}]"
        print(f"  {name}: {summary['count']}{note}{mismatch}")
    print()

    print("Row counts:")
    for name in EXPECTED_TABLES:
        print(f"  {name}: {UNAVAILABLE}")

    print()
    print(f"Last extraction run: {UNAVAILABLE}")
    return 0


def _query_from_exports(args: argparse.Namespace) -> int:
    exports_dir = _exports_dir(args)
    csv_path = _require_export_csv(exports_dir)
    needle = _normalize_identifier(args.identifier)
    mac = _mac_form(needle)
    needles = {needle, mac} - {None}

    # Same OUI gate as the DB path: a MAC in any spelling, prefix = first 3
    # octets.
    oui_prefix = ":".join(mac.split(":")[:3]) if mac else None

    rows: list[dict] = []
    oui_rows: list[dict] = []
    for raw in _csv_rows(csv_path):
        identifier = (raw.get("identifier") or "").strip().lower()
        if identifier in needles:
            rows.append(_csv_record(raw))
        if (oui_prefix is not None
                and identifier == oui_prefix
                and (raw.get("identifier_type") or "") == "oui"):
            oui_rows.append(_csv_record(raw))

    rows.sort(key=_row_sort_key)
    oui_rows.sort(key=_row_sort_key)

    if not rows and not oui_rows:
        # Qualify the absence. The export feed carries the ACTIVE rows only;
        # superseded and withdrawn identifiers are not in it at all, so a
        # bare "No records for identifier: X" overstates what was searched.
        # It reads as "X is not in Argus" when the honest claim is "X is not
        # in the shipped export". No count is printed: the size of that gap
        # is a property of whichever export is on disk, and hard-coding a
        # number here would be a fabrication one regeneration from stale.
        print(f"No records for identifier: {args.identifier} "
              f"(searched {csv_path})")
        print("  Note: the shipped export carries active rows only — "
              "superseded and withdrawn identifiers are absent from it by "
              "construction. This is absence from the export, not from the "
              "canonical registry; search that with --source db (requires "
              "db/argus.db, which is not distributed).")
        return 1

    if rows:
        print(f"{len(rows)} exact match(es) for {args.identifier}:")
        for r in rows:
            _print_identifier_row(r)
    if oui_rows:
        print(f"\n{len(oui_rows)} OUI parent match(es) ({oui_prefix}):")
        for r in oui_rows:
            _print_identifier_row(r)
    return 0


# ─── subcommands ───────────────────────────────────────────────────────────


def cmd_status(args: argparse.Namespace) -> int:
    if _resolve_source(args) == "exports":
        return _status_from_exports(args)
    db_path: Path = args.db_path
    state_path: Path = args.state_path
    conn = _open(db_path)
    try:
        existing = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        # schema_version and extraction_runs are read only when present: a
        # partial DB reports the gap below instead of raising.
        version_row = None
        if "schema_version" in existing:
            version_row = conn.execute(
                "SELECT version, name, applied_at "
                "FROM schema_version ORDER BY version DESC LIMIT 1"
            ).fetchone()

        # Active vs. total identifier counts — SQL-derived per §6.4 (active =
        # superseded_by IS NULL). These anchors are computed live to prevent
        # the prose-drift class (v1.0.0 → v1.4.x).
        identifiers_active = 0
        identifiers_total = 0
        if "identifiers" in existing:
            identifiers_active = conn.execute(
                "SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL"
            ).fetchone()[0]
            identifiers_total = conn.execute(
                "SELECT COUNT(*) FROM identifiers"
            ).fetchone()[0]

        # Manufacturers hub+arm split (CP31 / migration 0025). The
        # `query_default` column gates default-visibility filtering: hubs
        # carry 'visible' (default queries surface them); arms carry
        # 'hidden_arm' (default queries filter them out via
        # `WHERE query_default = 'visible'`). Reported only when the
        # post-CP31 columns are present so the CLI degrades gracefully
        # against a pre-CP31 backup DB.
        manufacturers_hubs: int | None = None
        manufacturers_arms: int | None = None
        if "manufacturers" in existing:
            mfr_cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(manufacturers)")
            }
            if {"is_arm", "query_default"}.issubset(mfr_cols):
                manufacturers_hubs = conn.execute(
                    "SELECT COUNT(*) FROM manufacturers "
                    "WHERE query_default = 'visible'"
                ).fetchone()[0]
                manufacturers_arms = conn.execute(
                    "SELECT COUNT(*) FROM manufacturers "
                    "WHERE query_default = 'hidden_arm'"
                ).fetchone()[0]

        last_run = None
        if "extraction_runs" in existing:
            last_run = conn.execute(
                "SELECT id, agent_id, source_id, started_at, finished_at, status "
                "FROM extraction_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()

        print(f"Argus DB: {db_path}")
        if version_row is not None:
            print(
                f"Schema version: {version_row['version']} "
                f"({version_row['name']}, applied {version_row['applied_at']})"
            )
        else:
            print("Schema version: (none — migrations not applied)")
        print(
            f"Identifiers: {identifiers_active} active / "
            f"{identifiers_total} total (active = superseded_by IS NULL)"
        )
        if manufacturers_hubs is not None and manufacturers_arms is not None:
            print(
                f"Manufacturers: {manufacturers_hubs} visible (hub) + "
                f"{manufacturers_arms} hidden (arm) = "
                f"{manufacturers_hubs + manufacturers_arms} total"
            )
        print(f"Current phase: {_read_phase_from_state(state_path)}")
        print()

        print("Row counts:")
        for name in EXPECTED_TABLES:
            if name not in existing:
                print(f"  {name}: (table missing)")
                continue
            count = conn.execute(f"SELECT COUNT(*) AS n FROM {name}").fetchone()["n"]
            print(f"  {name}: {count}")

        print()
        if last_run is not None:
            print(
                "Last extraction run: "
                f"id={last_run['id']} agent={last_run['agent_id']} "
                f"started={last_run['started_at']} "
                f"finished={last_run['finished_at']} "
                f"status={last_run['status']}"
            )
        else:
            print("Last extraction run: (none yet)")
    finally:
        conn.close()
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    if _resolve_source(args) == "exports":
        return _query_from_exports(args)
    db_path: Path = args.db_path
    needle = _normalize_identifier(args.identifier)
    mac = _mac_form(needle)
    conn = _open(db_path)
    try:
        # Exact-match lookup (case-insensitive via LOWER).
        rows = conn.execute(
            """
            SELECT id, identifier, identifier_type, device_category,
                   manufacturer, model, confidence, source_url, source_type,
                   source_excerpt, geographic_scope, first_seen, last_verified,
                   notes, superseded_by
              FROM identifiers
             WHERE LOWER(identifier) IN (?, ?)
             ORDER BY superseded_by IS NOT NULL, id
            """,
            (needle, mac or needle),
        ).fetchall()

        # If the user supplied a MAC and there's an OUI parent, surface it too.
        oui_rows: list[sqlite3.Row] = []
        oui_prefix = ":".join(mac.split(":")[:3]) if mac else None
        if oui_prefix:
            oui_rows = conn.execute(
                """
                SELECT id, identifier, identifier_type, device_category,
                       manufacturer, model, confidence, source_url, source_type,
                       superseded_by
                  FROM identifiers
                 WHERE identifier_type = 'oui'
                   AND LOWER(identifier) = ?
                 ORDER BY superseded_by IS NOT NULL, id
                """,
                (oui_prefix,),
            ).fetchall()

        if not rows and not oui_rows:
            print(f"No records for identifier: {args.identifier}")
            return 1

        if rows:
            print(f"{len(rows)} exact match(es) for {args.identifier}:")
            for r in rows:
                _print_identifier_row(r)
        if oui_rows:
            print(
                f"\n{len(oui_rows)} OUI parent match(es) "
                f"({oui_prefix}):"
            )
            for r in oui_rows:
                _print_identifier_row(r)
    finally:
        conn.close()
    return 0


def _print_identifier_row(r: sqlite3.Row) -> None:
    print(f"  id={r['id']} type={r['identifier_type']} "
          f"category={r['device_category']} "
          f"manufacturer={r['manufacturer']} "
          f"confidence={r['confidence']}")
    print(f"    source_url={r['source_url']} "
          f"source_type={r['source_type']}")
    if "superseded_by" in r.keys() and r["superseded_by"] is not None:
        print(f"    superseded_by={r['superseded_by']}")


# Unimplemented commands exit 2 so a script or CI job cannot mistake them for
# success.
def cmd_export(args: argparse.Namespace) -> int:
    print("export: not implemented in this CLI. The exports are built by "
          "db/validation/export_lynceus.py (see PROJECT_BIBLE.md §7.5).",
          file=sys.stderr)
    return 2


# ─── validate ──────────────────────────────────────────────────────────────
#
# Offline, read-only checks from PROJECT_BIBLE.md §7.4 that need no network
# and no registry lookup: identifier format, the §7.3 known-fake list,
# confidence against METHODOLOGY.md §5, and the NOT NULL columns of
# `identifiers` (DATA_DICTIONARY.md §4.1). Re-fetching source_url and the
# manufacturer / duplicate checks are out of scope.

# NOT NULL columns of `identifiers` other than the primary key.
VALIDATE_REQUIRED = ("identifier", "identifier_type", "device_category",
                     "source_url", "source_type")
VALIDATE_COLUMNS = ("id",) + VALIDATE_REQUIRED + ("confidence", "notes")

_HEX2 = r"[0-9a-f]{2}"
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

# Only types whose format the docs state plainly. Everything else is
# counted and reported as "not checked", never silently passed.
#   mac/bssid/oui/mac_range: METHODOLOGY §6.1, lowercased, colon separated,
#     sub-OUI allocations carry an explicit /N mask.
#   BLE UUID types: METHODOLOGY §6.1, lowercased RFC 4122 form, no 0x.
#   ble_manufacturer_id / ble_company_id: METHODOLOGY §4.2, 2-byte SIG
#     value written 0x004C. Case is not specified, so either is accepted.
#   firmware_sha256_hash: a SHA-256 digest, 64 hex digits.
#   icao_24bit_address: METHODOLOGY §4.2, a 24-bit address, 6 hex digits.
#   imei_tac: DATA_DICTIONARY §4.1, an 8-digit Type Allocation Code.
IDENTIFIER_FORMATS: dict[str, tuple[re.Pattern, str]] = {
    "mac": (re.compile(rf"{_HEX2}(:{_HEX2}){{5}}"),
            "6 lowercase hex octets, colon separated"),
    "bssid": (re.compile(rf"{_HEX2}(:{_HEX2}){{5}}"),
              "6 lowercase hex octets, colon separated"),
    "oui": (re.compile(rf"{_HEX2}(:{_HEX2}){{2}}"),
            "3 lowercase hex octets, colon separated"),
    "mac_range": (re.compile(rf"{_HEX2}(:{_HEX2}){{2}}(:[0-9a-f]{{1,2}}){{0,3}}"
                             r"/[0-9]{1,2}"),
                  "lowercase colon-separated prefix with an explicit /N mask"),
    "ble_uuid": (re.compile(_UUID), "lowercase RFC 4122 UUID"),
    "ble_service": (re.compile(_UUID), "lowercase RFC 4122 UUID"),
    "ble_service_uuid": (re.compile(_UUID), "lowercase RFC 4122 UUID"),
    "ble_characteristic": (re.compile(_UUID), "lowercase RFC 4122 UUID"),
    "ble_manufacturer_id": (re.compile(r"0x[0-9A-Fa-f]{4}"),
                            "0x followed by 4 hex digits"),
    "ble_company_id": (re.compile(r"0x[0-9A-Fa-f]{4}"),
                       "0x followed by 4 hex digits"),
    "firmware_sha256_hash": (re.compile(r"[0-9A-Fa-f]{64}"), "64 hex digits"),
    "icao_24bit_address": (re.compile(r"[0-9A-Fa-f]{6}"), "6 hex digits"),
    "imei_tac": (re.compile(r"[0-9]{8}"), "8 decimal digits"),
}

# Types the §7.3 list applies to. The list is written for 6-octet MACs and
# "the same patterns" at the 3-octet OUI level.
KNOWN_FAKE_TYPES = ("mac", "bssid", "oui")

# §7.3 fixed values and prefixes, 6-octet form.
_FAKE_EXACT_MAC = {"aa:bb:cc:dd:ee:ff", "00:11:22:33:44:55",
                   "12:34:56:78:9a:bc", "00:00:00:00:00:00",
                   "ff:ff:ff:ff:ff:ff"}
_FAKE_PREFIX_MAC = ("de:ad:be:ef:", "ca:fe:ba:be:", "ba:db:00:b5:")
# The same patterns cut to 3 octets. The two RFC 7042 ranges are NOT cut
# down: their 3-octet heads (00:00:5e, 02:00:5e) are IANA's real OUI, so
# only the full documentation ranges are matched.
_FAKE_EXACT_OUI = {m[:8] for m in _FAKE_EXACT_MAC} | {
    p[:8] for p in _FAKE_PREFIX_MAC}


def _known_fake_reason(identifier: str) -> str | None:
    """The §7.3 pattern an identifier matches, or None. Case-insensitive."""
    value = identifier.strip().lower()
    octets = value.split(":")
    if not all(re.fullmatch(_HEX2, o) for o in octets):
        return None
    if len(octets) == 6:
        if value.startswith("00:00:5e:00:53:"):
            return "RFC 7042 IPv4 documentation range 00:00:5e:00:53:xx"
        if value in _FAKE_EXACT_MAC:
            return f"documentation example {value}"
        for prefix in _FAKE_PREFIX_MAC:
            if value.startswith(prefix):
                return f"documentation pattern {prefix}*:*"
    elif len(octets) == 8:
        if value.startswith("02:00:5e:10:00:00:00:") and octets[7] != "00":
            return "RFC 7042 IPv6 documentation range 02:00:5e:10:00:00:00:xx"
        return None
    elif len(octets) == 3:
        if value in _FAKE_EXACT_OUI:
            return f"documentation pattern {value} (3-octet form)"
    else:
        return None
    nums = [int(o, 16) for o in octets]
    if len(set(nums)) == 1:
        return "all octets identical"
    if all(b - a == 1 for a, b in itertools.pairwise(nums)):
        return "octets follow a strictly monotonic +1 sequence"
    return None


# METHODOLOGY §5.1 default bands, inclusive. The operational scale stops at
# 99 (METHODOLOGY §5), so `official`'s "90 to 100" is checked as 90..99.
CONFIDENCE_SCALE = (0, 99)
CONFIDENCE_BANDS: dict[str, tuple[int, int]] = {
    "official": (90, 99),
    "primary_registry": (70, 85),
    "regulatory": (80, 95),
    "judicial_filing": (80, 95),
    "disclosure_filing": (80, 95),
    "procurement_disclosure": (80, 95),
    "manufacturer_doc": (75, 90),
    "manufacturer_app": (60, 95),
    "procurement": (70, 85),
    "academic": (70, 90),
    "foia": (65, 85),
    "crowdsourced": (50, 75),
    "inferred": (30, 70),
}
# METHODOLOGY §5.1 / §5.3: primary_registry reaches 95 only with cross-band
# corroboration. The documented marker for that is the
# `notes.cross_source_corroboration[]` field (DATA_DICTIONARY §4.1).
PRIMARY_REGISTRY_CORROBORATED_MAX = 95
CORROBORATION_MARKER = "cross_source_corroboration"
# METHODOLOGY §11, subsection 11.2 (CP29): the hostname types carry their
# own ladder in place of the source-type band. Each entry is the whole
# ladder, lowest floor to highest ceiling; which rung a row is on (single-
# source, cross-source, firmware cert) needs provenance the export does not
# carry, so the rung itself is not checked.
TYPE_BANDS: dict[str, tuple[int, int]] = {
    "vendor_controlled_hostname": (75, 99),
    "vendor_cloud_endpoint_url": (80, 97),
    "vendor_controlled_hostname_deprecated": (80, 87),
}
# PROJECT_BIBLE §7.3: an unattested LAA MAC is capped at 40 and noted
# `lab_bit_set`, which may put it below its source band's floor.
LAA_CAP = 40
LAA_NOTE = "lab_bit_set"


def _confidence_check(row: dict, tallies: dict) -> str | None:
    """Return a failure reason, or None. Updates the exception tallies."""
    raw = row.get("confidence")
    if raw is None or str(raw).strip() == "":
        # DATA_DICTIONARY §4.1: blank is UNSCORED, a documented state.
        tallies["unscored"] += 1
        return None
    text = str(raw).strip()
    if not re.fullmatch(r"-?[0-9]+", text):
        return f"confidence {text!r} is not an integer on the 0..99 scale"
    value = int(text)
    lo, hi = CONFIDENCE_SCALE
    if not lo <= value <= hi:
        return f"confidence {value} is outside the operational scale {lo}..{hi}"
    itype = (row.get("identifier_type") or "").strip()
    if itype in TYPE_BANDS:
        floor, ceiling = TYPE_BANDS[itype]
        if floor <= value <= ceiling:
            tallies["cp29"] += 1
            return None
        return (f"confidence {value} is outside the {itype} ladder "
                f"{floor}..{ceiling} (METHODOLOGY 11.2)")
    stype = (row.get("source_type") or "").strip()
    band = CONFIDENCE_BANDS.get(stype)
    if band is None:
        return f"source_type {stype!r} has no documented confidence band"
    floor, ceiling = band
    notes = row.get("notes") or ""
    if (stype == "primary_registry" and ceiling < value
            <= PRIMARY_REGISTRY_CORROBORATED_MAX
            and CORROBORATION_MARKER in notes):
        tallies["corroborated"] += 1
        return None
    if value < floor and value <= LAA_CAP and LAA_NOTE in notes:
        tallies["laa"] += 1
        return None
    if floor <= value <= ceiling:
        return None
    detail = ""
    if stype == "primary_registry" and value > ceiling:
        if value <= PRIMARY_REGISTRY_CORROBORATED_MAX:
            detail = (f"; above {ceiling} needs a {CORROBORATION_MARKER} "
                      "marker in notes")
        else:
            detail = (f"; corroborated ceiling is "
                      f"{PRIMARY_REGISTRY_CORROBORATED_MAX}")
    return (f"confidence {value} is outside the {stype} band "
            f"{floor}..{ceiling}{detail}")


def _validate_rows_from_exports(args: argparse.Namespace):
    csv_path = _require_export_csv(_exports_dir(args))
    with csv_path.open(newline="", encoding="utf-8") as fh:
        first = fh.readline()
        if not _parse_meta_line(first):
            fh.seek(0)
        header = next(csv.reader(fh), [])
    missing = [c for c in VALIDATE_COLUMNS if c not in header]
    if missing:
        raise SystemExit(f"argus_cli: {csv_path} lacks column(s) "
                         f"{', '.join(missing)}; cannot validate.")
    return f"shipped exports ({csv_path})", list(_csv_rows(csv_path))


def _validate_rows_from_db(args: argparse.Namespace):
    db_path: Path = args.db_path
    conn = _open(db_path)
    try:
        cols = {r["name"] for r in conn.execute(
            "PRAGMA table_info(identifiers)")}
        missing = [c for c in VALIDATE_COLUMNS if c not in cols]
        if missing:
            raise SystemExit(f"argus_cli: identifiers table in {db_path} "
                             f"lacks column(s) {', '.join(missing)}; "
                             "cannot validate.")
        where = " WHERE superseded_by IS NULL" if "superseded_by" in cols else ""
        rows = [dict(r) for r in conn.execute(
            f"SELECT {', '.join(VALIDATE_COLUMNS)} FROM identifiers{where} "
            "ORDER BY id")]
    finally:
        conn.close()
    label = f"canonical DB ({db_path}), active rows (superseded_by IS NULL)"
    return label, rows


def cmd_validate(args: argparse.Namespace) -> int:
    """Run the offline §7.4 checks. Exit 0 clean, 1 rows fail, 2 cannot run."""
    try:
        if _resolve_source(args) == "exports":
            label, rows = _validate_rows_from_exports(args)
        else:
            label, rows = _validate_rows_from_db(args)
    except SystemExit as exc:
        print(exc.code if isinstance(exc.code, str) else
              "argus_cli: validate could not read its source.",
              file=sys.stderr)
        return 2
    except (OSError, csv.Error, sqlite3.Error, UnicodeDecodeError) as exc:
        print(f"argus_cli: validate could not read its source: {exc}",
              file=sys.stderr)
        return 2

    failures: dict[str, int] = {"required_fields": 0, "format": 0,
                                "known_fake": 0, "confidence": 0}
    tallies = {"unscored": 0, "corroborated": 0, "laa": 0, "cp29": 0}
    format_checked = 0
    not_checked: dict[str, int] = {}
    fake_checked = 0
    by_row: dict[str, list[str]] = {}
    row_ids: dict[str, object] = {}

    for row in rows:
        rid = str(row.get("id"))
        row_ids[rid] = row.get("id")
        reasons: list[str] = []

        blank = [f for f in VALIDATE_REQUIRED
                 if row.get(f) is None or str(row.get(f)).strip() == ""]
        if blank:
            failures["required_fields"] += 1
            reasons.append(f"required_fields: blank {', '.join(blank)}")

        identifier = str(row.get("identifier") or "")
        itype = str(row.get("identifier_type") or "").strip()
        fmt = IDENTIFIER_FORMATS.get(itype)
        if fmt is None:
            not_checked[itype or "(blank)"] = not_checked.get(
                itype or "(blank)", 0) + 1
        else:
            format_checked += 1
            pattern, expected = fmt
            if not pattern.fullmatch(identifier):
                failures["format"] += 1
                reasons.append(f"format: {itype} {identifier!r} is not "
                               f"{expected}")

        if itype in KNOWN_FAKE_TYPES:
            fake_checked += 1
            why = _known_fake_reason(identifier)
            if why:
                failures["known_fake"] += 1
                reasons.append(f"known_fake: {identifier!r} matches {why}")

        why = _confidence_check(row, tallies)
        if why:
            failures["confidence"] += 1
            reasons.append(f"confidence: {why}")

        if reasons:
            by_row.setdefault(rid, []).extend(reasons)

    total = len(rows)
    print(f"Argus validate: {label}")
    print(f"Rows checked: {total}")
    print()
    print("Checks (rows failing each check):")
    print(f"  required_fields: {failures['required_fields']} failed "
          f"of {total} ({', '.join(VALIDATE_REQUIRED)})")
    nc_total = sum(not_checked.values())
    print(f"  format: {failures['format']} failed of {format_checked} checked; "
          f"not checked: {nc_total} (no documented format for the type)")
    for itype, n in sorted(not_checked.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"    {itype}: {n}")
    print(f"  known_fake: {failures['known_fake']} failed of {fake_checked} "
          f"checked (types {', '.join(KNOWN_FAKE_TYPES)})")
    scored = total - tallies["unscored"]
    print(f"  confidence: {failures['confidence']} failed of {scored} scored")
    print(f"    unscored (blank, documented, not failed): {tallies['unscored']}")
    print(f"    primary_registry above 85 with corroboration marker: "
          f"{tallies['corroborated']}")
    print(f"    lab_bit_set cap: {tallies['laa']}")
    print(f"    CP29 hostname ladder (METHODOLOGY 11.2): {tallies['cp29']}")
    print()

    def _order(rid: str):
        return _row_sort_key({"id": row_ids[rid]})

    failing = sorted(by_row, key=_order)
    print(f"Failing rows: {len(failing)}")
    limit = getattr(args, "limit", None)
    shown = failing if limit is None else failing[:max(limit, 0)]
    for rid in shown:
        for reason in by_row[rid]:
            print(f"  id={rid} {reason}")
    if len(shown) < len(failing):
        print(f"  ... {len(failing) - len(shown)} more failing row(s) not "
              f"shown (--limit {limit}); run without --limit to list all.")
    return 1 if failing else 0


# ─── argparse wiring ───────────────────────────────────────────────────────


class _RecordExplicit(argparse.Action):
    """Store the value AND record that the user actually typed the option.

    argparse cannot otherwise tell `--db-path <default>` from an omitted
    `--db-path`: both leave the same value in the Namespace. The exports
    fallback has to tell them apart — the default is a probe that may
    degrade, a typed path is a demand that may not — so the fact of the
    option appearing is recorded as `<dest>_explicit`.

    Comparing `args.db_path != DEFAULT_DB_PATH` would NOT do: a user who
    types the default path verbatim is still making a demand, and the
    comparison would silently downgrade it to a probe.
    """

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, self.dest + "_explicit", True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="argus_cli",
        description="Argus operational CLI (Phase 1 surface).",
        # Prefix abbreviation OFF. Adding `--source` made `--s` — an
        # unambiguous abbreviation of `--state-path` before it — an
        # "ambiguous option" error. That is the generic hazard of
        # abbreviation, not a one-off: with it on, every option NAME is part
        # of the contract, and any option added later can change what an
        # existing command line means.
        #
        # The cost, stated plainly: this is a WIDER break than the one it
        # repairs. `--db`, `--state`, `--exports`, `--sou` all stop working
        # too, and `--s` is NOT restored to its 9b32212 meaning — it becomes
        # a hard error instead of an ambiguous one. Worse, the diagnostic
        # depends on the form used (measured on CPython 3.12.3):
        #     `--s`  /  `--s=X`   -> "error: unrecognized arguments: --s"
        #     `--s X`             -> "error: argument command: invalid
        #                             choice: 'X'", because the orphaned
        #                             value is then eaten as the subcommand
        #                             and the message never names --s.
        # Measured blast radius inside this repo: zero call sites — no doc,
        # script, test or CI job invokes argus_cli with an abbreviated
        # option (git grep over *.py *.md *.sh finds only the three
        # canonical spellings, in this file). External callers relying on an
        # undocumented abbreviation must spell the option out.
        allow_abbrev=False,
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        action=_RecordExplicit,
        default=DEFAULT_DB_PATH,
        help=f"Path to the Argus SQLite DB (default: {DEFAULT_DB_PATH}). "
             "Naming a path here is a demand for that database: it is never "
             "degraded to the exports/ fallback, and a missing file is fatal.",
    )
    parser.add_argument(
        "--state-path",
        type=Path,
        default=DEFAULT_STATE_PATH,
        help=f"Path to PROJECT_STATE.md (default: {DEFAULT_STATE_PATH})",
    )
    parser.add_argument(
        "--exports-dir",
        type=Path,
        default=DEFAULT_EXPORTS_DIR,
        help=f"Path to the shipped exports/ directory "
             f"(default: {DEFAULT_EXPORTS_DIR})",
    )
    parser.add_argument(
        "--source",
        choices=SOURCE_CHOICES,
        default="auto",
        help="Where status, query and validate read from. 'auto' (default) uses the "
             "canonical DB when present and otherwise falls back to "
             "exports/; 'db' requires the canonical DB and hard-fails "
             "without it; 'exports' always reads exports/.",
    )
    # False unless _RecordExplicit fires. Read via getattr elsewhere so a
    # hand-built Namespace without the attribute behaves as a probe.
    parser.set_defaults(db_path_explicit=False)

    sub = parser.add_subparsers(dest="command", required=True)

    s = sub.add_parser("status", help="row counts, schema version, current phase")
    s.set_defaults(func=cmd_status)

    q = sub.add_parser("query", help="look up an identifier")
    q.add_argument("identifier", help="normalized identifier to search for")
    q.set_defaults(func=cmd_query)

    e = sub.add_parser("export", help="(Phase 5 stub)")
    e.set_defaults(func=cmd_export)

    v = sub.add_parser(
        "validate",
        help="offline checks per PROJECT_BIBLE.md §7.4 (exit 0 clean, "
             "1 rows fail, 2 could not run)")
    v.add_argument(
        "--limit", type=int, default=None, metavar="N",
        help="list at most N failing rows (the count of rows left out is "
             "always printed). Default: list all.")
    v.set_defaults(func=cmd_validate)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
