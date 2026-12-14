# Security policy

## Project status

Argus is maintained by one person. There is no security team and no
response-time promise. Reports are welcome and read, and the response is
best-effort.

Only `main` and the latest release are supported. Older tags get no
backported fixes.

## Reporting a vulnerability

**Preferred: a private security advisory.**
<https://github.com/kevwillow/argus-db/security/advisories/new>

**Low-severity issues: the public issue tracker.**
<https://github.com/kevwillow/argus-db/issues>

Please include what you ran, what happened, what you expected, and the
commit or release you ran it on.

## What counts

**Report here, privately:**

- A bug in the code in this repository: `argus_cli.py`, `argus_gui.py`,
  the scripts under `db/` and `scripts/`, and the CI workflows under
  `.github/workflows/`.
- A row in `exports/` that identifies a person rather than a piece of
  equipment (a name, a badge number, a home address, a personal
  device). Argus identifies equipment, not people, so this is treated as
  a privacy leak and handled privately.
- A secret or a private path that was committed by mistake.

**Use a public issue instead:**

- A wrong identifier, vendor or category on a row, or a source you think
  is misread. These are data corrections, not security issues. See
  "How to contribute" in the [README](README.md).

**Report upstream:**

- Python itself, SQLite, pytest and Playwright.
- The researcher repositories and public sources that Argus cites. Their
  own maintainers own their data.

## Scope of the GUI

`argus_gui.py` is a local search page. It binds to `127.0.0.1` by
default and has no login. Running it on a non-loopback address exposes
the page to that network, and the program warns when you do. Exposing it
on purpose is the operator's choice and is not a vulnerability by
itself.
