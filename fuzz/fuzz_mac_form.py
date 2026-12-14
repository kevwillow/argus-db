"""Fuzz the CLI's MAC spelling parser. It returns either None or exactly
aa:bb:cc:dd:ee:ff, and the hex digits it returns are the ones it was given."""

import re
import sys

import atheris

import _common  # noqa: F401
import argus_cli as c

COLON_FORM = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    needle = c._normalize_identifier(fdp.ConsumeUnicodeNoSurrogates(64))
    out = c._mac_form(needle)
    if out is None:
        return
    assert COLON_FORM.fullmatch(out), out
    assert out.replace(":", "") == re.sub(r"[^0-9a-f]", "", needle), (needle, out)


def main() -> None:
    # instrument_all, not instrument_imports: the latter left argus_gui
    # uninstrumented and the corpus never grew past one input.
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
