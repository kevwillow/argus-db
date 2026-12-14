"""Fuzz the GUI's notes renderer, which turns a row's free-text or JSON
`notes` field into HTML. It must never raise, and the text must never reach
the page unescaped."""

import sys

import atheris

import _common
import argus_gui as g

def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    # Control values first: the string below takes every byte that is left.
    mark = fdp.ConsumeBool()
    at = fdp.ConsumeIntInRange(0, 8192)
    raw = fdp.ConsumeUnicodeNoSurrogates(8192)
    if mark:
        at = min(at, len(raw))
        raw = raw[:at] + _common.MARK + raw[at:]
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
