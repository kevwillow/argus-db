# Export pipeline correctness review

Date: 2026-12-22. Base commit: `0796a69` (tip of origin/main). Branch: `claude/export-pipeline-review`.

Scope: `db/validation/export_lynceus.py`, `db/validation/coverage_matrix.py`,
`db/validation/export_behavioral_signatures.py`, `scripts/fp_magnet_verify.py`, their tests,
PROJECT_BIBLE.md section 7.5 and METHODOLOGY.md section 5.

This is a review. No code, test, export or migration file was changed. The only file added is this report.

## Summary

| # | Severity | Live or latent | Finding |
|---|---|---|---|
| F1 | Medium | Latent (0 live collisions) | Cross-row case-insensitive `ssid_pattern` dedup keeps the lowest row id, not the better row, and silently merges a category contradiction that the duplicate-key gate halts on for every other type |
| F2 | Medium | Live (33 uppercase OUIs shipped) | No export-side case or format normalisation. The duplicate-key gate, Pi self-exclude, generic UUID suppression and the SAR-10 record id all compare raw strings |
| F3 | Low to medium | Latent (0 live rows) | Wi-Fi pattern conversion ignores `?`, `*` and `{0,n}` on a literal or a group, so the emitted substring misses SSIDs the pattern matches (and can be broader than the pattern) |
| F4 | Medium (tooling) | Live drift | `scripts/fp_magnet_verify.py` says it is a byte mirror of the shipped converter but has drifted; it can report "ALL THREE GATES PASSED" while the shipped feed hits a listed false-positive SSID |
| F5 | Low | Latent | Behavioral-signatures exporter crashes with `TypeError` on a NULL confidence the schema allows; its reconciliation check is a tautology |
| F6 | Low (docs) | Latent / live | Two section 7.5 rules no longer match the code: the over-80-char description fallback, and the `source_record_count - sum(dropped) = entries.length` equation |

Overall risk level: medium. No finding changes what ships today except F2 (33 uppercase OUI patterns in
`exports/argus_export.json`) and F4 (the verification script checks a different substring set from the one
that ships). F1 and F3 are correct today only because of the current data.

What was verified to be correct is listed under "Checked and found consistent" below.

## Setup and baseline

Commands:

```
git fetch origin
git checkout -b claude/export-pipeline-review origin/main
git fetch --unshallow
python3 -m pip install --require-hashes -r .github/requirements/test.txt
python3 -m pytest tests/ -q -p no:cacheprovider
```

Python 3.13.18. Unchanged baseline: `1345 passed, 148 skipped in 113.79s`. This differs from the
stated baseline (1346 passed, 147 skipped) by one test moving from passed to skipped. The likely cause
(assumed, not proven) is `tests/test_measurement_fingerprint.py:352`, which skips with "root bypasses the
permission bit" when run as uid 0; this container runs as root.

All reproductions build temporary SQLite databases with `db.init_db.init_db` (schema from `db/schema.sql`,
schema_version 35), run the real `coverage_matrix.run_coverage_matrix` to produce the MAC-45 report, then
call the real `export_lynceus.run()` or the function named. Script sources are in the appendix; run each
with `python3 <script>` from the directory holding `harness.py`.

### R0: the shipped feeds match the current code

Before judging the code against shipped files, I replayed `exports/argus_export.csv` (all 45,773 active
rows) through the real `_classify_row` and `_build_export` and compared with the shipped JSON:

```
$ python3 r0_shipped_replay.py
argus_export.json replay 1035 shipped 1035 only_replay 0 only_shipped 0
  bins equal: True  source_record_count shipped 45773 replay 45773
argus_export_high_confidence.json replay 504 shipped 504 only_replay 0 only_shipped 0
  bins equal: True  source_record_count shipped 45773 replay 45773
```

So statements below about "what ships" are statements about the current code on the current data.

## Findings

### F1. Case-insensitive SSID dedup keeps the lowest id and hides contradictions (Medium, latent)

Where: `db/validation/export_lynceus.py:1948-1956` (dedup loop in `_build_export`), interacting with
`_assert_emitted_keys_unique` at `export_lynceus.py:1597`.

What happens: after the geographic filter, `ssid_pattern` entries are deduplicated on `pattern.lower()`,
keeping the first in row-id order. The comment calls this intentional so that `flock`, `Flock` and
`FLOCK` become one feed record. But the kept entry carries its own row's description and its own
`argus_record_id` (SAR-10 over the exact-case substring). Nothing compares the merged rows'
`device_category`, `manufacturer` or confidence. The MAC-611 gate runs after the dedup, so it never
sees the collision. For every other identifier type, the same contradiction halts the export.

Failure scenario: a low-confidence `inferred` row (id 1, `cctv_camera`, "Generic Camera Co") and a
strong `manufacturer_doc` row (id 2, `body_cam`, Motorola) convert to `watchguard` and `WatchGuard`.
The standard feed ships the weak row's label. The high-confidence feed (where id 1 is below the floor)
ships the strong row's label under a different `argus_record_id`. The same wire pattern therefore has
two upsert keys across the two files, and the standard feed labels a body camera as a CCTV camera.

Evidence:

```
$ python3 r1_nocase_dedup.py
standard entries: [{'pattern': 'watchguard', 'pattern_type': 'ssid_pattern', 'description': 'Generic Camera Co cctv_camera', 'argus_record_id': '08ff0e5d007ee93e'}]
standard ssid_pattern_emission: {'surviving_ssid_rows': 2, 'substring_records': 1, 'split_expansions': 0, 'nocase_deduped': 1}
high entries: [{'pattern': 'WatchGuard', 'pattern_type': 'ssid_pattern', 'description': 'Motorola Solutions (WatchGuard) body_cam', 'argus_record_id': '0ee73bdf0e5efbd0'}]
oui pair: Halt: HALT duplicate_emitted_key (MAC-611/argus_export.json): 1 duplicate emitted-key groups; 1 redundant entries; 1 CATEGORY_CONTRADICTION. The gate HALTS and never
```

Attempt to disprove: the live data has no NOCASE collision between active `ssid_pattern` rows
(checked by converting all 47 live values from the shipped CSV: no lowercase substring is produced by
two rows; shipped `_meta.ssid_pattern_emission.nocase_deduped` is 0 in both files). So nothing is
mislabelled today. It is a latent defect that the next harvest adding a second vendor's pattern for the
same stem would trigger silently.

Suggested direction (not implemented): halt, as MAC-611 does, when the merged rows disagree on
`device_category` or `manufacturer`; otherwise keep the highest-confidence row; and hash the lowercased
substring so the record id does not depend on which row wins.

### F2. No export-side identifier normalisation; four exact-string comparisons depend on it (Medium, live)

Where:
- `export_lynceus.py:1446` and `:1449` emit `row.identifier` verbatim and hash it verbatim.
- `export_lynceus.py:1597` duplicate wire-key gate keys on the exact `(pattern_type, pattern)`.
- `export_lynceus.py:885-896` `matches_pi_self_exclude` lowercases but only splits on `:`.
- `export_lynceus.py:1380` (and `coverage_matrix.py:1057`) generic UUID suppression is an exact lowercase match.
- `db/export/argus_record_id.py` says inputs "are normalized per section 4.3 by the caller; this module
  does NOT re-normalize", and the export writer is that caller.

`db/schema.sql` has no CHECK or trigger on identifier format, so nothing upstream guarantees the form.

Live evidence: 33 active `oui` rows (ids 35570 to 35635, all `crowdsourced`) are stored uppercase, for
example `60:C7:98`, and all 33 ship in `exports/argus_export.json` as uppercase patterns. One
`ble_company_id` row (id 39539, `0x0e29`) ships as lowercase `0x0e29` while every other
`ble_manufacturer_id` pattern is `0xNNNN` uppercase; its alias twin id 1545 (`ble_manufacturer_id`
`0x0E29`) is `unknown` category and dropped, so there is no shipped duplicate today.

```
$ python3 survey_shipped.py      (section 1 of its output)
1. non-canonical identifiers in active rows:
   oui: 33  ids 35570..35635  dash-form: 0  sample [('35570', '60:C7:98'), ('35571', 'B4:A3:82'), ('35572', '44:19:B6')]
   ble_company_id: 1  ids 39539..39539  dash-form: 0  sample [('39539', '0x0e29')]
   lowercase twins of the uppercase OUIs: 0
   uppercase oui patterns in argus_export.json: 33 ['48:27:EA', 'B0:A7:32', '00:14:3E', 'C4:2F:90', '3C:71:BF']
   non-uppercase manufacturer-id patterns shipped: [{'pattern': '0x0e29', 'pattern_type': 'ble_manufacturer_id', 'description': 'Flipper Devices Inc. hacking_tool', 'argus_record_id': '0c274938e9d51cc7'}]
```



Failure scenarios, each reproduced through the real `run()`:
1. An uppercase and a lowercase copy of the same OUI with different vendors and categories both ship;
   the duplicate-key gate does not fire.
2. `0x0e29` (`ble_company_id`) and `0x0E29` (`ble_manufacturer_id`) both ship as `ble_manufacturer_id`
   with different categories. This is the exact alias-collapse case the MAC-611 docstring calls the
   "armed tripwire", and case alone defeats it.
3. An uppercase `0000FFFF-...` service UUID is not suppressed as generic and ships.
4. A Raspberry Pi OUI written `B8-27-EB` is not self-excluded from the high-confidence file.
5. The SAR-10 id of the uppercase form differs from the canonical lowercase form, so normalising the
   data later changes 33 Lynceus upsert keys (old records orphaned on the consumer side).

```
$ python3 r2_case_normalisation.py
high: {'pattern': '0x0e29', 'pattern_type': 'ble_manufacturer_id', 'description': 'Flipper Devices Inc. hacking_tool', 'argus_record_id': '0c274938e9d51cc7'}
high: {'pattern': 'B8-27-EB', 'pattern_type': 'oui', 'description': 'Raspberry Pi hacking_tool', 'argus_record_id': '33865342027231ac'}
high: {'pattern': '0x0E29', 'pattern_type': 'ble_manufacturer_id', 'description': 'Flipper Devices Inc. cctv_camera', 'argus_record_id': '33a66576815de397'}
high: {'pattern': '60:C7:98', 'pattern_type': 'oui', 'description': 'DJI drone', 'argus_record_id': '915f443b472700e1'}
high: {'pattern': '60:c7:98', 'pattern_type': 'oui', 'description': 'OtherCo cctv_camera', 'argus_record_id': 'a5ec8a89bd0b40c5'}
high: {'pattern': '0000FFFF-0000-1000-8000-00805F9B34FB', 'pattern_type': 'ble_uuid', 'description': 'Motorola Solutions body_cam', 'argus_record_id': 'a805af6f8c6c0073'}
high dropped generic_reserved_uuid: 0  self_exclude_oui: 0
SAR-10 of canonical lowercase oui|60:c7:98 = a5ec8a89bd0b40c5  of shipped-form oui|60:C7:98 = 915f443b472700e1
```

Attempt to disprove: scenarios 1 to 4 need a second, differently cased row or a dash-separated value,
and none exists in the live data (no dash-form MACs or OUIs, all `ble_uuid` and `ble_service_uuid` values
are lowercase, no lowercase twin of any of the 33 OUIs). The live impact is the 33 uppercase OUI patterns
themselves plus `0x0e29`. Whether Lynceus matches OUIs case-insensitively is ASSUMED unknown: I did not
have the Lynceus code. If it is case-sensitive against lowercase MACs, those 34 entries never match.

Suggested direction: normalise (or halt on non-canonical) MAC, OUI, UUID and manufacturer-id values at
load time in both modules, before classification and hashing. Fixing the 33 rows is a data migration;
that is outside this review's write scope.

### F3. Wi-Fi pattern conversion ignores optional quantifiers (Low to medium, latent)

Where: `export_lynceus.py:1187-1190` (a literal is appended, then the following `?`, `*` or `{` stops the
walk, so the optional character stays in the stem), `export_lynceus.py:1091` (an optional group `(...)?`
is skipped and the walk continues, joining the literals on either side), `export_lynceus.py:1109`
(a group followed by `*` or `{0,1}` is rendered as mandatory), and `export_lynceus.py:1231-1232` (a
leading alternation followed by `?` is split as if mandatory). `coverage_matrix.py` has the same logic
(the two copies differ only in comments), so `_reconcile` cannot catch it.

Failure scenario and evidence, with Python `re` as the oracle for what the pattern matches:

```
$ python3 r3_ssid_quantifiers.py
'(?i)^axon-?cam'             stems=['axon-']  ssid='AxonCam_01' regex_match=True feed_match=False
'(?i)^flir(one)?cam'         stems=['flircam']  ssid='FLIRoneCam' regex_match=True feed_match=False
'(?i)^dash(cam)*pro'         stems=['dashcam']  ssid='DashPro-77' regex_match=True feed_match=False
'(?i)^body(cam){0,1}x'       stems=['bodycam']  ssid='BODYX-1' regex_match=True feed_match=False
'(?i)^(axon|getac)?bodycam'  stems=['axon', 'getac']  ssid='BodyCam-9' regex_match=True feed_match=False
```

Each line is a missed device. The first and last are also broader than the pattern: `axon-` and the bare
`axon` / `getac` match SSIDs the pattern rejects, and the 3-character minimum and the hold list do not
stop `axon` or `getac`.

Attempt to disprove: I scanned all 47 live `ssid_pattern` values for a `?`, `*` or `{0` that follows a
literal or a group (excluding `(?`, `.*` and `]?`). The only hit is id 44719
`(?i)^ufed[_-]?(touch|4pc|ultimate|premium)?.*`, where the optional group is followed only by `.*`, so
the stem `ufed` is correct. No live row is affected.

```
$ python3 survey_shipped.py      (section 2 of its output)
2. live ssid_pattern values with an optional quantifier after a literal or group:
   44719 '(?i)^ufed[_-]?(touch|4pc|ultimate|premium)?.*' -> ['ufed']
   scanned 47
   lowercase substrings produced by 2+ rows: {}
```

Suggested direction: when a quantifier that allows zero follows a literal or group, end the literal run
before that element (or FP-hold the row), in both copies, with unit tests for the five cases above.

### F4. The FP-magnet verifier has drifted from the shipped converter (Medium, tooling)

Where: `scripts/fp_magnet_verify.py:70-211`. The module docstring says step 1 replicates
`_ssid_pattern_to_substring` as a "byte-mirror of the deployed helper". It differs in three ways:
- `[_-]?` blocks are skipped (`fp_magnet_verify.py:151-153`) instead of expanded into the no-separator,
  `_` and `-` forms (`export_lynceus.py:1180-1183`);
- a mandatory group with no `|`, and any `(?:...)` group, is skipped (`fp_magnet_verify.py:93-95`,
  `:144-145`) instead of rendered;
- there is no `_drop_redundant_stems` step (`fp_magnet_verify.py:201`, `:211`).

There is no test for this script (`grep -rn fp_magnet_verify tests/` finds only an anchor-count entry in
`tests/test_check_section_anchors.py:679`).

Failure scenario: a row `(?i)^bad[_-]?penguin` ships `bad_penguin`, which matches the listed SEVERE false
positive `Bad_penguin`. The verifier computes only `badpenguin`, prints `ok` for that FP and exits 0.

```
$ python3 r4_fp_verifier_drift.py
live ssid_pattern rows: 47, converter outputs differ on 4
  'autel[-_]?(evo|robotics).*'
    shipped : ['autelevo', 'autelrobotics', 'autel-evo', 'autel-robotics', 'autel_evo', 'autel_robotics']
    verifier: ['autelevo', 'autelrobotics']
  '(?i)^wyze[_-]?(cam|doorbell|setup).*'
    shipped : ['wyzecam', ..., 'wyze-setup']   (9 stems)
    verifier: ['wyzecam', 'wyzedoorbell', 'wyzesetup']
  '(?i)^arlo[_-]?(cam|pro|ultra|setup).*'      (12 shipped stems, 4 verifier stems)
  '(?i)^eufy[_-]?(cam|doorbell|security).*'    (9 shipped stems, 3 verifier stems)
shipped stems : ['badpenguin', 'bad_penguin', 'bad-penguin']
verifier stems: ['badpenguin']
shipped hits 'Bad_penguin': True
fp_magnet_verify.main() exit code: 0
  line for Bad_penguin: ['ok    [Penguin  ]  Bad_penguin']
  last banner: ['=== ALL THREE GATES PASSED ===']
```

(Two middle blocks shortened here; the full output is in the appendix.) The temp DB for the `main()` run
holds the 47 live values plus the one added row, with `DB_PATH` pointed at it.

Attempt to disprove: on the live 47 values alone, the verifier's arms give the same verdicts they would
with the shipped set, because none of the listed FP strings contain a `_` or `-` separated form of a
shipped stem. So no shipped FP is hidden today; the gate is simply checking a different function, and
24 of the 78 shipped substrings are never examined by it (`survey_shipped.py` section 4). I also checked the shipped set directly: none of the 31 listed SEVERE FP strings and none of the 8 bare stems is hit.

Suggested direction: import `_ssid_pattern_to_substring` from `db.validation.export_lynceus` instead of
copying it, or add a parity test over the live values. Also note `main()` opens `DB_PATH` with a plain
`sqlite3.connect`, which creates an empty file if the path is missing (then reports 0 rows); the export
modules use `mode=ro` for that reason.

### F5. Behavioral-signatures exporter: NULL confidence crash and a tautological check (Low)

Where: `db/validation/export_behavioral_signatures.py:160` (`confidence=int(r["confidence"])`) and
`:316` (reconciliation).

The `behavioral_signatures.confidence` column is `INTEGER CHECK (confidence BETWEEN 0 AND 100)` with no
NOT NULL, so NULL is legal. The identifiers exporter bins NULL as `below_confidence_threshold`
(MAC-336); this one raises a bare `TypeError` instead of a `Halt` with a row id. Separately, the
`UNIQUE (signature_name, source_id, cellular_generation)` constraint does not stop two rows with a NULL
generation (SQLite treats NULLs as distinct), so the CP18 "stable under the UNIQUE 3-tuple" claim does
not hold for NULL-generation rows. The exporter does catch this and halts.

```
$ python3 r5_behavioral.py
schema accepted NULL confidence row
run raised TypeError int() argument must be a string, a bytes-like object or a real number, not 'NoneType'
schema accepted two (name, source, NULL) rows despite UNIQUE 3-tuple
run Halt: argus_record_id collision detected: 299658b36537f8cc for signature_name='Identity Request' [em dash] violates CP18 UNIQUE 3-tuple stability.
```

(The program prints an em dash where `[em dash]` appears; it is replaced here because this report avoids that character.)

The reconciliation at `:316` checks `source_record_count - sum(bins) == record_count`, but every row is
either counted in a bin or appended to `entries` in the same loop, so the check cannot fail. It is not
wrong, just not a check. Both issues fail loudly rather than shipping a wrong row, hence Low.
Could not verify: whether the canonical DB has NULL confidence or duplicate NULL-generation rows
(`db/argus.db` is not published).

### F6. Section 7.5 text and code disagree in two places (Low, documentation)

1. `docs/engineering/PROJECT_BIBLE.md:627`: a record that cannot be described in 80 characters should
   use `"{category} device"` and the truncation should be noted in the coverage report. The code
   (`export_lynceus.py:869`) returns `"Unattributed identifier"`, losing the category, and the report
   does not note it. `tests/test_export_lynceus.py:694` codifies the code's behaviour.
   ```
   $ python3 r7_long_vendor.py
   'Unattributed identifier'
   ```
   Live: the longest manufacturer is 108 characters, but the 31 rows that fall back for length are all
   `unknown` category (`survey_shipped.py` section 3) and are dropped before reaching a feed. No shipped entry is affected. The 6
   shipped "Unattributed identifier" entries all have an empty manufacturer, which is the documented case.
2. `PROJECT_BIBLE.md:668`: `source_record_count - sum(dropped_in_export) = entries.length`. With CP51
   substring fan-out this is false for the shipped standard file: 45773 minus dropped is 991, while
   `record_count` is 1035 (difference 44 = `split_expansions` 44 minus `nocase_deduped` 0). The code
   documents this in `_meta.ssid_pattern_emission`, but the section 7.5 rule was not updated.
   METHODOLOGY.md 5.5 still quotes v1.6.2 counts (592 / 146) as the anchor.

## Checked and found consistent

- Writer vs `coverage_matrix.py` parity: compared every shared function and constant by source and value.
  `_sep_options`, `_drop_redundant_stems`, `_ble_local_name_is_template`, `matches_pi_self_exclude`,
  `_cp39_flock_hunt_carveout`, the FP hold set, metachar set, Pi OUI set, excluded source types, generic
  UUID set, CP39 URL list and `DROPPED_REASONS` are identical. `_strict_base`, `_parse_stems` and
  `_ssid_pattern_to_substring` differ only in comments and docstrings (the comment says "byte-identical";
  logically identical is accurate). Drop-bin priority order matches line by line.
- NULL confidence: both modules bin it as `below_confidence_threshold` at both floors; the CSV keeps it
  empty. 174 live rows have NULL confidence.
- Confidence floors: `< 30` and `< 70` drop, so 30 and 70 themselves ship, as section 7.5 says.
- CP19 exclusion sits after the floor in both modules; the CP39 carve-out parses the URL (https only,
  host or GitHub owner/repo) identically in both.
- Geographic scope: NULL and `unknown` pass standard and fail high-confidence; `global` always passes.
  Live values are only NULL, `global`, `US`, `GB` (1 row, unknown category) and `US-CBP` (2 rows,
  `icao_24bit_address`, a dropped type). Note for later: a sub-national value such as `US-CBP` or a
  lowercase `us` would fail the `US` filter, because the match is exact after a comma split.
- `mac_range` is dropped unconditionally in both modules (SAR-18), so the section 7.5 "expand if 256 or
  fewer" text is not exercised; the code comment says this is deliberate.
- Determinism: two runs over the same DB are byte-identical apart from timestamps for all four files.
  ```
  $ python3 r6_determinism.py
  argus_export.csv identical modulo timestamps: True
  argus_export.json identical modulo timestamps: True
  argus_export_high_confidence.json identical modulo timestamps: True
  coverage_report.md identical modulo timestamps: True
  std record_count 12 source 6 sum(dropped) 1 ssid {'surviving_ssid_rows': 2, 'substring_records': 9, 'split_expansions': 7, 'nocase_deduped': 0}
  ```
- `_reconcile` halts on a missing, extra or differently binned row id, and the MAC-611 gate halts on
  exact duplicate wire keys (shown in F1's `oui pair` line).
- The shipped feeds equal a replay of the shipped CSV through the current code (R0).

## Could not check

- Anything needing `db/argus.db` or `raw/`: superseded rows (the CSV holds active rows only), the
  behavioral_signatures source rows (201 per METHODOLOGY 5.5), and whether the committed
  `extraction_outputs/mac45/coverage_matrix_report.json` matches the canonical DB.
- Lynceus-side matching behaviour (case sensitivity of OUI and manufacturer-id matching). ASSUMED unknown.

## Open questions

1. Baseline differs by one test (1345 / 148 here vs 1346 / 147 stated); probably the root-only skip
   above. Worth confirming on a non-root run.
2. F2: should the 33 uppercase OUIs (ids 35570 to 35635) and id 39539 be normalised by a migration, and
   should the exporter halt on non-canonical forms from then on?
3. F1: is a NOCASE collision between two vendors a halt (like MAC-611) or a keep-the-best merge?
4. Unverified data observation, outside this review's scope: shipped id 22830 is `oui 50:6f:9a`
   labelled `drone`. That OUI is, to my knowledge, the Wi-Fi Alliance's, which would make it a
   false-alarm risk. I did not check this against any registry (no third-party requests were made).

## Proposed changelog line

None needed for a review with no code change. If F2 is fixed: "Export: identifiers are case-normalised
before matching and hashing; 33 OUI patterns change to lowercase and get new argus_record_id values."

## Lines touched

One new file: `reports/export-pipeline-review.md`. No other file changed.

## Appendix A: reproduction scripts

Each script lives in one scratch directory next to `harness.py` and is run with `python3 <name>` from there.
`harness.py` hardcodes the clone path `/home/user/argus-db`; change `REPO` for another checkout.

### harness.py

```python
"""Shared harness: temp DB from db/schema.sql, coverage matrix, real export run()."""
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

REPO = Path("/home/user/argus-db")
sys.path.insert(0, str(REPO))

from db.init_db import init_db  # noqa: E402
from db.validation import coverage_matrix as cm  # noqa: E402
from db.validation import export_lynceus as el  # noqa: E402


def make_db(rows):
    d = Path(tempfile.mkdtemp())
    db = d / "t.db"
    init_db(db)
    con = sqlite3.connect(db)
    for r in rows:
        r = dict(r)
        r.setdefault("source_url", "https://example.org/src")
        r.setdefault("geographic_scope", "US")
        r.setdefault("manufacturer", "Acme")
        cols = ",".join(r)
        con.execute(f"INSERT INTO identifiers ({cols}) VALUES ({','.join('?' * len(r))})",
                    list(r.values()))
    con.commit()
    con.close()
    return d, db


def run_pipeline(rows):
    d, db = make_db(rows)
    conn = cm._connect(db)
    report = cm.run_coverage_matrix(conn)
    conn.close()
    out = d / "mac45"
    out.mkdir()
    (out / "coverage_matrix.md").write_text(cm.report_to_markdown(report))
    (out / "coverage_matrix_report.json").write_text(
        json.dumps(cm.report_to_dict(report), indent=2, default=str))
    exp = d / "exports"
    summary = el.run(db_path=db, exports_dir=exp,
                     coverage_matrix_report_path=out / "coverage_matrix_report.json",
                     coverage_matrix_md_path=out / "coverage_matrix.md")
    std = json.loads((exp / "argus_export.json").read_text())
    high = json.loads((exp / "argus_export_high_confidence.json").read_text())
    return report, summary, std, high, exp
```

### r0_shipped_replay.py

```python
"""R0: replay the shipped CSV (all active rows) through the real classifier and
compare with the shipped JSON feeds."""
import csv, io, json, sys
sys.path.insert(0, "/home/user/argus-db")
from db.validation import export_lynceus as el
E = "/home/user/argus-db/exports/"
txt = open(E + "argus_export.csv", encoding="utf-8").read().split("\n", 1)[1]
rows = []
for r in csv.DictReader(io.StringIO(txt)):
    rows.append(el.ActiveRow(id=int(r["id"]), identifier=r["identifier"], identifier_type=r["identifier_type"],
        device_category=r["device_category"], manufacturer=r["manufacturer"] or None, model=r["model"] or None,
        confidence=int(r["confidence"]) if r["confidence"] else None, source_type=r["source_type"],
        source_url=r["source_url"], source_excerpt=None, notes=None,
        geographic_scope=r["geographic_scope"] or None, first_seen=None, last_verified=None))
for label, thr, pi, ex in [("argus_export.json", 30, False, False), ("argus_export_high_confidence.json", 70, True, True)]:
    assign = {}
    for r in rows:
        b, _ = el._classify_row(r, confidence_threshold=thr, apply_pi_self_exclude=pi, apply_excluded_source_type=ex)
        if b: assign[str(r.id)] = b
    payload, _ = el._build_export(rows=rows, file_label=label, confidence_threshold=thr, apply_pi_self_exclude=pi,
        schema_version=35, argus_run_id="x", exported_at="x", expected_drop_assignments=assign,
        apply_excluded_source_type=ex)
    shipped = json.load(open(E + label))
    a = {json.dumps(e, sort_keys=True) for e in payload["entries"]}
    s = {json.dumps(e, sort_keys=True) for e in shipped["entries"]}
    print(label, "replay", len(a), "shipped", len(s), "only_replay", len(a - s), "only_shipped", len(s - a))
    print("  bins equal:", payload["_meta"]["dropped_in_export"] == shipped["_meta"]["dropped_in_export"],
          " source_record_count shipped", shipped["_meta"]["source_record_count"], "replay", len(rows))
    for x in sorted(a - s)[:5]: print("  +", x)
    for x in sorted(s - a)[:5]: print("  -", x)
```

### r1_nocase_dedup.py

```python
"""R1: cross-row NOCASE ssid dedup keeps the lowest id, not the better row,
and silently collapses a category contradiction the MAC-611 gate halts on."""
from harness import run_pipeline, el
rows = [
    dict(id=1, identifier="(?i)^watchguard[_-]?.*", identifier_type="ssid_pattern",
         device_category="cctv_camera", manufacturer="Generic Camera Co",
         confidence=40, source_type="inferred"),
    dict(id=2, identifier="(?i)^WatchGuard.*", identifier_type="ssid_pattern",
         device_category="body_cam", manufacturer="Motorola Solutions (WatchGuard)",
         confidence=90, source_type="manufacturer_doc"),
]
_, _, std, high, _ = run_pipeline(rows)
print("standard entries:", std["entries"])
print("standard ssid_pattern_emission:", std["_meta"]["ssid_pattern_emission"])
print("high entries:", high["entries"])
# Same contradiction on a non-ssid type halts:
try:
    run_pipeline([
        dict(id=1, identifier="aa:bb:cc", identifier_type="oui", device_category="cctv_camera",
             manufacturer="Generic Camera Co", confidence=40, source_type="inferred"),
        dict(id=2, identifier="aa:bb:cc", identifier_type="oui", device_category="body_cam",
             manufacturer="Motorola Solutions (WatchGuard)", confidence=90, source_type="manufacturer_doc"),
    ])
    print("oui pair: no halt")
except el.Halt as e:
    print("oui pair: Halt:", str(e).splitlines()[0][:160])
```

### r2_case_normalisation.py

```python
"""R2: identifiers are not case-normalised before export; the duplicate
wire-key gate, Pi self-exclude, generic-UUID suppression and SAR-10 all
compare exact strings."""
from harness import run_pipeline, el
from db.export.argus_record_id import argus_record_id
rows = [
    dict(id=1, identifier="60:C7:98", identifier_type="oui", device_category="drone",
         manufacturer="DJI", confidence=85, source_type="manufacturer_doc"),
    dict(id=2, identifier="60:c7:98", identifier_type="oui", device_category="cctv_camera",
         manufacturer="OtherCo", confidence=85, source_type="manufacturer_doc"),
    dict(id=3, identifier="0000FFFF-0000-1000-8000-00805F9B34FB", identifier_type="ble_service_uuid",
         device_category="body_cam", manufacturer="Motorola Solutions", confidence=90, source_type="manufacturer_app"),
    dict(id=4, identifier="B8-27-EB", identifier_type="oui", device_category="hacking_tool",
         manufacturer="Raspberry Pi", confidence=90, source_type="manufacturer_doc"),
    dict(id=5, identifier="0x0e29", identifier_type="ble_company_id", device_category="hacking_tool",
         manufacturer="Flipper Devices Inc.", confidence=85, source_type="primary_registry"),
    dict(id=6, identifier="0x0E29", identifier_type="ble_manufacturer_id", device_category="cctv_camera",
         manufacturer="Flipper Devices Inc.", confidence=85, source_type="primary_registry"),
]
_, _, std, high, _ = run_pipeline(rows)
for e in high["entries"]:
    print("high:", e)
print("high dropped generic_reserved_uuid:", high["_meta"]["dropped_in_export"]["generic_reserved_uuid"],
      " self_exclude_oui:", high["_meta"]["dropped_in_export"]["self_exclude_oui"])
print("SAR-10 of canonical lowercase oui|60:c7:98 =", argus_record_id("oui", "60:c7:98"),
      " of shipped-form oui|60:C7:98 =", argus_record_id("oui", "60:C7:98"))
```

### r3_ssid_quantifiers.py

```python
"""R3: a quantifier that makes the preceding char or group optional is
ignored; the emitted substring then misses SSIDs the pattern matches."""
import re
from harness import el
cases = [
    ("(?i)^axon-?cam", "AxonCam_01"),          # `-?` optional char kept as mandatory
    ("(?i)^flir(one)?cam", "FLIRoneCam"),      # optional group skipped, literals joined
    ("(?i)^dash(cam)*pro", "DashPro-77"),      # `*` group rendered as mandatory
    ("(?i)^body(cam){0,1}x", "BODYX-1"),       # `{0,1}` group rendered as mandatory
    ("(?i)^(axon|getac)?bodycam", "BodyCam-9"),# optional leading alternation split
]
for pat, ssid in cases:
    stems = el._ssid_pattern_to_substring(pat)
    regex_hit = bool(re.search(pat, ssid))
    feed_hit = bool(stems) and any(s.lower() in ssid.lower() for s in stems)
    print(f"{pat!r:28} stems={stems}  ssid={ssid!r} regex_match={regex_hit} feed_match={feed_hit}")
```

### r4_fp_verifier_drift.py

```python
"""R4: scripts/fp_magnet_verify.py claims a byte-mirror of the shipped
converter but has drifted; its gates check a different substring set."""
import contextlib, csv, io, sys
from harness import make_db, el, REPO
sys.path.insert(0, str(REPO / "scripts"))
import fp_magnet_verify as fv

# (1) live patterns: shipped converter vs verifier replica
txt = (REPO / "exports/argus_export.csv").read_text(encoding="utf-8").split("\n", 1)[1]
live = [r["identifier"] for r in csv.DictReader(io.StringIO(txt)) if r["identifier_type"] == "ssid_pattern"]
diff = [(p, el._ssid_pattern_to_substring(p), fv._ssid_pattern_to_substring(p)) for p in live
        if el._ssid_pattern_to_substring(p) != fv._ssid_pattern_to_substring(p)]
print(f"live ssid_pattern rows: {len(live)}, converter outputs differ on {len(diff)}")
for p, a, b in diff[:4]:
    print(f"  {p!r}\n    shipped : {a}\n    verifier: {b}")

# (2) a row whose shipped substring hits a listed SEVERE FP, yet the verifier exits 0
pat = "(?i)^bad[_-]?penguin"
print("shipped stems :", el._ssid_pattern_to_substring(pat))
print("verifier stems:", fv._ssid_pattern_to_substring(pat))
print("shipped hits 'Bad_penguin':", any(s.lower() in "bad_penguin" for s in el._ssid_pattern_to_substring(pat)))
# temp DB = the 47 live ssid_pattern values (as shipped in the CSV) plus this one row
_, db = make_db([dict(identifier=p, identifier_type="ssid_pattern", device_category="hacking_tool",
                      confidence=75, source_type="crowdsourced") for p in live + [pat]])
fv.DB_PATH = db
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = fv.main()
out = buf.getvalue()
print("fp_magnet_verify.main() exit code:", rc)
print("  line for Bad_penguin:", [l.strip() for l in out.splitlines() if "Bad_penguin" in l])
print("  last banner:", [l for l in out.splitlines() if "GATES PASSED" in l])
```

### r5_behavioral.py

```python
"""R5: behavioral_signatures exporter. NULL confidence (allowed by the schema
CHECK) crashes with TypeError instead of binning; two NULL-generation rows
that the UNIQUE constraint allows collide on argus_record_id."""
import sqlite3, tempfile
from pathlib import Path
from harness import init_db, REPO
from db.validation import export_behavioral_signatures as eb

def db_with(rows):
    d = Path(tempfile.mkdtemp()); p = d / "t.db"; init_db(p)
    con = sqlite3.connect(p)
    for r in rows:
        con.execute("INSERT INTO behavioral_signatures (signature_name, cellular_generation, threshold_json,"
                    " source_id, confidence, device_category) VALUES (?,?,?,?,?,?)", r)
    con.commit(); con.close(); return d, p

d, p = db_with([("Identity Request", "4G", None, 1, 80, "imsi_catcher"),
                ("Null cipher", "2G", None, 1, None, "imsi_catcher")])
print("schema accepted NULL confidence row")
try:
    eb.run(p, output_path=d / "out.json")
    print("run ok")
except Exception as e:
    print("run raised", type(e).__name__, e)

d, p = db_with([("Identity Request", None, None, 1, 80, "imsi_catcher"),
                ("Identity Request", None, '{"x":1}', 1, 85, "imsi_catcher")])
print("schema accepted two (name, source, NULL) rows despite UNIQUE 3-tuple")
try:
    eb.run(p, output_path=d / "out.json")
    print("run ok")
except eb.Halt as e:
    print("run Halt:", e)
```

### r6_determinism.py

```python
"""R6: two runs over the same DB are byte-identical apart from exported_at."""
import json, re, shutil, sqlite3, tempfile
from pathlib import Path
from harness import make_db, cm, el
rows = [
    dict(identifier="(?i)^(hail|king|queen)storm[_-]?.*", identifier_type="ssid_pattern", device_category="imsi_catcher", confidence=75, source_type="crowdsourced"),
    dict(identifier="(?i)^arlo[_-]?(cam|pro).*", identifier_type="ssid_pattern", device_category="cctv_camera", confidence=75, source_type="crowdsourced"),
    dict(identifier="aa:bb:cc", identifier_type="oui", device_category="alpr", confidence=90, source_type="manufacturer_doc", geographic_scope="global"),
    dict(identifier="aa:bb:cc:dd:ee:ff", identifier_type="mac", device_category="alpr", confidence=None, source_type="crowdsourced"),
    dict(identifier="12345678-1234-1234-1234-123456789abc", identifier_type="ble_uuid", device_category="body_cam", confidence=85, source_type="manufacturer_app", geographic_scope=None),
    dict(identifier="b8:27:eb", identifier_type="oui", device_category="hacking_tool", confidence=90, source_type="manufacturer_doc"),
]
d, db = make_db(rows)
conn = cm._connect(db); rep = cm.run_coverage_matrix(conn); conn.close()
(d / "m").mkdir()
(d / "m/coverage_matrix.md").write_text(cm.report_to_markdown(rep))
(d / "m/coverage_matrix_report.json").write_text(json.dumps(cm.report_to_dict(rep), indent=2, default=str))
snaps = []
for i in range(2):
    out = d / f"e{i}"
    el.run(db_path=db, exports_dir=out, coverage_matrix_report_path=d / "m/coverage_matrix_report.json",
           coverage_matrix_md_path=d / "m/coverage_matrix.md")
    snaps.append({f.name: re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", "TS", f.read_text()) for f in sorted(out.iterdir())})
for name in snaps[0]:
    print(name, "identical modulo timestamps:", snaps[0][name] == snaps[1][name])
std = json.loads((d / "e0/argus_export.json").read_text())
m = std["_meta"]
print("std record_count", m["record_count"], "source", m["source_record_count"], "sum(dropped)", sum(m["dropped_in_export"].values()), "ssid", m["ssid_pattern_emission"])
```

### r7_long_vendor.py

```python
"""R7: over-80-char description fallback (bible 7.5 says "{category} device")."""
from harness import el
r = el.ActiveRow(id=1, identifier="aa:bb:cc", identifier_type="oui", device_category="imsi_catcher",
                 manufacturer="V" * 70, model=None, confidence=90, source_type="official", source_url="u",
                 source_excerpt=None, notes=None, geographic_scope="US", first_seen=None, last_verified=None)
print(repr(el._format_description(r)))
```

### survey_shipped.py

```python
"""Survey of the shipped exports: identifier format, live pattern quantifiers,
long-vendor fallback, and verifier coverage of the shipped substring set."""
import csv, io, json, re, sys, collections
from harness import el, REPO
sys.path.insert(0, str(REPO / "scripts"))
import fp_magnet_verify as fv
E = REPO / "exports"
rows = list(csv.DictReader(io.StringIO((E / "argus_export.csv").read_text(encoding="utf-8").split("\n", 1)[1])))
H = r"[0-9a-f]"
canon = {"mac": rf"^{H}{{2}}(:{H}{{2}}){{5}}$", "bssid": rf"^{H}{{2}}(:{H}{{2}}){{5}}$", "oui": rf"^{H}{{2}}(:{H}{{2}}){{2}}$",
         "ble_uuid": rf"^{H}{{8}}-{H}{{4}}-{H}{{4}}-{H}{{4}}-{H}{{12}}$", "ble_service_uuid": rf"^{H}{{8}}-{H}{{4}}-{H}{{4}}-{H}{{4}}-{H}{{12}}$",
         "ble_service": rf"^{H}{{8}}-{H}{{4}}-{H}{{4}}-{H}{{4}}-{H}{{12}}$", "ble_manufacturer_id": r"^0x[0-9A-F]{4}$", "ble_company_id": r"^0x[0-9A-F]{4}$"}
bad = collections.defaultdict(list)
for r in rows:
    p = canon.get(r["identifier_type"])
    if p and not re.match(p, r["identifier"]):
        bad[r["identifier_type"]].append((r["id"], r["identifier"]))
print("1. non-canonical identifiers in active rows:")
for k, v in bad.items():
    print(f"   {k}: {len(v)}  ids {v[0][0]}..{v[-1][0]}  dash-form: {sum('-' in x for _, x in v if k in ('oui','mac','bssid'))}  sample {v[:3]}")
low = {(r["identifier_type"], r["identifier"].lower()) for r in rows}
print("   lowercase twins of the uppercase OUIs:", sum(1 for _, x in bad["oui"] if any(r["identifier"] == x.lower() and r["identifier_type"] == "oui" for r in rows)))
std = json.loads((E / "argus_export.json").read_text())["entries"]
up = [e["pattern"] for e in std if e["pattern_type"] == "oui" and e["pattern"] != e["pattern"].lower()]
print("   uppercase oui patterns in argus_export.json:", len(up), up[:5])
print("   non-uppercase manufacturer-id patterns shipped:", [e for e in std if e["pattern_type"] == "ble_manufacturer_id" and e["pattern"] != "0x" + e["pattern"][2:].upper()])
ssid = [r for r in rows if r["identifier_type"] == "ssid_pattern"]
print("2. live ssid_pattern values with an optional quantifier after a literal or group:")
q = re.compile(r"(?<![\(\.\]])[?*]|\{0")
for r in ssid:
    s = r["identifier"].replace("(?i)", "")
    if q.search(s):
        print("  ", r["id"], repr(r["identifier"]), "->", el._ssid_pattern_to_substring(r["identifier"]))
print("   scanned", len(ssid))
byl = collections.defaultdict(set)
for r in ssid:
    for s in el._ssid_pattern_to_substring(r["identifier"]) or []:
        byl[s.lower()].add(r["id"])
print("   lowercase substrings produced by 2+ rows:", {k: v for k, v in byl.items() if len(v) > 1})
lf = [r for r in rows if r["manufacturer"].strip() and r["description"] == "Unattributed identifier"]
print("3. long-vendor fallback rows:", len(lf), "categories", collections.Counter(r["device_category"] for r in lf))
shipped = {e["pattern"] for e in std if e["pattern_type"] == "ssid_pattern"}
ver = {s for r in ssid for s in (fv._ssid_pattern_to_substring(r["identifier"]) or [])}
print("4. shipped ssid substrings:", len(shipped), " verifier set:", len(ver), " shipped but never examined by verifier:", len(shipped - ver))
```

## Appendix B: full output of every script (2026-12-22, commit 0796a69)

```
$ python3 r0_shipped_replay.py
argus_export.json replay 1035 shipped 1035 only_replay 0 only_shipped 0
  bins equal: True  source_record_count shipped 45773 replay 45773
argus_export_high_confidence.json replay 504 shipped 504 only_replay 0 only_shipped 0
  bins equal: True  source_record_count shipped 45773 replay 45773

$ python3 r1_nocase_dedup.py
standard entries: [{'pattern': 'watchguard', 'pattern_type': 'ssid_pattern', 'description': 'Generic Camera Co cctv_camera', 'argus_record_id': '08ff0e5d007ee93e'}]
standard ssid_pattern_emission: {'surviving_ssid_rows': 2, 'substring_records': 1, 'split_expansions': 0, 'nocase_deduped': 1}
high entries: [{'pattern': 'WatchGuard', 'pattern_type': 'ssid_pattern', 'description': 'Motorola Solutions (WatchGuard) body_cam', 'argus_record_id': '0ee73bdf0e5efbd0'}]
oui pair: Halt: HALT duplicate_emitted_key (MAC-611/argus_export.json): 1 duplicate emitted-key groups; 1 redundant entries; 1 CATEGORY_CONTRADICTION. The gate HALTS and never 

$ python3 r2_case_normalisation.py
high: {'pattern': '0x0e29', 'pattern_type': 'ble_manufacturer_id', 'description': 'Flipper Devices Inc. hacking_tool', 'argus_record_id': '0c274938e9d51cc7'}
high: {'pattern': 'B8-27-EB', 'pattern_type': 'oui', 'description': 'Raspberry Pi hacking_tool', 'argus_record_id': '33865342027231ac'}
high: {'pattern': '0x0E29', 'pattern_type': 'ble_manufacturer_id', 'description': 'Flipper Devices Inc. cctv_camera', 'argus_record_id': '33a66576815de397'}
high: {'pattern': '60:C7:98', 'pattern_type': 'oui', 'description': 'DJI drone', 'argus_record_id': '915f443b472700e1'}
high: {'pattern': '60:c7:98', 'pattern_type': 'oui', 'description': 'OtherCo cctv_camera', 'argus_record_id': 'a5ec8a89bd0b40c5'}
high: {'pattern': '0000FFFF-0000-1000-8000-00805F9B34FB', 'pattern_type': 'ble_uuid', 'description': 'Motorola Solutions body_cam', 'argus_record_id': 'a805af6f8c6c0073'}
high dropped generic_reserved_uuid: 0  self_exclude_oui: 0
SAR-10 of canonical lowercase oui|60:c7:98 = a5ec8a89bd0b40c5  of shipped-form oui|60:C7:98 = 915f443b472700e1

$ python3 r3_ssid_quantifiers.py
'(?i)^axon-?cam'             stems=['axon-']  ssid='AxonCam_01' regex_match=True feed_match=False
'(?i)^flir(one)?cam'         stems=['flircam']  ssid='FLIRoneCam' regex_match=True feed_match=False
'(?i)^dash(cam)*pro'         stems=['dashcam']  ssid='DashPro-77' regex_match=True feed_match=False
'(?i)^body(cam){0,1}x'       stems=['bodycam']  ssid='BODYX-1' regex_match=True feed_match=False
'(?i)^(axon|getac)?bodycam'  stems=['axon', 'getac']  ssid='BodyCam-9' regex_match=True feed_match=False

$ python3 r4_fp_verifier_drift.py
live ssid_pattern rows: 47, converter outputs differ on 4
  'autel[-_]?(evo|robotics).*'
    shipped : ['autelevo', 'autelrobotics', 'autel-evo', 'autel-robotics', 'autel_evo', 'autel_robotics']
    verifier: ['autelevo', 'autelrobotics']
  '(?i)^wyze[_-]?(cam|doorbell|setup).*'
    shipped : ['wyzecam', 'wyzedoorbell', 'wyzesetup', 'wyze_cam', 'wyze_doorbell', 'wyze_setup', 'wyze-cam', 'wyze-doorbell', 'wyze-setup']
    verifier: ['wyzecam', 'wyzedoorbell', 'wyzesetup']
  '(?i)^arlo[_-]?(cam|pro|ultra|setup).*'
    shipped : ['arlocam', 'arlopro', 'arloultra', 'arlosetup', 'arlo_cam', 'arlo_pro', 'arlo_ultra', 'arlo_setup', 'arlo-cam', 'arlo-pro', 'arlo-ultra', 'arlo-setup']
    verifier: ['arlocam', 'arlopro', 'arloultra', 'arlosetup']
  '(?i)^eufy[_-]?(cam|doorbell|security).*'
    shipped : ['eufycam', 'eufydoorbell', 'eufysecurity', 'eufy_cam', 'eufy_doorbell', 'eufy_security', 'eufy-cam', 'eufy-doorbell', 'eufy-security']
    verifier: ['eufycam', 'eufydoorbell', 'eufysecurity']
shipped stems : ['badpenguin', 'bad_penguin', 'bad-penguin']
verifier stems: ['badpenguin']
shipped hits 'Bad_penguin': True
fp_magnet_verify.main() exit code: 0
  line for Bad_penguin: ['ok    [Penguin  ]  Bad_penguin']
  last banner: ['=== ALL THREE GATES PASSED ===']

$ python3 r5_behavioral.py
schema accepted NULL confidence row
run raised TypeError int() argument must be a string, a bytes-like object or a real number, not 'NoneType'
schema accepted two (name, source, NULL) rows despite UNIQUE 3-tuple
run Halt: argus_record_id collision detected: 299658b36537f8cc for signature_name='Identity Request' [em dash] violates CP18 UNIQUE 3-tuple stability.

$ python3 r6_determinism.py
argus_export.csv identical modulo timestamps: True
argus_export.json identical modulo timestamps: True
argus_export_high_confidence.json identical modulo timestamps: True
coverage_report.md identical modulo timestamps: True
std record_count 12 source 6 sum(dropped) 1 ssid {'surviving_ssid_rows': 2, 'substring_records': 9, 'split_expansions': 7, 'nocase_deduped': 0}

$ python3 r7_long_vendor.py
'Unattributed identifier'

$ python3 survey_shipped.py
1. non-canonical identifiers in active rows:
   oui: 33  ids 35570..35635  dash-form: 0  sample [('35570', '60:C7:98'), ('35571', 'B4:A3:82'), ('35572', '44:19:B6')]
   ble_company_id: 1  ids 39539..39539  dash-form: 0  sample [('39539', '0x0e29')]
   lowercase twins of the uppercase OUIs: 0
   uppercase oui patterns in argus_export.json: 33 ['48:27:EA', 'B0:A7:32', '00:14:3E', 'C4:2F:90', '3C:71:BF']
   non-uppercase manufacturer-id patterns shipped: [{'pattern': '0x0e29', 'pattern_type': 'ble_manufacturer_id', 'description': 'Flipper Devices Inc. hacking_tool', 'argus_record_id': '0c274938e9d51cc7'}]
2. live ssid_pattern values with an optional quantifier after a literal or group:
   44719 '(?i)^ufed[_-]?(touch|4pc|ultimate|premium)?.*' -> ['ufed']
   scanned 47
   lowercase substrings produced by 2+ rows: {}
3. long-vendor fallback rows: 31 categories Counter({'unknown': 31})
4. shipped ssid substrings: 78  verifier set: 60  shipped but never examined by verifier: 24
```

## Final test run

`python3 -m pytest tests/ -q -p no:cacheprovider` on the branch with this report added:
`1345 passed, 148 skipped in 100.13s`, identical to the unchanged baseline. All skips are missing
`db/argus.db`, missing `raw/` artifacts, staged migration 0061, Playwright not installed, or the
root-only skip.

