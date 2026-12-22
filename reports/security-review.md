# Security review

Date: 2026-12-22. Branch claude/security-review, based on origin/main at 0796a69.

## Files read

- SECURITY.md
- argus_gui.py
- argus_cli.py
- db/sources/*.py (all 18 files, including _zip_cap.py)
- The download and archive-reading scripts in scripts/: fetch_brinc_wayback_step1_5.py, fetch_vendor_docs_step1.py, issue_lock_probe.py, mac101_fccid_pull.py, mac105_mapper_url_rerun.py, mac18_step0_discovery.py, mac18_step0_supplemental.py, mac19_step1_fetch.py, mac19_step1_recovery.py, mac19_step1_recovery_r4.py, mac19_step1_recovery_r5.py, mac21_step0_discovery.py, mac21_step0_sample_verify.py, mac23_step1_wave_a_fetch.py, mac25_step2_0_probe.py, mac25_step2_a2_a5_extract.py, mac26_step2_5_fetch.py, mac27_step0_*.py, mac28_step1_*.py, mac31_step1_*.py, mac32_step0_*.py, mac33_step1_news_forums_fetch.py, mac365_apkcombo_fetch.py, mac366_drone_harvest_fetch.py, mac417_wigle_ssidlike_pass.py, mac755_build_frozen_snapshot.py, run_liveness_probe.py, and the SQL-writing apply scripts.
- .github/workflows/*.yml and .clusterfuzzlite/Dockerfile

## Test suite

Setup:

    git fetch --unshallow
    python3 -m pip install --require-hashes -r .github/requirements/test.txt

Python version: 3.13.18.

Command:

    python3 -m pytest tests/ -q

Unchanged baseline output (last line):

    1345 passed, 148 skipped in 79.77s (0:01:19)

This differs from the stated baseline of 1346 passed, 147 skipped by one test moving from passed to skipped. The likely cause is tests/test_measurement_fingerprint.py:352, which skips with "root bypasses the permission bit"; this environment runs as root. No test failed.

Final run on this branch, after the review and with only this report added:

    1345 passed, 148 skipped in 73.90s (0:01:13)

The database (db/argus.db) and raw/ are not published, so tests that need them were skipped.

## Results

Results were given to the owner privately.
