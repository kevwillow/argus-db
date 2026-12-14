"""Fuzz the two export-CSV readers: the CLI's (argus_cli --exports-dir) and
the GUI's (argus_gui --csv). Both take a path the user chooses.

Allowed failures are the ones the readers mean to raise on a bad file:
UnicodeDecodeError (not UTF-8) and csv.Error (malformed CSV) from either, and
SystemExit only from the GUI, which refuses a header with no identifier
column. Anything else is a bug.
"""

import csv
import os
import sys
import tempfile
from pathlib import Path

import atheris

import _common  # noqa: F401
import argus_cli as c
import argus_gui as g

PATH = Path(tempfile.mkdtemp(prefix="argus-fuzz-")) / "argus_export.csv"
BAD_FILE = (UnicodeDecodeError, csv.Error)


def TestOneInput(data: bytes) -> None:
    PATH.write_bytes(data)
    try:
        c._csv_meta(PATH)
        records = [c._csv_record(r) for r in c._csv_rows(PATH)]
        sorted(records, key=c._row_sort_key)
    except BAD_FILE:
        pass
    try:
        g.load_csv(PATH)
    except (*BAD_FILE, SystemExit):
        pass


def main() -> None:
    # instrument_all, not instrument_imports: the latter left argus_gui
    # uninstrumented and the corpus never grew past one input.
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    try:
        atheris.Fuzz()
    finally:
        os.unlink(PATH) if PATH.exists() else None


if __name__ == "__main__":
    main()
