# argus_cli.py validate: implementation report

Branch: `claude/cli-validate`, cut from origin/main at `0796a69`.

## Baseline before any change

Measured on an unchanged worktree of `0796a69` (full history, test tools
installed from `.github/requirements/test.txt`):

```
$ python3 -m pytest tests/ -q
1345 passed, 148 skipped in 59.41s
```

This differs from the stated baseline (1346 passed, 147 skipped) by one test
moving from passed to skipped. I did not chase which one; the run had no
failures. Note that the suite took about one minute here, not five.

## What changed

`argus_cli.py validate` was a stub that printed "not implemented" and exited 2.
It now runs offline, read-only checks from PROJECT_BIBLE.md section 7.4:

| Check | Rule source | What it does |
|---|---|---|
| required_fields | DATA_DICTIONARY 4.1 NOT NULL columns | `identifier`, `identifier_type`, `device_category`, `source_url`, `source_type` must be non-blank |
| format | METHODOLOGY 6.1 and 4.2, DATA_DICTIONARY 4.1 | per-type pattern for `mac`, `bssid`, `oui`, `mac_range`, the four BLE UUID types, `ble_manufacturer_id`, `ble_company_id`, `firmware_sha256_hash`, `icao_24bit_address`, `imei_tac`. Every other type is counted and listed as "not checked" |
| known_fake | PROJECT_BIBLE 7.3 list | applied to `mac`, `bssid`, `oui`, case-insensitive, OUIs at the 3-octet level |
| confidence | METHODOLOGY 5 and 5.1 | integer on the 0..99 operational scale, inside the band for its `source_type` |

Documented exceptions honored by the confidence check:

* Blank confidence is "unscored" (DATA_DICTIONARY 4.1). Counted on its own
  line, not failed.
* `primary_registry` may go above 85, up to 95, when `notes` carries the
  documented `cross_source_corroboration` marker (METHODOLOGY 5.1 and 5.3,
  DATA_DICTIONARY 4.1).
* A row noted `lab_bit_set` may sit below its band floor at confidence 40 or
  lower (PROJECT_BIBLE 7.3 LAA cap).
* `vendor_controlled_hostname` (75..99), `vendor_cloud_endpoint_url`
  (80..97) and `vendor_controlled_hostname_deprecated` (80..87) are checked
  against the CP29 ladder in METHODOLOGY 11.2 instead of the source band.
  Which rung of the ladder a row is on cannot be told from the export, so
  only the whole-ladder range is checked.

Source selection reuses `_resolve_source`, so `--source auto|db|exports`,
`--db-path` and `--exports-dir` behave exactly as for `status` and `query`.
The DB path reads active rows (`superseded_by IS NULL`), matching what the
export carries.

Output: a count per check, then every failing row by id with its reason, in
id order. A new `validate --limit N` option caps the listing and always
prints how many rows were left out. Exit 0 clean, 1 rows fail, 2 could not
run (missing DB or export, missing required columns, unreadable file).

`export` stays a stub.

Files: `argus_cli.py`, `tests/test_argus_cli_status.py` (the stub test now
covers `export` only), `tests/test_argus_cli_validate.py` (new), this report.

## Tests

Written first and seen failing against the stub (109 of 109 failed), then
the implementation. A further 10 CP29 ladder tests were written and seen
failing before that exception was added.

Every check has a fixture with one bad row. I also ran a mutation pass:
each check, and each exception, was disabled in turn and the validate tests
re-run. Every mutation was caught:

```
required_fields: 5 failed     format: 16 failed       known_fake: 27 failed
confidence: 27 failed         scale: 2 failed         unknown_source: 1 failed
corroboration_marker: 2       laa_cap: 1              laa_exception: 1
unscored: 1                   oui_fmt: 2              mask: 1
monotonic: 2                  rfc_ipv6: 2             oui_fakes: 6
limit_msg: 1
```

Final full suite on the branch:

```
$ python3 -m pytest tests/ -q
1463 passed, 148 skipped in 53.68s
```

(1345 baseline, minus 1 removed `validate` stub case, plus 119 new.)

Lint:

```
$ git ls-files '*.py' | xargs ruff check --select E9,F63,F7,F82 --no-cache
All checks passed!
```

## Real output on the shipped export

Bare clone, no `db/argus.db`:

```
$ python3 argus_cli.py validate ; echo exit=$?
argus_cli: canonical DB not found, reading shipped exports/ instead (see docs/engineering/SETUP.md).
argus_cli: (looked for .../db/argus.db; pass --source db to require it, --source exports to silence this.)
Argus validate: shipped exports (.../exports/argus_export.csv)
Rows checked: 45773

Checks (rows failing each check):
  required_fields: 0 failed of 45773 (identifier, identifier_type, device_category, source_url, source_type)
  format: 65 failed of 24217 checked; not checked: 21556 (no documented format for the type)
    vendor_controlled_hostname: 14777
    network_endpoint: 3812
    equipment_class_code: 651
    vendor_controlled_hostname_deprecated: 569
    drone_id_prefix: 427
    x509_cert_sha256_prefix: 255
    product_family_codename: 246
    fcc_grantee_code: 216
    firmware_branded_string: 142
    chipset_codename: 134
    ... (40 types listed in full by the command; 30 more lines omitted here)
  known_fake: 0 failed of 667 checked (types mac, bssid, oui)
  confidence: 3955 failed of 45599 scored
    unscored (blank, documented, not failed): 174
    primary_registry above 85 with corroboration marker: 15
    lab_bit_set cap: 0
    CP29 hostname ladder (METHODOLOGY 11.2): 12391

Failing rows: 4001
  id=413 confidence: confidence 90 is outside the primary_registry band 70..85; above 85 needs a cross_source_corroboration marker in notes
  ...
exit=1
```

The full listing is 4,020 reason lines for 4,001 rows (19 rows fail two
checks). It was printed in full; it is summarised below rather than pasted.

```
$ python3 argus_cli.py --source db validate ; echo exit=$?
argus_cli: database not found at .../db/argus.db. The canonical DB is not distributed; ...
exit=2
```

## What the failures mean

### Real data problems (the documents are clear)

| Rows | Finding | Example ids |
|---:|---|---|
| 33 | `oui` not lowercased (METHODOLOGY 6.1), e.g. `60:C7:98` | 35570, 35571 |
| 32 | `mac_range` without the `/N` mask METHODOLOGY 6.1 requires, e.g. `10:63:a3:1` | 467, 468, 469 |
| 262 | `vendor_controlled_hostname` / `vendor_cloud_endpoint_url` at confidence 0, `notes.fp_demoted=true`. METHODOLOGY 11 says these 262 were demoted via the supersession path, yet they are active rows in the export | 35306 |
| 80 | hostname-type rows from `manufacturer_app`, `inferred`, `manufacturer_doc` below the CP29 ladder floor | 44203, 42649 |
| 67 | `regulatory` below 80 (mostly `equipment_class_code` at 75, notes say "admit default per 8.2 floor") | 37038 |
| 53 | `manufacturer_doc` below 75 (mostly MAC-279 phase 6 rows) | 42681 |
| 16 | `judicial_filing` at 75, below its inherited 80 floor | 38429 |
| 62 | `crowdsourced` above 75 or below 50 with no exception recorded | 564, 35570 |
| 47 | `primary_registry` 86..95 with no corroboration record at all | 413, 6883 |
| 5 | `manufacturer_app` `ble_local_name` at 50, below 60 | 44613 |
| 2 | `official` at 85, below 90 | 44629, 44630 |

The known-fake list matched nothing; required fields are complete.

### Where the check may be stricter than the documents (owner decision)

1. **2,512 Certificate Transparency hostnames at `primary_registry` 70**
   (migration 0067). They sit inside the `primary_registry` band (70..85)
   but below the CP29 `vendor_controlled_hostname` floor of 75. The documents
   do not say which rule wins when both apply. The check applies the
   type-specific ladder. If the source band should win for these rows, they
   pass.
2. **748 `primary_registry` rows at 86..95** (747 of them `network_endpoint`
   at 95) record a "+5 8.3 cross-source" lift in `notes.confidence_history`,
   not in the documented `cross_source_corroboration` marker. The check only
   trusts the documented marker. If `confidence_history` should count, these
   pass.
3. **101 `crowdsourced` rows above 75 tagged CP39 / CP43.** DATA_DICTIONARY
   4.1 describes the CP39 Flock-hunt floor carve-out and the CP43 revert to
   85 for ids 22810 to 22828. Neither is stated as a band rule in
   METHODOLOGY 5, so the check does not encode them (it would mean
   hard-coding row ids). If they are meant as band exceptions, a documented
   rule is needed first.

Not checked at all, by design:

* 21,556 rows of 40 types with no clear documented format (listed by type in
  the output). `drone_id_prefix` and `x509_cert_sha256_prefix` are prefixes
  of variable length; `windows_installer_productcode_vendor_registered` has
  one non-GUID value and no documented format.
* The `manufacturer_app` sub-bands of METHODOLOGY 5.4 (only the 60..95 outer
  band is checked; mapping rows to sub-band classes is not documented in a
  checkable way).
* The RFC 7042 ranges are not cut down to the 3-octet OUI level, because
  their heads (`00:00:5e`, `02:00:5e`) are IANA's real OUI.
* Re-fetching `source_url`, manufacturer list match and duplicate checks
  (out of scope).

## Could not check

* No `db/argus.db`: the DB path is tested only against small synthetic
  SQLite files, never the real database. Superseded rows are invisible in
  the export.
* No `raw/`: nothing here needed it.

## Risk

Low. New code path only; `status`, `query` and `export` are untouched
except one help string (`--source` now names `validate`). No function was
renamed, so `fuzz/` imports are unaffected. Standard library only.

Lines touched (git diff --numstat): `argus_cli.py` +337 / -6,
`tests/test_argus_cli_status.py` +3 / -1,
`tests/test_argus_cli_validate.py` new (489 lines), this report.

## Open questions

1. Which rule wins for a `primary_registry` hostname: the source band (70
   floor) or the CP29 ladder (75 floor)? Decides 2,512 rows.
2. Should a cross-source lift recorded only in `confidence_history` satisfy
   the `primary_registry` above-85 rule? Decides 748 rows.
3. Are CP39 / CP43 crowdsourced lifts band exceptions? Decides 101 rows.
4. Should the 262 `fp_demoted` hostname rows be superseded, as METHODOLOGY
   11 describes, rather than shipped active at confidence 0?
5. PROJECT_BIBLE 8.2 says two sources at 70 corroborate to 85; METHODOLOGY
   5.2 says 75. The check follows METHODOLOGY.
6. The section-anchor gate (`scripts/check_section_anchors.py`) cannot
   resolve citations of METHODOLOGY subsection 11.2 because that heading is
   written `### §11.2:` with a colon. The code cites "§11, subsection 11.2"
   to stay green. Fixing the heading or the gate is outside this task.
7. The baseline differs from the stated one by one test (1345/148 vs
   1346/147).

## Proposed CHANGELOG line

> `argus_cli.py validate` is implemented: offline, read-only checks of
> identifier format, the known-fake list, confidence band and required
> fields over the canonical DB or the shipped export, with exit 0 / 1 / 2
> for clean / failing rows / could not run.
