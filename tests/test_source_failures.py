"""Failure handling for the four network-backed source ingests.

Each test replaces urllib.request.urlopen with a fake, so nothing here
touches the network, and replaces time.sleep so no test waits through a
real retry delay. Each test builds a temporary database from
db/schema.sql.

The failures covered, per module: a timeout, HTTP 429, HTTP 500, an empty
body, HTML where JSON or CSV was expected, a truncated body, a failure on
the second request after the first one worked, and an exception while
staging rows.

What each module promises, from its docstring:

- usaspending, fcc_id, deflock: delete-by-source then insert "in a single
  transaction". A failure must leave the rows from the last good run in
  place, and the run and source rows must say it failed.
- council_minutes: a non-200 or undecodable response for one
  (client, vendor) pair is "staging zero" for that pair while the other
  pairs are staged. That partial data is kept on purpose; the run must
  say it was partial rather than ok.
"""

from __future__ import annotations

import io
import json
import socket
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

import pytest

from db.sources import council_minutes, deflock, fcc_id, usaspending

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "db" / "schema.sql"

HTML_BODY = b"<!DOCTYPE html><html><body><h1>Service Unavailable</h1></body></html>"


# ─── Fake network ──────────────────────────────────────────────────────────


class _Resp:
    def __init__(self, body: bytes, status: int = 200) -> None:
        self._body = body
        self.status = status

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def ok(body: bytes) -> Callable[[str], _Resp]:
    return lambda url: _Resp(body)


def http_error(code: int) -> Callable[[str], _Resp]:
    def _raise(url: str) -> _Resp:
        raise urllib.error.HTTPError(
            url, code, f"HTTP {code}", {}, io.BytesIO(b'{"detail":"error"}')
        )
    return _raise


def timeout() -> Callable[[str], _Resp]:
    def _raise(url: str) -> _Resp:
        raise urllib.error.URLError(socket.timeout("timed out"))
    return _raise


# Failure kinds shared by every module. Each maps to a response factory
# built from the module's own good body.
def _failure(kind: str, good_body: bytes) -> Callable[[str], _Resp]:
    if kind == "timeout":
        return timeout()
    if kind == "http_429":
        return http_error(429)
    if kind == "http_500":
        return http_error(500)
    if kind == "empty_body":
        return ok(b"")
    if kind == "html_body":
        return ok(HTML_BODY)
    if kind == "truncated_body":
        return ok(good_body[: len(good_body) // 2])
    if kind == "json_object_body":
        return ok(b'{"Message": "An error has occurred."}')
    raise AssertionError(kind)


FAILURE_KINDS = (
    "timeout", "http_429", "http_500", "empty_body", "html_body", "truncated_body",
)


class FakeNet:
    """Routes each request to a handler chosen by `route(url, data)`."""

    def __init__(self, route: Callable[[str, bytes | None], Callable[[str], _Resp]]):
        self.route = route
        self.calls: list[str] = []

    def urlopen(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        data = getattr(req, "data", None)
        self.calls.append(url)
        return self.route(url, data)(url)


@pytest.fixture
def net(monkeypatch):
    """Install a FakeNet; tests set `.route`. No sleeping."""
    fake = FakeNet(lambda url, data: (_ for _ in ()).throw(AssertionError(url)))
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    return fake


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "argus.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    return path


def _q(db: Path, sql: str, params: tuple = ()) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _runs(db: Path) -> list[tuple]:
    return _q(db, "SELECT id, status, errors FROM extraction_runs ORDER BY id")


def _source_status(db: Path, url: str) -> str | None:
    rows = _q(db, "SELECT last_status FROM sources WHERE url = ?", (url,))
    return rows[0][0] if rows else None


def _assert_no_running(db: Path) -> None:
    assert _q(db, "SELECT id FROM extraction_runs WHERE status = 'running'") == []


class _StagingFault(RuntimeError):
    pass


def _fail_on_call(n: int, real: Callable) -> Callable:
    """Wrap `real` so its n-th call raises _StagingFault."""
    count = {"n": 0}

    def wrapper(*a, **kw):
        count["n"] += 1
        if count["n"] == n:
            raise _StagingFault(f"injected staging fault on call {n}")
        return real(*a, **kw)
    return wrapper


# ═══ USAspending ═══════════════════════════════════════════════════════════

US_VENDORS = [("Acme Surveillance", "Acme Surveillance"), ("Beta Systems", "Beta Systems")]


def _us_award(gid: str) -> dict:
    return {
        "generated_internal_id": gid,
        "Award ID": f"PIID-{gid}",
        "Recipient Name": "ACME SURVEILLANCE INC",
        "Awarding Agency": "Department of Justice",
        "Awarding Sub Agency": "Federal Bureau of Investigation",
        "Award Amount": 1000.0,
        "Description": "LICENSE PLATE READER SYSTEM",
        "Last Modified Date": "2024-01-02 00:00:00",
        "Place of Performance State Code": "VA",
    }


def _us_page(gids: list[str], has_next: bool) -> bytes:
    return json.dumps(
        {"results": [_us_award(g) for g in gids],
         "page_metadata": {"hasNext": has_next}}
    ).encode()


# Acme has two pages, Beta has one.
US_PAGES = {
    ("Acme Surveillance", 1): _us_page(["CONT_AWD_A1", "CONT_AWD_A2"], True),
    ("Acme Surveillance", 2): _us_page(["CONT_AWD_A3"], False),
    ("Beta Systems", 1): _us_page(["CONT_AWD_B1"], False),
}
US_ALL_URLS = sorted(
    usaspending.WEB_AWARD_BASE + g
    for g in ("CONT_AWD_A1", "CONT_AWD_A2", "CONT_AWD_A3", "CONT_AWD_B1")
)


def _us_route(overrides: dict | None = None):
    overrides = overrides or {}

    def route(url, data):
        body = json.loads(data)
        key = (body["filters"]["keywords"][0], body["page"])
        if key in overrides:
            return overrides[key]
        return ok(US_PAGES[key])
    return route


def _us_ingest(db: Path, raw_root: Path, **kw):
    return usaspending.ingest(
        db_path=db, raw_root=raw_root, agent_id="test",
        sleep_seconds=0, vendor_keywords=list(US_VENDORS), **kw,
    )


def _us_rows(db: Path) -> list[str]:
    return [r[0] for r in _q(
        db, "SELECT source_url FROM procurement_records ORDER BY source_url"
    )]


def test_usaspending_good_run_and_rerun_do_not_duplicate(db, tmp_path, net):
    net.route = _us_route()
    _us_ingest(db, tmp_path / "raw1")
    _us_ingest(db, tmp_path / "raw2")
    assert _us_rows(db) == US_ALL_URLS
    assert [r[1] for r in _runs(db)] == ["ok", "ok"]


@pytest.mark.parametrize("kind", FAILURE_KINDS)
@pytest.mark.parametrize("where", [("Acme Surveillance", 1), ("Acme Surveillance", 2)],
                         ids=["first_request", "page_2_after_page_1"])
def test_usaspending_fetch_failure_raises_and_keeps_last_good_rows(
    db, tmp_path, net, kind, where,
):
    net.route = _us_route()
    _us_ingest(db, tmp_path / "raw_good")
    runs_before = _runs(db)

    net.route = _us_route({where: _failure(kind, US_PAGES[where])})
    # HTTP errors and timeouts surface as URLError; an unreadable body as
    # the module's "returned non-JSON" RuntimeError.
    with pytest.raises((urllib.error.URLError, RuntimeError)):
        _us_ingest(db, tmp_path / "raw_bad")

    # Nothing was staged, so the last good batch stays and stays "ok".
    assert _us_rows(db) == US_ALL_URLS
    assert _runs(db) == runs_before
    _assert_no_running(db)

    # A re-run once the upstream recovers neither duplicates nor skips.
    net.route = _us_route()
    _us_ingest(db, tmp_path / "raw_retry")
    assert _us_rows(db) == US_ALL_URLS
    assert _runs(db)[-1][1] == "ok"


def test_usaspending_transient_timeout_is_retried_once(db, tmp_path, net):
    attempts = {"n": 0}

    def flaky(url):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise urllib.error.URLError(socket.timeout("timed out"))
        return _Resp(US_PAGES[("Beta Systems", 1)])

    net.route = _us_route({("Beta Systems", 1): flaky})
    _us_ingest(db, tmp_path / "raw")
    assert attempts["n"] == 2
    assert _us_rows(db) == US_ALL_URLS


def test_usaspending_reuse_of_raw_dir_cut_off_after_page_1_fails(db, tmp_path, net):
    """A fetch that died on page 2 leaves page 1 on disk with hasNext=true.
    Re-running from that raw dir must not stage page 1 alone as a complete
    vendor sweep."""
    net.route = _us_route()
    _us_ingest(db, tmp_path / "raw", raw_subdir=None)
    good_dir = next((tmp_path / "raw").iterdir())
    (good_dir / "vendor_acme_surveillance_page2.json").unlink()
    runs_before = _runs(db)

    with pytest.raises(RuntimeError, match="page2"):
        _us_ingest(db, tmp_path / "raw", raw_subdir=good_dir.name)

    assert _us_rows(db) == US_ALL_URLS
    assert _runs(db) == runs_before


def test_usaspending_reuse_of_complete_raw_dir_restages_same_rows(db, tmp_path, net):
    net.route = _us_route()
    _us_ingest(db, tmp_path / "raw")
    good_dir = next((tmp_path / "raw").iterdir())
    _us_ingest(db, tmp_path / "raw", raw_subdir=good_dir.name)
    assert _us_rows(db) == US_ALL_URLS


def test_usaspending_staging_exception_rolls_back_and_marks_failed(
    db, tmp_path, net, monkeypatch,
):
    net.route = _us_route()
    _us_ingest(db, tmp_path / "raw1")
    assert _source_status(db, usaspending.SOURCE_URL) == "ok"

    monkeypatch.setattr(
        usaspending, "_compose_excerpt",
        _fail_on_call(2, usaspending._compose_excerpt),
    )
    with pytest.raises(_StagingFault):
        _us_ingest(db, tmp_path / "raw2")

    # The DELETE and any inserted rows from the failed run are rolled back.
    assert _us_rows(db) == US_ALL_URLS
    runs = _runs(db)
    assert [r[1] for r in runs] == ["ok", "failed"]
    assert runs[-1][2] == 1
    assert _source_status(db, usaspending.SOURCE_URL) == "failed"
    _assert_no_running(db)

    monkeypatch.undo()
    monkeypatch.setattr(urllib.request, "urlopen", net.urlopen)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    _us_ingest(db, tmp_path / "raw3")
    assert _us_rows(db) == US_ALL_URLS
    assert _source_status(db, usaspending.SOURCE_URL) == "ok"


def test_usaspending_staging_exception_on_first_ever_run_leaves_no_rows(
    db, tmp_path, net, monkeypatch,
):
    net.route = _us_route()
    monkeypatch.setattr(
        usaspending, "_compose_excerpt",
        _fail_on_call(3, usaspending._compose_excerpt),
    )
    with pytest.raises(_StagingFault):
        _us_ingest(db, tmp_path / "raw")
    assert _us_rows(db) == []
    assert [r[1] for r in _runs(db)] == ["failed"]
    assert _source_status(db, usaspending.SOURCE_URL) == "failed"


# ═══ Council minutes (Legistar) ════════════════════════════════════════════

CM_CLIENT = "chicago"
CM_LABELS = ("Flock Safety", "Axon Enterprise")


def _cm_body(label: str, ids: list[int]) -> bytes:
    return json.dumps([
        {"MatterId": i, "MatterTitle": f"Contract with {label} for cameras",
         "MatterStatusName": "Passed", "MatterCost": "$1,000"}
        for i in ids
    ]).encode()


CM_BODIES = {
    "Flock Safety": _cm_body("Flock Safety", [101, 102]),
    "Axon Enterprise": _cm_body("Axon Enterprise", [201]),
}
CM_ALL_KEYS = ["chicago:101", "chicago:102", "chicago:201"]


def _cm_route(overrides: dict | None = None):
    overrides = overrides or {}

    def route(url, data):
        flt = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["$filter"][0]
        label = next(lbl for lbl in CM_LABELS if f"'{lbl}'" in flt)
        if label in overrides:
            return overrides[label]
        return ok(CM_BODIES[label])
    return route


def _cm_ingest(db: Path, raw_root: Path, **kw):
    return council_minutes.ingest(
        db_path=db, raw_root=raw_root, agent_id="test", sleep_seconds=0,
        clients=(CM_CLIENT,), vendor_labels=CM_LABELS, **kw,
    )


def _cm_rows(db: Path) -> list[str]:
    return [r[0] for r in _q(
        db, "SELECT source_row_key FROM council_minutes_matters ORDER BY source_row_key"
    )]


def test_council_good_run_and_rerun_do_not_duplicate(db, tmp_path, net):
    net.route = _cm_route()
    _cm_ingest(db, tmp_path / "raw1")
    _cm_ingest(db, tmp_path / "raw2")
    assert _cm_rows(db) == CM_ALL_KEYS
    assert [r[1] for r in _runs(db)] == ["ok", "ok"]
    assert _source_status(db, council_minutes.SOURCE_URL) == "ok"


@pytest.mark.parametrize("where", ["Flock Safety", "Axon Enterprise"],
                         ids=["first_request", "second_request_after_first"])
def test_council_timeout_raises_and_keeps_last_good_rows(db, tmp_path, net, where):
    net.route = _cm_route()
    _cm_ingest(db, tmp_path / "raw_good")
    runs_before = _runs(db)

    net.route = _cm_route({where: timeout()})
    with pytest.raises(urllib.error.URLError):
        _cm_ingest(db, tmp_path / "raw_bad")
    assert _cm_rows(db) == CM_ALL_KEYS
    assert _runs(db) == runs_before
    _assert_no_running(db)


@pytest.mark.parametrize(
    "kind",
    ["http_429", "http_500", "empty_body", "html_body", "truncated_body",
     "json_object_body"],
)
def test_council_bad_response_for_one_pair_is_partial_not_ok(db, tmp_path, net, kind):
    """Documented: a non-200 or undecodable response stages zero for that
    (client, vendor) pair and the rest of the sweep is staged. The run and
    the source must then say partial, and the pair must be listed in
    fetch_failures."""
    net.route = _cm_route()
    _cm_ingest(db, tmp_path / "raw_good")

    net.route = _cm_route({"Axon Enterprise": _failure(kind, CM_BODIES["Axon Enterprise"])})
    result = _cm_ingest(db, tmp_path / "raw_bad")

    # Partial data is kept on purpose: the pair that worked is staged,
    # the failed pair stages zero.
    assert _cm_rows(db) == ["chicago:101", "chicago:102"]
    assert [f["vendor_label"] for f in result.fetch_failures] == ["Axon Enterprise"]
    run_id, status, errors = _runs(db)[-1]
    assert status == "partial"
    assert errors == 1
    assert _source_status(db, council_minutes.SOURCE_URL) == "partial"
    notes = json.loads(_q(db, "SELECT notes FROM extraction_runs WHERE id = ?", (run_id,))[0][0])
    assert [f["vendor_label"] for f in notes["fetch_failures"]] == ["Axon Enterprise"]

    # A re-run after recovery restores the full set without duplicates.
    net.route = _cm_route()
    _cm_ingest(db, tmp_path / "raw_retry")
    assert _cm_rows(db) == CM_ALL_KEYS
    assert _runs(db)[-1][1] == "ok"
    assert _source_status(db, council_minutes.SOURCE_URL) == "ok"


def test_council_transient_timeout_is_retried_once(db, tmp_path, net):
    attempts = {"n": 0}

    def flaky(url):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise TimeoutError("timed out")
        return _Resp(CM_BODIES["Axon Enterprise"])

    net.route = _cm_route({"Axon Enterprise": flaky})
    _cm_ingest(db, tmp_path / "raw")
    assert attempts["n"] == 2
    assert _cm_rows(db) == CM_ALL_KEYS
    assert _runs(db)[-1][1] == "ok"


def test_council_staging_exception_rolls_back_and_marks_failed(
    db, tmp_path, net, monkeypatch,
):
    net.route = _cm_route()
    _cm_ingest(db, tmp_path / "raw1")

    monkeypatch.setattr(
        council_minutes, "_stage_matter",
        _fail_on_call(2, council_minutes._stage_matter),
    )
    with pytest.raises(_StagingFault):
        _cm_ingest(db, tmp_path / "raw2")

    assert _cm_rows(db) == CM_ALL_KEYS
    runs = _runs(db)
    assert [r[1] for r in runs] == ["ok", "failed"]
    assert runs[-1][2] == 1
    assert _source_status(db, council_minutes.SOURCE_URL) == "failed"
    _assert_no_running(db)


# ═══ FCC EAS grantees ══════════════════════════════════════════════════════


def _fcc_csv(n: int) -> bytes:
    header = ",".join(fcc_id.EXPECTED_HEADER)
    lines = [header]
    for i in range(n):
        lines.append(
            f"G{i:05d},Grantee {i} Inc,1 Main St,,Springfield,IL,United States,"
            f"62701,,2020-01-0{1 + i % 9}T00:00:00.000"
        )
    return ("\n".join(lines) + "\n").encode()


FCC_GOOD = _fcc_csv(3)
FCC_KEYS = ["G00000", "G00001", "G00002"]


def _fcc_ingest(db: Path, raw_root: Path, **kw):
    return fcc_id.ingest(db_path=db, raw_root=raw_root, agent_id="test", **kw)


def _fcc_rows(db: Path) -> list[str]:
    return [r[0] for r in _q(
        db, "SELECT source_row_key FROM fcc_grantees ORDER BY source_row_key"
    )]


def _fcc_source_notes(db: Path) -> dict:
    return json.loads(_q(
        db, "SELECT notes FROM sources WHERE url = ?", (fcc_id.SOURCE_URL,)
    )[0][0])


def test_fcc_good_run_and_rerun_do_not_duplicate(db, tmp_path, net):
    net.route = lambda url, data: ok(FCC_GOOD)
    _fcc_ingest(db, tmp_path / "raw1")
    _fcc_ingest(db, tmp_path / "raw2")
    assert _fcc_rows(db) == FCC_KEYS
    assert [r[1] for r in _runs(db)] == ["ok", "ok"]


@pytest.mark.parametrize("kind", ["timeout", "http_429", "http_500"])
def test_fcc_fetch_failure_raises_and_keeps_last_good_rows(db, tmp_path, net, kind):
    net.route = lambda url, data: ok(FCC_GOOD)
    _fcc_ingest(db, tmp_path / "raw_good")
    runs_before = _runs(db)

    net.route = lambda url, data: _failure(kind, FCC_GOOD)
    with pytest.raises(urllib.error.URLError):
        _fcc_ingest(db, tmp_path / "raw_bad")
    assert _fcc_rows(db) == FCC_KEYS
    assert _runs(db) == runs_before
    assert _source_status(db, fcc_id.SOURCE_URL) == "ok"


@pytest.mark.parametrize("kind", ["empty_body", "html_body"])
def test_fcc_unparseable_body_fails_run_and_source_keeps_last_good_rows(
    db, tmp_path, net, kind,
):
    net.route = lambda url, data: ok(FCC_GOOD)
    _fcc_ingest(db, tmp_path / "raw_good")
    good_notes = _fcc_source_notes(db)

    net.route = lambda url, data: _failure(kind, FCC_GOOD)
    with pytest.raises(ValueError):
        _fcc_ingest(db, tmp_path / "raw_bad")

    assert _fcc_rows(db) == FCC_KEYS
    assert [r[1] for r in _runs(db)] == ["ok", "failed"]
    _assert_no_running(db)
    # The source row must not claim the bad body was fetched ok, and its
    # content hash must still describe the batch that is actually staged.
    assert _source_status(db, fcc_id.SOURCE_URL) == "failed"
    assert _fcc_source_notes(db)["content_sha256"] == good_notes["content_sha256"]


def test_fcc_truncated_csv_drops_cut_row_and_reports_ok_current_behavior(db, tmp_path, net):
    """Current, documented-by-code behavior (open question in the report):
    parse_grantees skips a row whose field count is wrong, so a download
    cut off mid-row stages the complete rows and the run says ok."""
    body = FCC_GOOD.rstrip(b"\n")
    body = body[: body.rfind(b",")]  # cut the last row mid-way
    net.route = lambda url, data: ok(body)
    _fcc_ingest(db, tmp_path / "raw")
    assert _fcc_rows(db) == ["G00000", "G00001"]
    assert [r[1] for r in _runs(db)] == ["ok"]


def test_fcc_staging_exception_after_a_flushed_batch_rolls_back(
    db, tmp_path, net, monkeypatch,
):
    """1001 rows: the first 1000-row batch is written before the fault on
    row 1001. None of it may survive, and the old batch must come back."""
    net.route = lambda url, data: ok(FCC_GOOD)
    _fcc_ingest(db, tmp_path / "raw_good")

    net.route = lambda url, data: ok(_fcc_csv(1001))
    monkeypatch.setattr(
        fcc_id, "_normalize_date", _fail_on_call(1001, fcc_id._normalize_date),
    )
    with pytest.raises(_StagingFault):
        _fcc_ingest(db, tmp_path / "raw_bad")

    assert _fcc_rows(db) == FCC_KEYS
    runs = _runs(db)
    assert [r[1] for r in runs] == ["ok", "failed"]
    assert runs[-1][2] == 1
    assert _source_status(db, fcc_id.SOURCE_URL) == "failed"
    _assert_no_running(db)


# ═══ DeFlock ═══════════════════════════════════════════════════════════════

DF_INDEX = json.dumps({
    "regions": ["40/-100", "20/-80"],
    "tile_url": "https://cdn.deflock.me/regions/{lat}/{lon}.json",
    "tile_size_degrees": 20,
}).encode()


def _df_tile(ids: list[int]) -> bytes:
    return json.dumps([
        {"id": i, "lat": 41.0, "lon": -99.0,
         "tags": {"manufacturer": "Flock Safety", "operator": "Town PD"}}
        for i in ids
    ]).encode()


DF_TILES = {"40/-100": _df_tile([1, 2]), "20/-80": _df_tile([3])}
DF_KEYS = ["1", "2", "3"]


def _df_route(overrides: dict | None = None):
    overrides = overrides or {}

    def route(url, data):
        if url == deflock.SOURCE_URL:
            key = "index"
            good = DF_INDEX
        else:
            parts = url.rsplit("/", 2)
            key = f"{parts[1]}/{parts[2].removesuffix('.json')}"
            good = DF_TILES[key]
        return overrides.get(key, ok(good))
    return route


def _df_ingest(db: Path, raw_root: Path, **kw):
    return deflock.ingest(db_path=db, raw_root=raw_root, agent_id="test", **kw)


def _df_rows(db: Path) -> list[str]:
    return [r[0] for r in _q(
        db,
        "SELECT source_row_key FROM deployment_observations "
        "ORDER BY CAST(source_row_key AS INTEGER)",
    )]


def test_deflock_good_run_and_rerun_do_not_duplicate(db, tmp_path, net):
    net.route = _df_route()
    _df_ingest(db, tmp_path / "raw1")
    _df_ingest(db, tmp_path / "raw2")
    assert _df_rows(db) == DF_KEYS
    assert [r[1] for r in _runs(db)] == ["ok", "ok"]


@pytest.mark.parametrize("kind", FAILURE_KINDS)
@pytest.mark.parametrize("where", ["index", "40/-100", "20/-80"],
                         ids=["index", "first_tile", "second_tile_after_first"])
def test_deflock_fetch_failure_raises_and_keeps_last_good_rows(
    db, tmp_path, net, kind, where,
):
    net.route = _df_route()
    _df_ingest(db, tmp_path / "raw_good")
    runs_before = _runs(db)

    good = DF_INDEX if where == "index" else DF_TILES[where]
    net.route = _df_route({where: _failure(kind, good)})
    # HTTP errors and timeouts surface as URLError; an unreadable body as
    # json.JSONDecodeError, a ValueError.
    with pytest.raises((urllib.error.URLError, ValueError)):
        _df_ingest(db, tmp_path / "raw_bad")

    assert _df_rows(db) == DF_KEYS
    assert _runs(db) == runs_before
    assert _source_status(db, deflock.SOURCE_URL) == "ok"

    net.route = _df_route()
    _df_ingest(db, tmp_path / "raw_retry")
    assert _df_rows(db) == DF_KEYS
    assert _runs(db)[-1][1] == "ok"


def test_deflock_staging_exception_rolls_back_and_marks_failed(
    db, tmp_path, net, monkeypatch,
):
    net.route = _df_route()
    _df_ingest(db, tmp_path / "raw_good")

    # Fail inside the staging loop, after the DELETE has run.
    real_dumps = deflock.json.dumps
    calls = {"n": 0}

    def flaky_dumps(obj, *a, **kw):
        if isinstance(obj, dict) and "tags_redacted" in obj:
            calls["n"] += 1
            if calls["n"] == 2:
                raise _StagingFault("injected staging fault")
        return real_dumps(obj, *a, **kw)

    monkeypatch.setattr(deflock.json, "dumps", flaky_dumps)
    with pytest.raises(_StagingFault):
        _df_ingest(db, tmp_path / "raw_bad")
    monkeypatch.setattr(deflock.json, "dumps", real_dumps)

    assert _df_rows(db) == DF_KEYS
    runs = _runs(db)
    assert [r[1] for r in runs] == ["ok", "failed"]
    assert runs[-1][2] == 1
    assert _source_status(db, deflock.SOURCE_URL) == "failed"
    _assert_no_running(db)
