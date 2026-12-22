"""Tests for scripts/next_migration_slot.py, the tool that picks the next free migration number.

Every tree here is built in a temp folder from invented text. The tool reads three module
globals (ROOT, MIGRATIONS, DRAFTS), so each test points them at the temp tree. One test at the
bottom runs the tool on the real repo.

The regression tests rebuild the collisions the script's docstring describes: slots claimed at
dispatch but not yet a file (MAC-537, MAC-523, the "or higher" ruling), and the MAC-674 case where
live claims sat in a gap below the highest file and the first version of the tool ignored them.
"""
import importlib.util
import pathlib
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "next_migration_slot.py"

_spec = importlib.util.spec_from_file_location("next_migration_slot", SCRIPT)
nms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nms)


class Tree:
    """A throwaway repo layout with the three paths the tool reads."""

    def __init__(self, root):
        self.root = root
        self.mig = root / "db" / "migrations"
        self.drafts = self.mig / "_drafts"
        self.mig.mkdir(parents=True)

    def file(self, name, body="-- invented\n"):
        (self.mig / name).write_text(body, encoding="utf-8")

    def draft(self, name, body="-- invented\n"):
        self.drafts.mkdir(exist_ok=True)
        (self.drafts / name).write_text(body, encoding="utf-8")

    def doc(self, rel, body):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")

    def files(self, *nums):
        for n in nums:
            self.file(f"{n:04d}_plain.sql")


@pytest.fixture
def tree(tmp_path, monkeypatch):
    t = Tree(tmp_path)
    monkeypatch.setattr(nms, "ROOT", t.root)
    monkeypatch.setattr(nms, "MIGRATIONS", t.mig)
    monkeypatch.setattr(nms, "DRAFTS", t.drafts)
    return t


def run_cli(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["next_migration_slot.py", *args])
    rc = nms.main()
    out = capsys.readouterr()
    return rc, out.out, out.err


# --- the normal answer -----------------------------------------------------------------

def test_next_is_highest_plus_one(tree):
    tree.files(1, 2, 3)
    assert nms.Scan().free() == 4


def test_plain_report_exit_zero_and_prints_free_slot(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    rc, out, _ = run_cli(monkeypatch, capsys)
    assert rc == 0
    assert "next free slot       : 0004" in out
    assert "highest file on disk : 0003" in out


def test_files_without_issue_in_name_still_count(tree):
    tree.file("0001_baseline.sql")
    tree.file("0002_mac911_thing.sql")
    s = nms.Scan()
    assert s.slots[1]["state"] == "APPLIED"
    assert s.slots[2]["state"] == "APPLIED"
    assert s.free() == 3


# --- a claimed number with no file yet (MAC-537 / MAC-523 / "0046 or higher") ----------

def test_claim_with_no_file_is_skipped(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/plan.md", "MAC-950 reserves slot 0004 for the residue drop.\n")
    s = nms.Scan()
    assert s.slots[4]["state"] == "CLAIMED"
    assert s.slots[4]["holder"] == "MAC-950"
    assert s.free() == 5


def test_regression_two_lanes_cannot_both_get_the_same_number(tree):
    """MAC-537 and MAC-523 both read `ls` and both took 0043. With the first claim written in
    prose and no file yet, the next free number has to move past it."""
    tree.files(*range(1, 43))
    tree.doc("operator_review/MAC-537/plan.md", "MAC-537 reserves slot 0043.\n")
    assert nms.Scan().free() == 44


def test_regression_or_higher_ruling_does_not_land_on_a_claim(tree):
    """The 'or higher' pick landed on 0046 while another lane held it as a draft."""
    tree.files(*range(1, 46))
    tree.draft("0046_mac574_residue.sql.draft")
    assert nms.Scan().free() == 47


# --- the three kinds of mention --------------------------------------------------------

def test_claim_mention_reserves(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/a.md", "MAC-598 reserves `0004`\n")
    s = nms.Scan()
    assert s.slots[4]["holder"] == "MAC-598"
    assert (s.echoes, s.negatives) == (0, 0)


def test_echo_mention_is_not_a_claim_and_is_counted(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/pasted.md", "MAC-608 holds no slot yet; claim 0004 ...\n")
    s = nms.Scan()
    assert 4 not in s.slots
    assert (s.echoes, s.negatives) == (1, 0)
    assert s.free() == 4


def test_negative_mention_is_not_a_claim_and_is_counted(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/ruling.md", "slot 0004 FREE  MAC-606 ruled 'allocate nothing yet'\n")
    s = nms.Scan()
    assert 4 not in s.slots
    assert s.negatives == 1
    assert s.free() == 4


def test_pasted_tool_output_does_not_poison_the_next_scan(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/proof.md",
             "highest file on disk : 0003\nnext free slot       : 0004\n"
             "0004  CLAIMED   MAC-909 (reconcile before writing)\n")
    s = nms.Scan()
    assert 4 not in s.slots
    assert s.echoes == 2


def test_suppression_is_reported_not_silent(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.doc("docs/n.md", "slot 0004 FREE MAC-901\nslot 0005 is free MAC-902\n")
    _, out, _ = run_cli(monkeypatch, capsys)
    assert "mentions dropped     : 0 echo, 2 negative" in out


def test_verb_governs_nearest_slot_only(tree):
    """'0054 is claimed, 0053 is deliberately skipped' must not reserve 0053 for the issue."""
    tree.files(*range(1, 53))
    tree.doc("docs/r.md",
             "MAC-663 is hereby dispatch-claimed slot `0054`. `0053` is deliberately skipped\n")
    s = nms.Scan()
    assert s.slots[54]["holder"] == "MAC-663"
    assert s.slots[53]["holder"] is None


# --- a released number -----------------------------------------------------------------

def _release_tree(tree, anchor="deliberately skipped"):
    tree.files(1, 2, 3)
    tree.doc("operator_review/MAC-970/ratify.md",
             "x\nMAC-970 says slot 0004 was deliberately skipped\n")
    tree.doc("operator_review/MAC-970/release.md",
             "<!-- slot-scan: ignore -->\n"
             f'<!-- slot-release: 0004 MAC-970 operator_review/MAC-970/ratify.md:2 "{anchor}" -->\n')


def test_release_retracts_one_cited_mention(tree):
    _release_tree(tree)
    s = nms.Scan()
    assert s.slots[4]["state"] == "RELEASED"
    assert s.slots[4]["holder"] is None
    assert [r.disposition for r in s.releases] == ["HONORED"]


def test_without_the_release_the_slot_is_contested(tree):
    _release_tree(tree)
    s = nms.Scan(honor_releases=False)
    assert s.slots[4]["state"] == "CONTESTED"


def test_released_slot_is_not_auto_handed_out(tree):
    _release_tree(tree)
    s = nms.Scan()
    assert s.free() == 5


def test_release_with_wrong_anchor_is_unmatched_and_exits_4(tree, monkeypatch, capsys):
    _release_tree(tree, anchor="never written on that line")
    s = nms.Scan()
    assert s.releases[0].disposition == "UNMATCHED"
    assert s.slots[4]["state"] == "CONTESTED"
    rc, out, _ = run_cli(monkeypatch, capsys)
    assert rc & 4


def test_release_from_unfenced_document_is_refused(tree):
    _release_tree(tree)
    tree.doc("operator_review/MAC-970/release.md",
             '<!-- slot-release: 0004 MAC-970 operator_review/MAC-970/ratify.md:2 '
             '"deliberately skipped" -->\n')
    s = nms.Scan()
    assert s.releases[0].disposition == "REFUSED"
    assert s.slots[4]["state"] == "CONTESTED"


def test_release_from_another_issue_directory_is_refused(tree):
    _release_tree(tree)
    tree.doc("operator_review/MAC-970/release.md", "nothing\n")
    tree.doc("operator_review/MAC-999/release.md",
             "<!-- slot-scan: ignore -->\n"
             '<!-- slot-release: 0004 MAC-970 operator_review/MAC-970/ratify.md:2 '
             '"deliberately skipped" -->\n')
    s = nms.Scan()
    assert [r.disposition for r in s.releases] == ["REFUSED"]


def test_release_can_never_retract_a_draft_file(tree):
    tree.files(1, 2, 3)
    tree.draft("0004_mac608_alias.sql.draft")
    tree.doc("operator_review/MAC-608/release.md",
             "<!-- slot-scan: ignore -->\n"
             '<!-- slot-release: 0004 MAC-608 '
             'db/migrations/_drafts/0004_mac608_alias.sql.draft "0004_mac608" -->\n')
    s = nms.Scan()
    assert s.releases[0].disposition == "REFUSED"
    assert s.slots[4]["holder"] == "MAC-608"


def test_malformed_release_is_reported_and_exits_4(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.doc("operator_review/MAC-970/release.md",
             "<!-- slot-scan: ignore -->\n<!-- slot-release: 0004 is free now -->\n")
    s = nms.Scan()
    assert s.releases[0].disposition == "MALFORMED"
    rc, _, _ = run_cli(monkeypatch, capsys)
    assert rc == 4


def test_release_pragma_in_body_is_not_read(tree):
    tree.files(1, 2, 3)
    tree.doc("operator_review/MAC-970/release.md",
             "<!-- slot-scan: ignore -->\n" + "filler\n" * 6 +
             '<!-- slot-release: 0004 MAC-970 operator_review/MAC-970/x.md:1 "y" -->\n')
    assert nms.Scan().releases == []


# --- a gap below the highest file (MAC-674) --------------------------------------------

def test_gap_below_highest_file_is_contested_not_history(tree):
    tree.files(1, 2, 5)
    tree.doc("docs/a.md", "slot 0003 MAC-901 co-mentioned with MAC-902\n")
    s = nms.Scan()
    assert s.slots[3]["state"] == "CONTESTED"


def test_regression_mac674_three_gap_claims_are_all_seen(tree, monkeypatch, capsys):
    """Three lanes each held a distinct slot in the gap below the highest file. The first tool
    version skipped the gap, told all three they held nothing and handed all three the same new
    number. Each must now be told what it holds."""
    tree.files(1, 2, 6)
    tree.doc("docs/a.md", "MAC-574 reserves `0003`\n")
    tree.doc("docs/b.md", "MAC-598 reserves `0004`\n")
    tree.doc("docs/c.md", "MAC-608 reserves `0005`\n")
    s = nms.Scan()
    assert {i: s.slots[i]["holder"] for i in (3, 4, 5)} == {
        3: "MAC-574", 4: "MAC-598", 5: "MAC-608"}
    for issue, slot in (("MAC-574", 3), ("MAC-598", 4), ("MAC-608", 5)):
        strong, _ = nms.held_by(s.slots, issue)
        assert [x for x, _ in strong] == [slot]
        rc, out, _ = run_cli(monkeypatch, capsys, "--claim", issue)
        assert rc & 1, out
        assert f"ALREADY HOLDS slot {slot:04d}" in out
        assert "holds no slot" not in out


def test_gap_report_lists_gaps_and_does_not_reuse_them(tree, monkeypatch, capsys):
    tree.files(1, 2, 5)
    rc, out, _ = run_cli(monkeypatch, capsys)
    assert "0003  NO EVIDENCE" in out
    assert "0004  NO EVIDENCE" in out
    assert "next free slot       : 0006" in out


# --- two claims on one number ----------------------------------------------------------

def test_two_declarative_claims_make_the_slot_disputed(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/a.md", "MAC-910 reserves `0004`\n")
    tree.doc("docs/b.md", "MAC-911 reserves `0004`\n")
    s = nms.Scan()
    assert s.slots[4]["state"] == "DISPUTED"
    assert s.slots[4]["holder"] is None
    assert s.slots[4]["holders"] == ["MAC-910", "MAC-911"]
    assert s.free() == 5


def test_disputed_slot_blocks_a_third_taker(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.doc("docs/a.md", "MAC-910 reserves `0004`\n")
    tree.doc("docs/b.md", "MAC-911 reserves `0004`\n")
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "MAC-912", "--slot", "0004")
    assert rc & 2
    assert "is NOT free: DISPUTED" in out


def test_file_on_disk_outranks_prose_claim(tree):
    tree.files(1, 2)
    tree.file("0003_mac910_thing.sql")
    tree.doc("docs/a.md", "MAC-911 reserves `0003`\n")
    s = nms.Scan()
    assert s.slots[3]["state"] == "APPLIED"
    assert s.slots[3]["holder"] == "MAC-910"
    strong, _ = nms.held_by(s.slots, "MAC-911")
    assert strong == []


# --- numbers that carry two files ------------------------------------------------------

def test_two_files_on_one_number_do_not_break_the_count(tree):
    tree.files(1, 2)
    tree.file("0003_mac910_a.sql")
    tree.file("0003_mac911_b.sql")
    s = nms.Scan()
    assert s.slots[3]["state"] == "APPLIED"
    assert s.free() == 4


def test_two_files_on_one_number_name_both_holders(tree):
    tree.file("0003_mac910_a.sql")
    tree.file("0003_mac911_b.sql")
    s = nms.Scan()
    assert s.slots[3]["holders"] == ["MAC-910", "MAC-911"]
    assert s.slots[3]["holder"] is None
    assert s.slots[3]["state"] == "APPLIED"


def test_both_file_holders_are_told_they_hold_the_slot(tree):
    tree.file("0003_mac910_a.sql")
    tree.file("0003_mac911_b.sql")
    s = nms.Scan()
    assert [x for x, _ in nms.held_by(s.slots, "MAC-910")[0]] == [3]
    assert [x for x, _ in nms.held_by(s.slots, "MAC-911")[0]] == [3]


# --- draft files -----------------------------------------------------------------------

def test_draft_reserves_its_number(tree):
    tree.files(1, 2, 3)
    tree.draft("0004_mac905_thing.sql.draft")
    s = nms.Scan()
    assert s.slots[4]["state"] == "CLAIMED"
    assert s.slots[4]["holder"] == "MAC-905"
    assert s.slots[4]["ev"][0].tier == "DRAFT"
    assert s.free() == 5


def test_draft_does_not_change_the_highest_applied_file(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.draft("0009_mac905_thing.sql.draft")
    _, out, _ = run_cli(monkeypatch, capsys)
    assert "highest file on disk : 0003" in out


def test_files_in_drafts_with_other_suffixes_are_ignored(tree):
    tree.files(1, 2, 3)
    tree.draft("0004_mac905_thing.sql")
    tree.draft("0004_mac905_helper.py")
    assert 4 not in nms.Scan().slots


def test_draft_holder_is_told_to_use_or_release(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.draft("0004_mac905_thing.sql.draft")
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "MAC-905")
    assert rc & 1
    assert "ALREADY HOLDS slot 0004  [DRAFT]" in out


# --- exit codes ------------------------------------------------------------------------

def test_claim_with_nothing_held_and_free_slot_exits_zero(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "MAC-909")
    assert rc == 0
    assert "MAC-909 holds no slot" in out
    assert "proposed slot 0004 is free" in out


def test_slot_held_by_someone_else_exits_2(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.draft("0004_mac905_thing.sql.draft")
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "MAC-909", "--slot", "0004")
    assert rc == 2
    assert "proposed slot 0004 is NOT free: CLAIMED MAC-905" in out


def test_asserting_a_slot_you_hold_is_confirmed_with_exit_1(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.draft("0004_mac905_thing.sql.draft")
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "MAC-905", "--slot", "0004")
    assert rc == 1
    assert "CONFIRMED: 0004 is yours" in out


def test_holder_asking_for_another_slot_is_told_not_to(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.draft("0004_mac905_thing.sql.draft")
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "MAC-905", "--slot", "0009")
    assert rc == 1
    assert "do NOT take 0009" in out


def test_weak_evidence_still_blocks(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.doc("docs/a.md", "slot 0004 is discussed by MAC-905 and MAC-906\n")
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "MAC-905")
    assert rc & 1
    assert "MAY HOLD slot 0004" in out


def test_claim_accepts_loose_issue_spelling(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.draft("0004_mac905_thing.sql.draft")
    rc, out, _ = run_cli(monkeypatch, capsys, "--claim", "mac_905")
    assert rc & 1


# --- ceiling, fence, scope -------------------------------------------------------------

def test_number_far_above_highest_is_not_a_slot_and_is_counted(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/a.md", "migration 9999 MAC-901 reserves it\n")
    s = nms.Scan()
    assert 9999 not in s.slots
    assert s.out_of_range == 1
    assert s.free() == 4


def test_lookahead_option_moves_the_ceiling(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/a.md", "MAC-901 reserves slot 0030\n")
    assert 30 not in nms.Scan(lookahead=10).slots
    assert nms.Scan(lookahead=40).slots[30]["holder"] == "MAC-901"


def test_fenced_file_is_ignored_and_named(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    tree.doc("docs/quote.md", "<!-- slot-scan: ignore -->\nMAC-901 reserves slot 0004\n")
    s = nms.Scan()
    assert 4 not in s.slots
    assert s.fenced == ["docs/quote.md"]
    _, out, _ = run_cli(monkeypatch, capsys)
    assert "docs/quote.md" in out


def test_fence_pragma_below_the_header_does_not_fence(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/quote.md", "a\nb\nc\nd\ne\nslot-scan: ignore\nMAC-901 reserves slot 0004\n")
    s = nms.Scan()
    assert s.slots[4]["holder"] == "MAC-901"
    assert s.fenced == []


def test_migration_headers_are_scanned_for_claims(tree):
    tree.files(1, 2)
    tree.file("0003_mac901_x.sql", "-- MAC-908 reserves slot 0004\n")
    assert nms.Scan().slots[4]["holder"] == "MAC-908"


def test_bare_number_needs_slot_context(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/a.md", "MAC-901 saw row 0004 in the export\n")
    assert 4 not in nms.Scan().slots


def test_path_tier_names_owner_from_directory(tree):
    tree.files(1, 2, 3)
    tree.doc("operator_review/MAC-977/notes.md", "slot 0004 is wanted here\n")
    s = nms.Scan()
    assert s.slots[4]["state"] == "CONTESTED"
    assert s.slots[4]["ev"][0].tier == "PATH"
    assert s.slots[4]["ev"][0].issue == "MAC-977"


# --- missing or empty inputs -----------------------------------------------------------

def test_no_migrations_folder_exits_1_with_message(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(nms, "ROOT", tmp_path)
    monkeypatch.setattr(nms, "MIGRATIONS", tmp_path / "db" / "migrations")
    monkeypatch.setattr(nms, "DRAFTS", tmp_path / "db" / "migrations" / "_drafts")
    rc, out, err = run_cli(monkeypatch, capsys)
    assert rc == 1
    assert "no migrations found" in err
    assert out == ""


def test_empty_migrations_folder_exits_1(tree, monkeypatch, capsys):
    rc, _, err = run_cli(monkeypatch, capsys)
    assert rc == 1
    assert "no migrations found" in err


def test_only_drafts_and_no_applied_files_exits_1(tree, monkeypatch, capsys):
    tree.draft("0001_mac901_x.sql.draft")
    rc, _, err = run_cli(monkeypatch, capsys)
    assert rc == 1
    assert "no migrations found" in err


def test_missing_prose_folders_are_disclosed_and_do_not_fail(tree, monkeypatch, capsys):
    tree.files(1, 2, 3)
    rc, out, _ = run_cli(monkeypatch, capsys)
    assert rc == 0
    assert "scan scope INCOMPLETE  : operator_review, docs not present" in out
    assert "next free slot       : 0004" in out


def test_empty_prose_files_are_harmless(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/empty.md", "")
    tree.doc("operator_review/MAC-901/empty.md", "")
    assert nms.Scan().free() == 4


def test_non_markdown_prose_is_not_scanned(tree):
    tree.files(1, 2, 3)
    tree.doc("docs/a.txt", "MAC-901 reserves slot 0004\n")
    assert 4 not in nms.Scan().slots


def test_non_utf8_prose_does_not_crash(tree):
    tree.files(1, 2, 3)
    p = tree.root / "docs"
    p.mkdir()
    (p / "bad.md").write_bytes(b"\xff\xfe MAC-901 reserves slot 0004\n")
    assert nms.Scan().slots[4]["holder"] == "MAC-901"


def test_docstring_negative_example_is_never_a_claim(tree):
    tree.files(*range(1, 51))
    tree.doc("docs/n.md", "0051 FREE  MAC-606 ... ruled 'allocate nothing yet'\n")
    s = nms.Scan()
    assert 51 not in s.slots
    assert s.free() == 51


# --- the real repo ---------------------------------------------------------------------

def test_real_repo_report_runs_and_names_a_free_slot():
    """Runs the tool as a user would, on the checked-out repo. The headline answer must sit above
    the highest committed migration file."""
    r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True,
                       cwd=REPO, timeout=120)
    files = sorted((REPO / "db" / "migrations").glob("[0-9][0-9][0-9][0-9]_*.sql"))
    highest = int(files[-1].name[:4])
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"highest file on disk : {highest:04d}" in r.stdout
    free = int(r.stdout.split("next free slot       :")[1].split()[0])
    assert free > highest
