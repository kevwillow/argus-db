# Source parser tests: ieee_oui, wireshark_manuf, eff_atlas

Branch: claude/source-parser-tests, based on origin/main at 0796a69.

## Baseline before any change

Command: `python3 -m pytest tests/ -q` on the unchanged checkout (Python 3.13.18, after `git fetch --unshallow`).

Real output: `1345 passed, 148 skipped in 74.68s`

This differs from the documented baseline (1346 passed, 147 skipped) by one test moving from passed to skipped. Assumed, not verified: the extra skip is `tests/test_measurement_fingerprint.py:352`, whose skip reason is "root bypasses the permission bit"; this session runs as root. No test failed.

## What changed

New file `tests/test_source_parsers.py` (106 tests, all offline). It covers:

* `ieee_oui.normalize_assignment`: the three docstring examples, leading zeros, whitespace, separators, empty input, non-hex letters.
* `ieee_oui.parse_csv`: normal MA-L, MA-M and MA-S rows, quoted commas and doubled quotes, empty address, blank and short rows, wrong digit count per block, non-hex assignment, Windows line endings, byte-order mark, non-UTF-8 bytes.
* `wireshark_manuf.normalize_address`: the three docstring examples, whitespace in the mask, dash separators, full-byte tails truncated for /28 and /36, too-short prefixes, unsupported and non-integer masks, non-hex letters.
* `wireshark_manuf.parse_manuf`: normal 2, 3 and 4 field lines, comments (including indented), blank lines, under-fielded lines, bad address and bad mask lines, Windows line endings, byte-order mark before a comment and before data, non-UTF-8 bytes.
* `eff_atlas.redact_pii`: empty input, the documented rank-plus-name shape for one and two word names, every rank token in `PII_RANK_TOKENS`, several people in one summary, ordinary equipment text left unchanged, rank tokens inside other words left unchanged. All names are invented.
* `eff_atlas.parse_atlas`: normal row, redaction applied on the row, quoted commas, blank, short and long rows, Windows line endings, byte-order mark, non-UTF-8 bytes, empty file, header divergence.
* `ingest()` for all three modules, run twice on the same `raw_subdir` against a temp database built from `db/schema.sql`. The second run leaves the `sources` count and the staged observation rows (compared column by column, ignoring ids, run ids and timestamps) unchanged.

Bug fixes, each with tests that failed first:

1. `ieee_oui.normalize_assignment` silently dropped letters outside 0-9a-f, so `28G6B9` became `28:6b:9` and `NOTHEX` became `e`. The docstring says only separators are dropped. It now returns an empty string for such input, which `parse_csv` already treats as a row to skip. Failing tests: `test_non_hex_digit_is_rejected_not_silently_dropped[28G6B9, ZZ6FB9, 286FBX, NOTHEX]`, `test_non_hex_assignment_skipped`.
2. `ieee_oui.parse_csv` accepted assignments of the wrong length for the block (for example 5 hex digits staged as an MA-L `oui`). The module docstring fixes MA-L at 24 bits, MA-M at 28 and MA-S at 36, and `parse_csv` says it skips rows that fail basic shape checks. It now skips and logs rows whose digit count is not 6, 7 or 9 for `ma_l`, `ma_m` or `ma_s`. Unknown block names are not checked. Failing tests: `test_wrong_length_for_block_skipped` (6 cases).
3. `wireshark_manuf.normalize_address` silently dropped letters outside 0-9a-f, so `0G:00:01:23` became the OUI `00:00:12`. The docstring says it raises ValueError on anything outside the documented shapes. It now raises, and `parse_manuf` skips the line as it already does for other bad addresses. Failing tests: `test_non_hex_digit_raises[0G:00:01:23, 00:00:01:ZZ, XY:00:00:01, 00:55:DA:0Z:00/28]`.
4. `eff_atlas.parse_atlas` raised "header divergence" on a file that starts with a UTF-8 byte-order mark, because the mark became part of the `AOSNUMBER` column name. It now decodes with `utf-8-sig`. Failing test: `TestParseAtlas::test_byte_order_mark`.

One test of mine was wrong on the first run and was corrected, not the code: `test_ieee_ingest_twice_adds_nothing` expected 5 staged rows but the fixture has 4 (2 MA-L, 1 MA-M, 1 MA-S).

## Commands run and real output

```
$ python3 -m pytest tests/test_source_parsers.py -q      # before fixes
17 failed, 89 passed in 0.62s
  (16 were the bugs above; 1 was my wrong row count, fixed in the test)

$ python3 -m pytest tests/test_source_parsers.py -q      # after fixes
106 passed in 0.39s

$ python3 -m pytest tests/ -q                             # full suite after fixes
1451 passed, 148 skipped in 68.16s

$ git ls-files '*.py' | xargs ruff check --select E9,F63,F7,F82 --no-cache
All checks passed!
```

1451 = 1345 baseline passes + 106 new tests. Skips are unchanged at 148.

## Risk

Low. The three runtime changes only reject or skip input that the documented formats do not allow, and only affect rows that were malformed. Verified: no existing test changed outcome. Not verified: the effect on the real IEEE, Wireshark and Atlas snapshots, because `raw/` and `db/argus.db` are not distributed. If a real snapshot contains a row of the wrong length or with a non-hex letter, that row will now be skipped with a warning instead of staged.

## Lines touched

```
db/sources/eff_atlas.py        +3  -1
db/sources/ieee_oui.py         +20 -0
db/sources/wireshark_manuf.py  +2  -0
tests/test_source_parsers.py   +562 (new)
```

## Behavior that looked odd but was left alone

* `ieee_oui.parse_csv` with a byte-order mark logs an "unexpected CSV header" warning; rows still parse correctly.
* `ieee_oui.parse_csv` always treats the first line as the header, so a file with no header loses its first data row.
* `ieee_oui` treats any non-alphanumeric character as a separator (for example `28/6F/B9` normalizes to `28:6f:b9`).
* `ieee_oui` rebuilds `raw_row` for the excerpt and only quotes fields that contain a comma or quote, so the excerpt is not always byte-identical to the source line.
* All three parsers replace non-UTF-8 bytes with U+FFFD rather than rejecting them.
* `wireshark_manuf.normalize_address` treats an address with no mask but more than three octets (for example `00:00:01:02`) as a 24-bit OUI and truncates it. In Wireshark's own notation an unmasked address may mean a full address. The module docstring does not cover this case, so I did not change it. Open question below.
* `wireshark_manuf.normalize_address` drops a non-zero low nibble of a /28 or /36 tail byte without a warning. The docstring says that nibble is always zero in the published file.
* `wireshark_manuf.parse_manuf` keeps a leading byte-order mark in `raw_address` and `raw_line` of the first data line. The normalized identifier is correct.
* `ingest()` in all three modules adds one `extraction_runs` row per run. That is a run log, so the re-run tests check `sources` and the observation tables, not `extraction_runs`.
* `eff_atlas` module docstring and `LICENSE_NOTE` say CC BY 4.0, but every staged row gets `license = 'CC-BY-NC-SA-4.0'` (comment cites migration 0016).

## Could not check

* Anything against the real data in `raw/` or the canonical `db/argus.db`; neither is published.

## Open questions

* Should an unmasked Wireshark address longer than three octets raise instead of being truncated to an OUI?
* Should `ieee_oui.parse_csv` strip a byte-order mark so the header check stops warning?

## Proposed changelog line

`Source parsers: IEEE OUI and Wireshark manuf ingest now skip assignments with non-hex letters or the wrong length for their block instead of staging a shifted identifier; EFF Atlas ingest accepts a CSV that starts with a UTF-8 byte-order mark. Adds offline tests for all three parsers.`
