"""Fuzz the GUI's notes renderer, which turns a row's free-text or JSON
`notes` field into HTML. It must never raise, and the text must never reach
the page unescaped."""

import json
import sys

import atheris

import _common
import argus_gui as g

# Known keys reach the grouped fields; the rest go to the other branches.
KEYS = [*g.NOTE_KEYS, "dispatch_id", "x_audit", "unknown_key"]

def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    # Control values first: the string below takes every byte that is left.
    mark = fdp.ConsumeBool()
    at = fdp.ConsumeIntInRange(0, 8192)
    shape = fdp.ConsumeIntInRange(0, 4)
    key = fdp.PickValueInList(KEYS)
    raw = fdp.ConsumeUnicodeNoSurrogates(8192)
    if mark:
        at = min(at, len(raw))
        raw = raw[:at] + _common.MARK + raw[at:]
    # Real notes are mostly JSON, sometimes with prose after the closing
    # brace. Random text almost never parses, so build those shapes too.
    if shape == 1:
        raw = json.dumps({key: raw})
    elif shape == 2:
        raw = json.dumps({key: [raw, {"nested": raw}]}) + " " + raw
    elif shape == 3:
        raw = json.dumps([raw, 1, None])
    elif shape == 4:
        raw = json.dumps({key: [raw, "x"]})
    out = g.humanize_notes(raw)
    assert _common.MARK not in out, "notes text reached the page unescaped"


def main() -> None:
    # instrument_all, not instrument_imports: the latter left argus_gui
    # uninstrumented and the corpus never grew past one input.
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
