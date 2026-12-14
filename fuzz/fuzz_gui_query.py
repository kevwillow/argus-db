"""Fuzz the GUI's request path: query string -> search -> page -> HTML.

This is the code that reads a browser's URL. It must never raise, and no
query value may reach the page unescaped.
"""

import sys
from urllib.parse import parse_qs

import atheris

import _common
import argus_gui as g

ROWS = [
    {f: "" for f in g.FIELDS} | {"id": "1", "identifier": "00:11:22:33:44:55",
                                 "identifier_type": "mac_oui", "manufacturer": "Acme",
                                 "confidence": "80", "source_url": "https://example.org/a",
                                 "notes": '{"vendor": "Acme"} trailing prose'},
    {f: "" for f in g.FIELDS} | {"id": "2", "identifier": "acme-cam", "confidence": "",
                                 "notes": "plain note"},
]


# The keys the page reads; random bytes almost never spell one, so the fuzzer
# picks them and fills in the values.
KEYS = ["q", "manufacturer", "cmin", "page", *g.FACETS]


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    # Control values and picked keys first: the raw query string at the end
    # takes every byte that is left.
    mark = fdp.ConsumeBool()
    q = {}
    for _ in range(fdp.ConsumeIntInRange(0, len(KEYS))):
        key = fdp.PickValueInList(KEYS)
        if key in g.FACETS and fdp.ConsumeBool():
            q[key] = fdp.PickValueInList(
                [g.BLANK, *(r[key] for r in ROWS if r[key])] or [g.BLANK])
        else:
            q[key] = fdp.ConsumeUnicodeNoSurrogates(64)
    raw = fdp.ConsumeUnicodeNoSurrogates(1024)
    q = {k: v[0] for k, v in parse_qs(raw).items()} | q
    if mark:
        q["q"] = q.get("q", "") + _common.MARK
    cq = g.Handler._coerce(q)
    res = g.search(ROWS, cq)
    page = g.clamp_page(q.get("page"), len(res))
    start = (page - 1) * g.PAGE_SIZE
    body = g.render(res[start:start + g.PAGE_SIZE], len(res), q,
                    g.facet_counts(res), {}, page, "fuzz")
    assert _common.MARK not in body, "a query value reached the page unescaped"


def main() -> None:
    # instrument_all, not instrument_imports: the latter left argus_gui
    # uninstrumented and the corpus never grew past one input.
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
