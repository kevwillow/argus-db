# Tests for scripts/next_migration_slot.py

Branch: claude/migration-slot-tests, from origin/main at 0796a69.

## What changed

- tests/test_next_migration_slot.py (new, 56 tests, about 480 lines). Temp folders and invented
  text. The tool's ROOT, MIGRATIONS and DRAFTS globals are pointed at the temp tree. The last test
  runs the tool on the real repo.
- scripts/next_migration_slot.py: one line. `RESERVES` added to `SLOT_CONTEXT_RE`.

Cases covered: normal next number; a claim with no file yet; claim, echo and negative mentions
(echo and negative counts are checked, and the report line); a released slot (honored, wrong
anchor, unfenced, cross-lane, draft file refused, malformed, pragma in the body); a gap below the
highest file; two claims on one number (DISPUTED); two files on one number; drafts; exit codes
1, 2 and 4; ceiling and `--lookahead`; fence pragma; missing, empty and drafts-only inputs; a
non-UTF-8 doc. Regression tests: MAC-537/MAC-523 (claim in prose, no file), the "or higher"
ruling landing on a draft, and the MAC-674 three-lane gap case.

## The one script fix

The docstring's own CLAIM example is `"MAC-598 reserves `0047`"`. The scanner saw nothing in it,
because a bare 4-digit number only counts on a line with a context word (slot, migration,
CLAIMED, RESERVED ...) and "reserves" was not one. Tests for the docstring example failed first
(KeyError on the slot), then the one-word fix made them pass.

Effect on the real tree (before and after, `--verbose`): the only difference is slot 0047, which
went from `CONTESTED unresolved` to `CLAIMED MAC-598`, the exact holder the MAC-674 write-up says
must be named. The next free slot did not change (0071).

## Proof the tests bite (mutate, run, restore)

Each mutation was applied to the script alone, the new test file run, then the script restored
(diff against the saved copy was empty afterwards).

    M1 undo the reserves fix
      FAILED test_claim_mention_reserves
      FAILED test_regression_mac674_three_gap_claims_are_all_seen
      FAILED test_two_declarative_claims_make_the_slot_disputed
      FAILED test_disputed_slot_blocks_a_third_taker
      4 failed, 52 passed
    M2 floor the scan at the highest applied file (the MAC-674 bug)
      FAILED test_gap_below_highest_file_is_contested_not_history
      FAILED test_regression_mac674_three_gap_claims_are_all_seen
      2 failed, 54 passed
    M3 drop the echo signature "holds no slot yet"
      FAILED test_echo_mention_is_not_a_claim_and_is_counted
      1 failed, 55 passed
    M4 ignore draft files
      8 failed, 48 passed (draft, exit code and "or higher" regression tests)
    M5 let a release retract a file on disk
      FAILED test_release_can_never_retract_a_draft_file
      1 failed, 55 passed
    restored
      56 passed

M3 first survived: my echo test line also matched two other echo signatures. I rewrote the line to
carry only the one signature and the assertion to `(echoes, negatives) == (1, 0)`, and it then
failed as it should.

## Commands run

    python3 -m pytest tests/test_next_migration_slot.py -q      -> 56 passed
    python3 -m pytest tests/ -q                                 -> 2 failed, 1401 passed, 146 skipped
    python3 -m pytest tests/test_commit_cites.py tests/test_staged_paths.py -q
        on an untouched origin/main worktree                    -> the same 2 failed

The 2 failures are test_commit_cites.py::TestSubjectAnchors::test_every_ledger_anchor_at_head_is_unique
(six "ambiguous" docs(bible) subjects) and test_staged_paths.py::test_c4_positive_control_on_the_real_ceff54f_blob.
Both fail without my change, so the baseline here differs from the stated 1346 passed, 0 failed.
They look tied to rewritten history; I did not touch them.

Ruff is not installed in this environment, so the lint command was not run. The prose dash gate
was not run on this change; a grep for em and en dashes in the new test file found none.

## Docstring claims I could not confirm

1. `--selftest` ("assert the MAC-674 collision incident is detected") fails on this public tree:
   7 checks fail, because it is pinned to files under `operator_review/` (not published). It
   passes or fails by what is checked out, so I did not test it on the real repo and did not edit
   it. Needs the private tree to confirm.
2. The NEGATIVE example `0051 FREE MAC-606 ...` is never a claim (tested), but with no slot
   context word the line is not counted in "negative" either. The docstring says both are counted.
   Counting works when the line has a context word (tested with `slot 0004 FREE ...`). Left as is:
   widening context to "FREE" would sweep in too much.
3. Attribution on the real tree (honored releases, `CLAIMED <owner>` for gaps 0047/0058 in the
   source comments) depends on `operator_review/`, which is absent, so the report prints
   "scan scope INCOMPLETE". Unchecked here.
4. "A slot held by three mentions needs three cited releases": only the single-mention release is
   tested; the multi-mention case is not covered.

## Risk and size

Low. One word added to a regex in a CLI helper that nothing imports. Lines touched: 1 in
scripts/next_migration_slot.py, about 480 new in the test file, this report.

## Proposed changelog line

Fixed the next-migration-slot tool so a line like "MAC-598 reserves 0047" counts as a claim; it
was missed before. Added tests for the tool.

## Open questions

- Should the two history-dependent failures on main be looked at (separate task)?
- Should "FREE" lines with no context word be counted as negatives?
