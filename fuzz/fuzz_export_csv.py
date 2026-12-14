"""Fuzz the two export-CSV readers: the CLI's (argus_cli --exports-dir) and
the GUI's (argus_gui --csv). Both take a path the user chooses.

Allowed failures are the ones the readers mean to raise on a bad file:
UnicodeDecodeError (not UTF-8), csv.Error (malformed CSV) and SystemExit
(the GUI's refusal when the header has no identifier column). Anything else
is a bug.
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
EXPECTED = (UnicodeDecodeError, csv.Error, SystemExit)


def TestOneInput(data: bytes) -> None:
    PATH.write_bytes(data)
    try:
        c._csv_meta(PATH)
        records = [c._csv_record(r) for r in c._csv_rows(PATH)]
        sorted(records, key=c._row_sort_key)
    except EXPECTED:
        pass
    try:
        g.load_csv(PATH)
    except EXPECTED:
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
