# Schema docs refresh: DATA_DICTIONARY, SETUP, METHODOLOGY

Branch `claude/schema-docs-refresh`, cut from `origin/main` at `0796a69`. Run date 2026-12-22.

Files changed: `docs/engineering/DATA_DICTIONARY.md`, `docs/engineering/SETUP.md`, `docs/engineering/METHODOLOGY.md`, and this report. Nothing else.

Risk level: **low**. Documentation only; no code, test, export or migration file touched. The full suite and the section-anchor gate give the same result before and after.

Lines touched (`git diff --numstat` against `0796a69`, docs only): DATA_DICTIONARY.md +102 / -51, METHODOLOGY.md +9 / -9, SETUP.md +13 / -9.

## Baseline differs from the stated one (recorded before any edit)

Unchanged tree, `python3 -m pytest tests/ -q`: **1345 passed, 148 skipped, 0 failed** (about 65 s), not the stated 1346 / 147. The one extra skip is `tests/test_measurement_fingerprint.py:352`, reason "root bypasses the permission bit": this container runs as root. Verified with `-rs` on a clean worktree of `origin/main`. Not a code difference.

Environment: Python 3.13.18; clone was shallow and was unshallowed with `git fetch --unshallow origin`; test tools installed with `python3 -m pip install --require-hashes -r .github/requirements/test.txt`.

## What changed

### DATA_DICTIONARY.md

Schema facts (verified against `db/schema.sql`):

- Current schema_version now says **35** (TL;DR, Scope, §3, §4.13, §5 intro). The old v1.6.5 TL;DR text is kept but now labelled as a dated record (schema_version 31, 2026-06-06).
- `device_category` 17 to **20** values (adds `bluetooth_tracker`, `smart_lock`, `smart_home_hub`) in the §4.1 and §4.10 column rows, the §4.10 intro, `manufacturers.primary_category`, and §5.2.
- Added the missing `identifiers.severity` column row (CP39, migration 0031).
- §3 column counts: `identifiers` 17 to 18, `manufacturers` 7 to 10, `procurement_records` 14 to 15.
- `fcc_citation_deferred_queue.created_at` NOT NULL corrected from "no" to "yes".
- `sources.url` marked UNIQUE; `sources` index line said "Unique on (name)", which is wrong: the unique key is `url`.
- `sources.source_type` and `procurement_records.source_type` rows said `identifiers.source_type` has 10 values; it has 13 since migration 0029.
- `manufacturers.id` said it is the FK target of `procurement_records.manufacturer_id`, a column that does not exist. `extraction_runs.id` listed `behavioral_signatures.extraction_run_id`, which does not exist.
- Index paragraphs corrected for `identifiers` (no partial active-set index, no `manufacturer` or `(source_type, confidence)` index existed), `raw_observations` (no `promoted_identifier_id` index; the idempotency index is a partial unique index), `manufacturers`, `fcc_grantees` (5 to 6; `(country, state)` and `(date_received)`), `wigle_anchor_priority` (`(priority_tier, intra_tier_rank)`). Added the missing index paragraph for `source_reclassifications`.
- §3.5 relationship summary: added six FKs that were missing (now 23 of 23).
- §4.13 ledger: added rows 31 to 35 with `applied_at` from `db/schema.sql`, fixed row 27's `applied_at`, and added a footnote that rows 34 and 35 are data-only (`0043_...`, `0045_...`) so version number and file number diverge from row 34 on.
- `manufacturers.aliases`: one sentence noting the RFC 4180 style quoting from ledger rows 34 and 35, taken from the headers of migrations 0043 and 0045.
- New §5.11 (`severity`), §5.12 (`query_default`), §5.13 (`sources.tier`) and §5.14, a snippet that prints every CHECK enum from `db/schema.sql` with no database, so readers do not depend on numbers copied into prose.

Export facts (re-measured from `exports/argus_export.csv`, meta `schema_version=35, exported_at=2026-12-17T23:55:09Z, record_count=45773`):

- `source_url`: 43,126 rows / 865 non-public became 45,773 / **935** (44,838 `http(s)`; `argus-internal://` 3 to 73). The "all non-public rows are `manufacturer_app`" statement is no longer true: 865 are `manufacturer_app`, 70 are `manufacturer_doc` (`product_family_codename`, `argus-internal://wave_h_pre_v1/...`). Updated the scope and consumer guidance to match. Each figure is dated to the export and the existing snippet is the stated way to get the current count.
- `confidence` blanks: still 174 blank and 262 zero; the row total is now dated to the 2026-12-17 export.
- `argus_record_id`: 45,743 distinct over 45,773 rows; still 15 shared ids covering 45 rows, same histogram, surplus still 30. Expected-output line updated and dated.
- `id` column: "unique across all 43,126 CSV rows" became "unique across every CSV row" with the snippet as the count source.

Left as dated history on purpose: the §3.4.1 row-count table (registered as Class C in `scripts/check_doc_anchors.py`; I only added "2026-05-29 snapshot; current is 35" to its `schema_version` cell), the v1.6.2 "Last refresh anchor" paragraph, the per-migration detail paragraphs, and all DB-only counts (they need the unpublished database).

### SETUP.md

- Opening paragraph no longer says "Verified against schema_version=30"; it states 35 and says DB row counts below are dated snapshots.
- §3.1 `behavioral_signatures` "live count at HEAD = 201" is now dated to the v1.6.2 snapshot.
- §6: removed the stale "v1.7.0: 983 / 501 / 132 / 43,088" parenthetical and pointed at the §3 snippet instead.
- §7: the `.venv/` with pytest 9.0.3 does not exist. Replaced with the hashed install command, the unshallow note and `python3 -m pytest tests/ -q`; "expect 0 failed" plus a dated measurement instead of pinned totals. The old v1.6.5 "522 passed, 2 skipped" paragraph is kept and labelled as a dated record.
- §10: migration file count 62 to 63 with the counting command; the 41,890 / 41,508 totals are now dated to v1.6.2 with a pointer to the export for the current active count.
- Footnote: says which blocks are v1.6.2 snapshots and that the schema itself is now 35.
- The §3.1 expected-output block and the §6 v1.6.2 table are Class C historical records and were not changed.

### METHODOLOGY.md

- §7.2 disclosed exception: 865 to 935 with the same breakdown as above, dated to the export; heading no longer carries a number (no in-repo link pointed at the old heading slug; checked with grep). "§5 band for `manufacturer_app`" became "for their `source_type`" because 70 rows are `manufacturer_doc`. Consumer guidance corrected (excluding `manufacturer_app` no longer removes every non-public value).
- No methodology rule or confidence band was changed.

## Places that claim every row binds to `raw_observations`

Not rewritten, per instructions. Line numbers are in the files as committed on this branch.

- `docs/engineering/DATA_DICTIONARY.md:52`: "Every row is an identifier-to-attribution binding promoted from `raw_observations` per the promotion-gate hard rule."
- `docs/engineering/DATA_DICTIONARY.md:213`: "each row still binds to `raw_observations` per the promotion gate." (the 935 non-public rows)
- `docs/engineering/DATA_DICTIONARY.md:248`: "Every promoted `identifiers` row is anchored to one or more `raw_observations` rows."
- `docs/engineering/METHODOLOGY.md:365`: "Every active `identifiers` row in Argus is anchored to one or more rows in `raw_observations`"
- `docs/engineering/METHODOLOGY.md:367`: "A row in `identifiers` can always be reconstructed from its `raw_observations` lineage"
- `docs/engineering/METHODOLOGY.md:405`: "each row still binds to a `raw_observations` row, and no identifier here was synthesized."
- Related but weaker, listed for completeness: `docs/engineering/METHODOLOGY.md:55` (provenance gate: every live row "carries traceable provenance"; names `source_url` and `source_excerpt`, not `raw_observations`).
- `docs/engineering/SETUP.md`: no occurrence.

## Policy contradictions found (listed, not changed)

1. `METHODOLOGY.md:494` says the migrations and source loaders "deterministically reproduce the live database" and that tagged DB releases are downloadable from GitHub Releases. SETUP.md §3.1, §4 and §5 say no route in the repository reproduces the populated database, that migrations from 0034 on cannot replay on an empty database, and that the DB is not distributed.
2. `METHODOLOGY.md:381` to `385` state the §7.2 rule as applying to every `raw_observations` row; 841 raw rows (DB figure, v1.8.1 epoch, not re-measured) and 935 exported rows do not meet it. Already disclosed in the text; the rule wording itself is unchanged.
3. `DATA_DICTIONARY.md` §1 source-of-truth precedence puts `db/argus.db` first and the migrations second. The DB is unpublished and SETUP.md §4 says the migrations are history, not a rebuild route; `db/schema.sql` (generated from the DB) is the only readable tier-1 proxy. The precedence list does not mention it.
4. `SETUP.md` §10 says migration numbering is "sequential". Numbers 0046, 0047, 0050, 0053, 0056, 0058, 0061, 0062, 0063 have no file in `db/migrations/` (`_drafts/` exists). Not changed; it is a convention statement.

Checked and not a contradiction: the 99 operational confidence cap. Highest `confidence` in the shipped CSV is 99; no row is 100.

## Commands run, with real output

Schema comparison (the DONE condition). Script reproduced at the end of this report; run from the repo root.

```
$ python3 compare_schema_docs.py
FKs: schema.sql 23, §3.5 23
schema.sql: 15 tables, 15 CHECK IN-lists, schema_version 35
doc §4: 15 tables, 206 column rows
0 difference(s)
```

Before my edits the same script reported 25 differences on its first pass; after fixing two parser false positives in the script it reported 17, all real (missing `severity`, 17 vs 20 categories, three column counts, the `created_at` NOT NULL, two stale "10 values" mentions, the schema_version 31 claim), plus 6 missing FKs once the FK check was added. Now 0.

Export re-measurement:

```
$ python3 measure_exports.py
# meta: schema_version=35, exported_at=2026-12-17T23:55:09Z, record_count=45773, confidence_threshold=0
rows 45773
  44838  http(s)
    660  wave_i_aggregate://
    188  apkcombo
     73  argus-internal://
     12  APK extract
      2  manufacturer_app://
non-public 935 pct 2.0
non-public source_type Counter({'manufacturer_app': 865, 'manufacturer_doc': 70})
manufacturer_app rows 1131 with http 266
confidence blank 174 zero 262 blank with http 174
distinct argus_record_id 45743 shared ids 15 rows covered 45 hist {2: 8, 3: 2, 4: 3, 5: 1, 6: 1}
id column distinct 45773
```

Migration file count: `ls db/migrations/*.sql | wc -l` printed `63`.

Ledger: `grep 'INSERT INTO schema_version' db/schema.sql` shows versions 1 to 35; version 35 is `0045_mac580_alias_suffix_completion`.

Which migrations register a ledger row (case-insensitive grep for `INSERT ... INTO schema_version` in files 0034 onward): only 0043 and 0045 have a real statement; 0052 matches only in a comment that itself says schema_version tops out at 35.

Prose dash gate, before and after:

```
$ python3 scripts/check_prose_dashes.py --list     # rc=1 both times, output byte-identical
CHANGELOG.md:108: U+2014 ...
CHANGELOG.md:159: U+2014 ...
CHANGELOG.md:161: U+2014 ...
CHANGELOG.md:163: U+2014 ...
```

`diff` of the before and after listings: identical. All four hits are pre-existing and in CHANGELOG.md, which I do not own. No hit in any of my three files before or after. Added lines in my diff contain no em or en dash except the existing U+2014 placeholder in the Default column carried on the 9 table rows I rewrote (same 9 cells removed; the gate's raw-value carve-out skips them).

Section anchors: `python3 scripts/check_section_anchors.py` printed `RESOLVED: 628   UNRESOLVED: 7` both on the stashed (clean) tree and on my edits. All 7 unresolved cites are in CHANGELOG.md, BIBLE_AMENDMENTS.md, PROJECT_BIBLE.md and a script; none in my files.

`python3 scripts/check_doc_anchors.py` cannot run here: it opens `db/argus.db` and fails with `sqlite3.OperationalError: unable to open database file`. Its registry names only Class C (skipped) sites in my files.

Full suite after edits: `python3 -m pytest tests/ -q` printed `1345 passed, 148 skipped in 62.92s`, exit 0. Same as the unchanged baseline.

## Verified vs assumed

- Verified from `db/schema.sql`: every table, column, type, NOT NULL, default, CHECK enum, FK and index statement I changed.
- Verified from `exports/`: every export count I changed.
- Assumed from the export contract (DATA_DICTIONARY §6.3, METHODOLOGY §5): that the 45,773 CSV rows are exactly the active identifiers. The JSON meta `source_record_count` is also 45,773, but confirming against `superseded_by IS NULL` needs the database.
- Taken from migration file headers, not re-derived: the descriptions of `bluetooth_tracker`, `smart_lock`, `smart_home_hub` (0032, 0033) and the alias quoting change (0043, 0045), and the `desktop-software static analysis` description of the 70 `manufacturer_doc` rows (0065 header).

## Could not check (needs the unpublished database or raw/)

- Any live row count: the §3.4.1 table, `severity='high'` counts, `network_surveillance` counts, `raw_observations` 148,427 / 841, `extraction_runs`, `sources`, `manufacturers`. All left as dated snapshots.
- Whether `db/schema.sql` still matches the canonical DB (`tests/test_init_db.py` skips without it).
- `scripts/check_doc_anchors.py` Class A settling.
- The `raw_observations` binding claim itself (owner has measured it).

## Open questions

1. The pending migration that adds 14 rows will move the CSV totals (45,773) quoted in DATA_DICTIONARY §4.1 and METHODOLOGY §7.2. They are dated to the 2026-12-17 export and each sits next to a snippet that prints the current figure, so they will read as dated rather than wrong. Do you want them removed entirely instead?
2. README.md (not mine) still has 865 and 43,126 in places, and line 182 quotes 45,809 active. Worth a separate pass.
3. Should DATA_DICTIONARY §1 precedence name `db/schema.sql` explicitly? That is a policy wording change, so I left it.
4. `METHODOLOGY.md:494` (reproducibility and "downloadable" DB releases): owner decision.

## Proposed CHANGELOG line (not applied)

```
- docs: DATA_DICTIONARY, SETUP and METHODOLOGY brought in line with schema_version 35 and the 2026-12-17 export: device_category 20 values, identifiers.severity documented, column counts, indexes and foreign keys corrected against db/schema.sql, source_url exception re-measured (935 non-public of 45,773), test instructions updated.
```

## Appendix: comparison script (`compare_schema_docs.py`)

```python
"""Compare DATA_DICTIONARY.md column tables and enum rosters with db/schema.sql."""
import re, sqlite3, sys
from pathlib import Path

DOC = Path("docs/engineering/DATA_DICTIONARY.md").read_text()
SQL = Path("db/schema.sql").read_text()
con = sqlite3.connect(":memory:")
con.executescript(SQL)

def schema_tables():
    out = {}
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        out[name] = {r[1]: r for r in con.execute(f'PRAGMA table_info("{name}")')}
    return out

def strip_sql_comments(s):
    return re.sub(r"--[^\n]*", "", s)

def schema_enums():
    """(table, column) -> set of CHECK IN-list literals."""
    enums = {}
    for name, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type='table'"):
        body = strip_sql_comments(sql)
        for m in re.finditer(r"(\w+)\s+IN\s*\(([^()]*)\)", body):
            col, lits = m.group(1), m.group(2)
            vals = re.findall(r"'([^']*)'|(\d+)", lits)
            enums[(name, col)] = {a or b for a, b in vals}
    return enums

diffs = []
tables = schema_tables()
enums = schema_enums()

# 1. Section 4 column tables.
sections = re.split(r"^### §4\.\d+\. ", DOC, flags=re.M)[1:]
doc_tables = {}
for sec in sections:
    tname = re.match(r"`(\w+)`", sec).group(1)
    sec = sec.split("\n## ")[0]
    cols = {}
    for line in sec.splitlines():
        m = re.match(r"\| `(\w+)` \| (\w+) \| ([^|]+) \| ([^|]+) \|", line)
        if m:
            cols[m.group(1)] = (m.group(2), m.group(3).strip(), m.group(4).strip())
    doc_tables[tname] = cols

for t in sorted(set(tables) | set(doc_tables)):
    if t not in doc_tables: diffs.append(f"table {t}: in schema.sql, no §4 section"); continue
    if t not in tables: diffs.append(f"table {t}: in doc, not in schema.sql"); continue
    s, d = tables[t], doc_tables[t]
    for c in sorted(set(s) - set(d)): diffs.append(f"{t}.{c}: column in schema.sql, missing from doc")
    for c in sorted(set(d) - set(s)): diffs.append(f"{t}.{c}: column in doc, not in schema.sql")
    for c in sorted(set(s) & set(d)):
        cid, name, typ, notnull, dflt, pk = s[c]
        dtyp, dnn, ddef = d[c]
        if dtyp.upper() != typ.upper(): diffs.append(f"{t}.{c}: type doc={dtyp} schema={typ}")
        doc_nn = dnn.startswith("yes")
        sch_nn = bool(notnull) or bool(pk)
        if doc_nn != sch_nn: diffs.append(f"{t}.{c}: NOT NULL doc={dnn} schema notnull={notnull} pk={pk}")
        # default
        dd = ddef.strip("`")
        if dflt is None:
            ok = dd in ("NULL", "\u2014", "autoincrement") or (pk and dd == "\u2014")
            if not ok and not (dd == "\u2014"): diffs.append(f"{t}.{c}: default doc={ddef} schema=None")
            if dd == "NULL" and notnull: diffs.append(f"{t}.{c}: default doc=NULL but NOT NULL")
        else:
            norm = lambda x: x.replace("(", "").replace(")", "").replace("'", "").replace("`", "").strip().lower()
            if norm(dd) != norm(dflt): diffs.append(f"{t}.{c}: default doc={ddef} schema={dflt}")
    # documented column count in §3
    m = re.search(rf"\*\*:`{t}`\*\*:[^\n]*?(\d+) columns", DOC)
    if m and int(m.group(1)) != len(s): diffs.append(f"{t}: §3 says {m.group(1)} columns, schema has {len(s)}")
    if not m: diffs.append(f"{t}: no column count in §3")

# 2. Enum rosters. For each schema enum, find the doc's §4 column row and check each value is
#    named and the stated count (if any) matches.
def backticked(text): return set(re.findall(r"`([^`]+)`", text)) | set(re.findall(r"'([^']+)'", text))
for (t, c), vals in sorted(enums.items()):
    if t not in doc_tables or c not in doc_tables[t]:
        diffs.append(f"enum {t}.{c}: no doc row"); continue
    row = next(l for l in DOC.split("### §4.")[[i for i, s in enumerate(DOC.split('### §4.')) if s.split('`')[1:2] == [t]][0]].splitlines() if l.startswith(f"| `{c}` |"))
    named = backticked(row)
    missing = {v for v in vals if v not in named and not v.isdigit()}
    if missing: diffs.append(f"enum {t}.{c}: values in schema.sql not named in §4 row: {sorted(missing)}")
    for m in re.finditer(r"\b(\d+)\s+(?:non-NULL\s+)?values", row.replace("**", "")):
        if int(m.group(1)) != len(vals): diffs.append(f"enum {t}.{c}: §4 row states {m.group(1)} values, schema has {len(vals)}")

# 3. Section 5 rosters: heading "### §5.N. `t.c` ... : N values", body up to the next heading.
s5 = DOC[DOC.index("## §5."):DOC.index("## §6.")]
for part in re.split(r"^### ", s5, flags=re.M)[1:]:
    head, _, body = part.partition("\n")
    targets = re.findall(r"`(\w+)\.(\w+)`", head)
    cnt = re.search(r": (\d+)", head)
    for t, c in targets:
        if (t, c) not in enums: continue
        vals = enums[(t, c)]
        if t == "wigle_anchor_priority": continue
        if cnt and int(cnt.group(1)) != len(vals):
            diffs.append(f"§5 {t}.{c}: heading says {cnt.group(1)}, schema has {len(vals)}")
        named = backticked(body.split("Forward-codified")[0])
        missing = sorted(vals - named)
        if missing: diffs.append(f"§5 {t}.{c}: values in schema.sql not listed: {missing}")
        tok = {v for v in named if re.fullmatch(r"[A-Za-z0-9_\-.]+", v) and "." not in v.strip(".")}
        extra = sorted(tok - vals - {"NULL"})
        if extra: diffs.append(f"§5 {t}.{c}: listed but not in schema.sql: {extra}")
    if not targets: pass

# 3b. Section 3.5 relationship summary vs PRAGMA foreign_key_list.
block = DOC[DOC.index("### §3.5"):DOC.index("## §4.")]
doc_fk = set(re.findall(r"^(\w+)\.(\w+)\s+→ (\w+)\.(\w+)", block, flags=re.M))
sch_fk = set()
for t in tables:
    for row in con.execute(f'PRAGMA foreign_key_list("{t}")'):
        sch_fk.add((t, row[3], row[2], row[4]))
for fk in sorted(sch_fk - doc_fk): diffs.append(f"FK {fk[0]}.{fk[1]} -> {fk[2]}.{fk[3]}: in schema.sql, missing from §3.5")
for fk in sorted(doc_fk - sch_fk): diffs.append(f"FK {fk[0]}.{fk[1]} -> {fk[2]}.{fk[3]}: in §3.5, not in schema.sql")
print(f"FKs: schema.sql {len(sch_fk)}, §3.5 {len(doc_fk)}")

# 4. Schema version claims.
ver = con.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
for m in re.finditer(r"[Cc]urrent schema_version: \*\*(\d+)\*\*", DOC):
    if int(m.group(1)) != ver: diffs.append(f"current schema_version claim {m.group(1)} != {ver}")

print(f"schema.sql: {len(tables)} tables, {len(enums)} CHECK IN-lists, schema_version {ver}")
print(f"doc §4: {len(doc_tables)} tables, {sum(len(v) for v in doc_tables.values())} column rows")
for d in diffs: print("DIFF", d)
print(f"{len(diffs)} difference(s)")
sys.exit(1 if diffs else 0)
```

## Appendix: export measurement script (`measure_exports.py`)

```python
import csv, collections
with open("exports/argus_export.csv", newline="") as fh:
    meta = fh.readline().strip()
    rows = list(csv.DictReader(fh))
print(meta)
print("rows", len(rows))
def form(u):
    if u.startswith(("http://", "https://")):     return "http(s)"
    for p in ("wave_i_aggregate://", "argus-internal://",
              "manufacturer_app://", "apkcombo", "APK extract"):
        if u.startswith(p):                       return p
    return "UNEXPECTED: " + u[:40]
c = collections.Counter(form(r["source_url"]) for r in rows)
for k, n in c.most_common(): print(f"{n:>7}  {k}")
nonpub = [r for r in rows if form(r["source_url"]) != "http(s)"]
print("non-public", len(nonpub), "pct", round(100*len(nonpub)/len(rows),1))
print("non-public source_type", collections.Counter(r["source_type"] for r in nonpub))
ma = [r for r in rows if r["source_type"]=="manufacturer_app"]
print("manufacturer_app rows", len(ma), "with http", sum(form(r["source_url"])=="http(s)" for r in ma))
print("confidence blank", sum(r["confidence"]=="" for r in rows), "zero", sum(r["confidence"]=="0" for r in rows),
      "blank with http", sum(r["confidence"]=="" and form(r["source_url"])=="http(s)" for r in rows))
ids = collections.Counter(r["argus_record_id"] for r in rows)
shared = {k:v for k,v in ids.items() if v>1}
print("distinct argus_record_id", len(ids), "shared ids", len(shared), "rows covered", sum(shared.values()),
      "hist", dict(sorted(collections.Counter(shared.values()).items())))
print("id column distinct", len({r["id"] for r in rows}))
```
