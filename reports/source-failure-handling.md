# Source failure handling: usaspending, council_minutes, fcc_id, deflock

Branch: `claude/source-failure-handling`, cut from origin/main at 0796a69.

## Summary

I added `tests/test_source_failures.py`, which has 57 tests. Each module's
network call goes through a fake `urllib.request.urlopen`, and `time.sleep`
is stubbed out. Each test builds its own temporary database from
`db/schema.sql`. The tests cover a timeout, HTTP 429, HTTP 500, an empty body,
HTML in place of JSON or CSV, a truncated body, a failure on the second
request after the first one worked, and an exception during staging.

Against the unchanged modules, 14 of the 57 tests failed. That exposed three
defects:

1. **All four modules: a staging exception committed a half-written batch.**
   The `except` branch wrote a `failed` run row and then called
   `conn.commit()`. That commit also saved the DELETE of the last good batch,
   every row already inserted, and the source upsert with
   `last_status='ok'`. In the FCC test, a fault on row 1001 left the first
   1000 new rows in `fcc_grantees` with the source marked `ok`. In the other
   three modules, the last good batch was deleted and nothing replaced it.
2. **USAspending reuse mode staged an interrupted fetch as complete.** If a
   fetch failed on page 2, page 1 stayed on disk with `hasNext=true`. A run
   with `--raw-subdir` on that directory treated the missing page 2 as the
   end of the vendor's results, staged page 1 alone and reported `ok`.
3. **Council minutes reported `ok` for a partial sweep.** The docstring says
   a non-200 or undecodable response for one (client, vendor) pair stages
   zero for that pair and the rest of the sweep goes on. That is deliberate,
   and I kept it. But the run and the source still reported `ok`, and a 200
   response with an unreadable body (empty, HTML, truncated JSON, or JSON
   that is not an array) was not added to `fetch_failures` and did not count
   toward `errors`.

## What changed

- `usaspending.py`, `council_minutes.py`, `fcc_id.py`, `deflock.py`: added
  `_record_failed_run()`. On a staging or parse exception it rolls back the
  transaction, which undoes the DELETE, the partial inserts and the source
  upsert. It then sets `sources.last_status='failed'` and writes a `failed`
  `extraction_runs` row with `errors=1`, and the exception is raised again.
  The last good batch and the source notes that describe it, such as
  `content_sha256`, stay as they were. If no source row existed before the
  run, it inserts one through the module's existing `_upsert_source`. The
  arguments to `_upsert_source` are now collected in a `source_kwargs` dict,
  so the success path and the failure path pass the same values.
- `usaspending.py` reuse mode: if a page reports `hasNext=true` and the next
  page file is missing (below `PAGE_CAP`), it now raises `RuntimeError`
  ("incomplete raw dir ...") and does not stage.
- `council_minutes.py`: `FetchStats` has a new `parse_error` field. It is set
  when a 200 response fails to decode or decodes to something that is not a
  JSON array. Those pairs now go into `fetch_failures` with the parse error
  attached, so they count toward `errors`. When `fetch_failures` is not
  empty, the run status and `sources.last_status` are `partial` instead of
  `ok`. `_upsert_source` takes a `last_status` keyword that defaults to
  `"ok"`. The successful pairs are still staged and a failed pair still
  stages zero, as the docstring describes.

I made no other behavior changes.

## Module, failure and outcome, before and after

"Kept" means the rows from the last good run are still in the table exactly,
with no extra rows. All failure tests start from a database that already
holds one good run.

| Module | Failure | Before | After |
|---|---|---|---|
| usaspending | timeout, 429, 500 (page 1 or page 2) | raises before any DB write; rows kept; no run row | same (tested) |
| usaspending | empty, HTML, truncated JSON (page 1 or page 2) | raises "returned non-JSON"; rows kept; no run row | same (tested) |
| usaspending | page 2 fails after page 1, then fresh re-run | re-run stages all rows once | same (tested) |
| usaspending | reuse of raw dir missing page 2 (page 1 says hasNext) | stages page 1 only, run `ok`, page 2 rows dropped | raises; rows kept |
| usaspending | staging exception | last good batch deleted and committed; run `failed`; source `ok` | rolled back; rows kept; run `failed`; source `failed` |
| usaspending | staging exception on first ever run | no rows; source `ok` | no rows; source `failed` |
| usaspending | one timeout then success | retried once, rows staged | same (tested) |
| council_minutes | timeout (first or second request) | raises after one retry; rows kept; no run row | same (tested) |
| council_minutes | 429 or 500 on second pair | pair stages zero (documented); run `ok`; source `ok`; in fetch_failures | pair stages zero; run `partial`; source `partial`; errors=1 |
| council_minutes | empty, HTML, truncated, non-array JSON on second pair | pair stages zero; run `ok`; NOT in fetch_failures; errors=0 | pair stages zero; run `partial`; source `partial`; in fetch_failures with parse_error; errors=1 |
| council_minutes | re-run after recovery | full set, no duplicates | same, run and source back to `ok` |
| council_minutes | staging exception | last good batch deleted and committed; source `ok` | rolled back; rows kept; run `failed`; source `failed` |
| fcc_id | timeout, 429, 500 | raises before any DB write; rows kept; source `ok` | same (tested) |
| fcc_id | empty body, HTML body | raises ValueError; rows kept; run `failed`; source `ok` with the bad body's hash in notes | rows kept; run `failed`; source `failed`; notes keep the good hash |
| fcc_id | truncated CSV, cut mid-row | cut row skipped, rest staged, run `ok` | unchanged; open question 5 |
| fcc_id | second request | not applicable: one bulk request | not applicable |
| fcc_id | staging exception after a 1000-row batch | 1000 rows of the failed run committed; source `ok` | rolled back; rows kept; run `failed`; source `failed` |
| deflock | timeout, 429, 500, empty, HTML, truncated on index, tile 1 or tile 2 | raises before any DB write; rows kept; source `ok` | same (tested) |
| deflock | tile 2 fails, then fresh re-run | re-run stages all rows once | same (tested) |
| deflock | staging exception | last good batch deleted and committed; source `ok` | rolled back; rows kept; run `failed`; source `failed` |

What is verified and what is assumed: every row above comes from a test I
ran. The fakes are my assumptions about what the upstream services send:
`HTTPError` with the status code, `URLError(socket.timeout)` for a
connection timeout, and a plain `TimeoutError` for a read timeout in the
council retry test. I did not capture any real upstream error response,
because this task forbids network requests.

## Test-first evidence

I wrote the tests first and ran them against the unchanged modules:

```
$ python3 -m pytest tests/test_source_failures.py -q -p no:cacheprovider
13 failed, 43 passed in 5.28s
```

Later I added a `json_object_body` case. I confirmed that it fails when the
non-array branch is removed (`1 failed, 56 deselected`). I then ran the
final test file against the original modules (the four modules stashed, the
tests kept):

```
14 failed, 43 passed in 5.52s
FAILED ...test_council_bad_response_for_one_pair_is_partial_not_ok[empty_body]
FAILED ...test_council_bad_response_for_one_pair_is_partial_not_ok[html_body]
FAILED ...test_council_bad_response_for_one_pair_is_partial_not_ok[http_429]
FAILED ...test_council_bad_response_for_one_pair_is_partial_not_ok[http_500]
FAILED ...test_council_bad_response_for_one_pair_is_partial_not_ok[json_object_body]
FAILED ...test_council_bad_response_for_one_pair_is_partial_not_ok[truncated_body]
FAILED ...test_council_staging_exception_rolls_back_and_marks_failed
FAILED ...test_deflock_staging_exception_rolls_back_and_marks_failed
FAILED ...test_fcc_staging_exception_after_a_flushed_batch_rolls_back
FAILED ...test_fcc_unparseable_body_fails_run_and_source_keeps_last_good_rows[empty_body]
FAILED ...test_fcc_unparseable_body_fails_run_and_source_keeps_last_good_rows[html_body]
FAILED ...test_usaspending_reuse_of_raw_dir_cut_off_after_page_1_fails
FAILED ...test_usaspending_staging_exception_on_first_ever_run_leaves_no_rows
FAILED ...test_usaspending_staging_exception_rolls_back_and_marks_failed
```

The failure messages before the fix included:

```
Failed: DID NOT RAISE RuntimeError                       (usaspending reuse)
AssertionError: assert [] == [...CONT_AWD_A1, ...]       (usaspending staging: rows deleted)
AssertionError: assert 'ok' == 'partial'                 (council 429/500)
AssertionError: assert [] == ['Axon Enterprise']         (council HTML/empty/truncated not in fetch_failures)
Left contains 997 more items, first extra item: 'G00003' (fcc: 1000 half-written rows committed)
AssertionError: assert [] == ['1', '2', '3']             (deflock staging: rows deleted)
```

After the fix: `57 passed in 6.25s`.

## Commands run

```
$ git fetch origin && git fetch --unshallow
$ git checkout -b claude/source-failure-handling origin/main
$ python3 --version
Python 3.13.18
$ python3 -m pip install --require-hashes -r .github/requirements/test.txt

# Baseline, unchanged tree
$ python3 -m pytest tests/ -q
1345 passed, 148 skipped in 66.70s (0:01:06)

# After the change
$ python3 -m pytest tests/ -q
1402 passed, 148 skipped in 76.05s (0:01:16)

$ python3 -m pip install --require-hashes -r .github/requirements/lint.txt
$ git ls-files '*.py' | xargs ruff check --select E9,F63,F7,F82 --no-cache
All checks passed!
$ ruff check --select E9,F63,F7,F82 --no-cache tests/test_source_failures.py
All checks passed!
```

**Baseline difference.** The setup facts give 1346 passed and 147 skipped.
On this clone of 0796a69 with Python 3.13.18, the unchanged tree gave 1345
passed and 148 skipped. One test that passed when the facts were measured
skipped here. I did not find out which one. The new totals are exactly the
baseline plus the 57 new tests (1345 + 57 = 1402), with the same 148 skips.

## Risk

Low to medium.

- Low: the rollback only runs on paths that already raised. A successful
  run behaves exactly as before, except in council minutes.
- Medium for council minutes: a sweep with any failed pair now records
  `status='partial'` and `sources.last_status='partial'` instead of `ok`. I
  found no code in the repo that reads `last_status` or filters
  `extraction_runs.status = 'ok'` for these sources. The schema comment on
  `extraction_runs.status` already lists `partial`. `sources.last_status` is
  free TEXT with no CHECK constraint. Tooling outside the repo could still
  depend on `ok`.
- The USAspending reuse change can make an old interrupted raw directory
  fail to load where it used to load silently. That is the intended effect.

## Lines touched

From `git diff --numstat`:

| File | Added | Removed |
|---|---|---|
| db/sources/council_minutes.py | 62 | 14 |
| db/sources/deflock.py | 42 | 10 |
| db/sources/fcc_id.py | 42 | 10 |
| db/sources/usaspending.py | 53 | 10 |
| tests/test_source_failures.py (new) | 729 | 0 |

## Not checked

- `db/argus.db` and `raw/` are not published. I could not check whether
  existing `extraction_runs` or `sources` rows were written by the faulty
  failure path, or replay a real raw directory through reuse mode.
- I did not use any real upstream error bodies or headers (see "What is
  verified and what is assumed").

## Open questions (behavior left unchanged)

1. **Fetch failures leave no trace in the database.** In all four modules a
   timeout or HTTP error before staging raises with no `extraction_runs`
   row, and `sources.last_status` keeps the previous `ok`. The last good
   data is preserved, which is right. Should the failure also be recorded
   as a `failed` run? No docstring says, so I left it.
2. **USAspending reuse with a vendor that has no page files at all.** If a
   fetch died between vendors, or the vendor list changed after the raw
   directory was written, reuse mode stages zero for that vendor and
   reports `ok`. Requiring `manifest_step2.json`, which is written only
   after every vendor is fetched, would catch the first case. I could not
   confirm that older raw directories have that manifest.
3. **Council reuse mode is documented as "best-effort".** A missing or
   undecodable file stages zero and is not flagged. A body saved from a 429
   or 500 is read back with `http_status=0`, so a reuse of a failed fetch's
   directory reports `ok`.
4. **Council minutes deletes a failed pair's previous rows.** Staging runs
   `DELETE ... WHERE source_id = ?` for the whole source, so the last good
   rows for a pair that failed this run are dropped until the next good
   run. The `partial` status now makes this visible. Should a failed pair
   keep its last good rows?
5. **FCC truncated CSV.** `parse_grantees` skips a row whose field count is
   wrong, so a download cut off mid-row loses one row and still reports
   `ok` with `errors=0`. A test records this current behavior. Should
   skipped rows count as errors or make the run `partial`? That depends on
   whether the real 50,153-row snapshot already has malformed rows, which I
   could not check without `raw/`.
6. **Retry coverage differs.** `fcc_id._fetch` and `deflock._fetch` retry
   only `URLError`. A read timeout that surfaces as a bare `TimeoutError` is
   not retried, while USAspending and council minutes retry it. No module
   honors `Retry-After` on a 429.
7. **USAspending leaves partial raw directories.** A failed fresh fetch
   leaves page files with no manifest under `raw/sam_gov/<ts>/`. Nothing
   marks that directory as incomplete apart from the missing manifest.

## Proposed changelog line

> Source ingests (USAspending, council minutes, FCC grantees, DeFlock) now
> roll back a failed stage, so the last good batch is kept and the run and
> source are marked failed. Council minutes marks a sweep with any failed
> vendor query as partial instead of ok. USAspending reuse mode refuses a
> raw directory that was cut off between pages.
