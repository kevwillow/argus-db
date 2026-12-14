"""Regression tests for the second outside audit of argus-db (2026-12-13).

Each test pins one fix: a hostile value from a remote page, sitemap, redirect
or archive must not reach the local filesystem, another host, or memory.
"""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import sys
import threading
import types
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def _load(rel: str):
    name = "audit2_" + Path(rel).stem
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod          # dataclasses resolve their module by name
    spec.loader.exec_module(mod)
    return mod


# ── fccid.io attachment path traversal ──────────────────────────────────────

@pytest.fixture
def fccid_script(monkeypatch):
    """Load mac101 even where requests and bs4 are not installed (public CI).

    attachment_dest uses neither, so stand-ins let the traversal tests run
    everywhere instead of being skipped.
    """
    for name, attr in (("requests", None), ("bs4", "BeautifulSoup")):
        try:
            importlib.import_module(name)
        except ImportError:
            stub = types.ModuleType(name)
            if attr:
                setattr(stub, attr, object)
            monkeypatch.setitem(sys.modules, name, stub)
    return _load("scripts/mac101_fccid_pull.py")


@pytest.mark.parametrize("filename", [
    "../../../../tmp/owned.pdf",
    "..%2F..%2F..%2Ftmp%2Fowned.pdf",
    "/tmp/owned.pdf",
])
def test_fccid_attachment_dest_stays_under_raw_fccid(filename, fccid_script):
    m = fccid_script
    dest = m.attachment_dest("2AB3C-100", "Test Report", filename)
    assert dest.resolve().is_relative_to(m.RAW_FCCID.resolve())
    assert dest.name == "owned.pdf"


def test_fccid_attachment_dest_refuses_a_name_with_no_file_part(fccid_script):
    m = fccid_script
    with pytest.raises(ValueError):
        m.attachment_dest("2AB3C-100", "Test Report", "..")


# ── sitemap <loc> URLs ──────────────────────────────────────────────────────

@pytest.mark.parametrize("rel,root", [
    ("scripts/mac31_step1_court_foia_fetch.py", "https://www.propublica.org/sitemap.xml"),
    ("scripts/mac33_step1_news_forums_fetch.py", "https://krebsonsecurity.com/sitemap.xml"),
])
@pytest.mark.parametrize("loc,ok", [
    ("file:///etc/passwd", False),
    ("http://{host}/sitemap-1.xml", False),
    ("https://169.254.169.254/latest/meta-data/", False),
    ("https://{host}.evil.example/sitemap-1.xml", False),
    ("https://evil.example/?u=https://{host}/", False),
    ("https://{host}/sitemap-1.xml", True),
])
def test_sitemap_loc_must_be_https_on_the_sitemap_host(rel, root, loc, ok):
    m = _load(rel)
    host = root.split("/")[2]
    assert m.same_site(loc.format(host=host), root) is ok


# ── Authorization must not follow a redirect to another origin ──────────────

class _Recorder(BaseHTTPRequestHandler):
    seen: list | None = None

    def do_GET(self):
        type(self).seen.append(self.headers.get("Authorization"))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


def _serve(handler):
    srv = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_wigle_basic_auth_is_not_sent_to_a_redirect_target(monkeypatch):
    """End to end on real sockets: origin A redirects to origin B (another
    port is another origin); B must not see the WiGLE credentials."""
    _Recorder.seen = []
    target = _serve(_Recorder)
    to = f"http://127.0.0.1:{target.server_port}/landed"

    class _Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", to)
            self.end_headers()

        def log_message(self, *a):
            pass

    origin = _serve(_Redirect)
    try:
        wigle = _load("db/sources/wigle.py")
        monkeypatch.setattr(
            wigle, "SEARCH_ENDPOINT", f"http://127.0.0.1:{origin.server_port}/search")
        wigle.fetch_network_search(
            latrange1=1, latrange2=2, longrange1=3, longrange2=4,
            api_name="AID-test", api_token="secret-token", timeout=5)
    finally:
        origin.shutdown()
        target.shutdown()
    assert _Recorder.seen == [None]


def _captured_request(monkeypatch, mod, call):
    box = {}

    def fake_urlopen(req, *a, **k):
        box["req"] = req
        raise RuntimeError("stop")

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    with contextlib.suppress(RuntimeError, SystemExit):   # some callers swallow, some exit
        call()
    return box["req"]


def _with_empty_pacer(m) -> bool:
    import json
    import tempfile
    f = Path(tempfile.mkdtemp()) / "pacer.json"
    f.write_text(json.dumps({"buckets": {"core": {}}}))
    m.PACER_LEDGER = f
    return True


@pytest.mark.parametrize("rel,call", [
    ("scripts/mac417_wigle_ssidlike_pass.py",
     lambda m: m.fetch_ssidlike(ssidlike="x", api_name="a", api_token="t")),
    ("scripts/mac23_step1_wave_a_fetch.py",
     lambda m: m.http_get("https://api.github.com/x", pat="ghp_test")),
    ("scripts/issue_lock_probe.py", lambda m: m.api("/x")),
    ("scripts/run_liveness_probe.py", lambda m: m.api("/x")),
    ("scripts/mac25_step2_0_probe.py",
     lambda m: m.http_get("https://api.github.com/x", pat="ghp_test")),
    ("scripts/mac25_step2_a2_a5_extract.py",
     lambda m: _with_empty_pacer(m) and m._http_get_paced("https://api.github.com/x", "ghp_test")),
])
def test_auth_header_is_marked_unredirected(monkeypatch, rel, call):
    """urllib copies req.headers onto a redirect but never
    req.unredirected_hdrs, so the token must live only in the latter."""
    monkeypatch.setenv("PAPERCLIP_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("PAPERCLIP_API_KEY", "k")
    m = _load(rel)
    req = _captured_request(monkeypatch, m, lambda: call(m))
    assert "Authorization" not in req.headers
    assert "Authorization" in req.unredirected_hdrs


# ── zip size caps ───────────────────────────────────────────────────────────

def _zip_claiming(name: str, size: int) -> zipfile.ZipFile:
    """An archive whose directory declares `size` bytes for `name`. Reading it
    would allocate that much; the cap must refuse before reading."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, b"x")
    z = zipfile.ZipFile(buf)
    z.getinfo(name).file_size = size
    return z


def test_read_capped_refuses_an_oversized_entry():
    from db.sources import _zip_cap
    z = _zip_claiming("classes.dex", _zip_cap.MAX_ENTRY_BYTES + 1)
    with pytest.raises(ValueError, match="classes.dex"):
        _zip_cap.read_capped(z, "classes.dex")


def test_read_capped_reads_a_normal_entry():
    from db.sources import _zip_cap
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("classes.dex", b"dex\n035")
    with zipfile.ZipFile(buf) as z:
        assert _zip_cap.read_capped(z, "classes.dex") == b"dex\n035"


def test_check_total_refuses_an_archive_that_expands_too_far(tmp_path, monkeypatch):
    from db.sources import _zip_cap
    p = tmp_path / "bomb.apk"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.bin", b"\0" * 4096)
    monkeypatch.setattr(_zip_cap, "MAX_TOTAL_BYTES", 1024)
    with pytest.raises(ValueError, match="bomb.apk"):
        _zip_cap.check_total(p)


@pytest.mark.parametrize("rel", [
    "db/sources/cohort3_bletracker.py",
    "db/sources/cohort4_smartlock.py",
    "db/sources/cohort6_petkid.py",
    "db/sources/cohort2_alpr_copcar.py",
    "db/sources/cohort3_drones.py",
])
def test_every_apk_reader_goes_through_the_cap(rel):
    src = (REPO / rel).read_text(encoding="utf-8")
    assert "z.read(" not in src and "inner.read(" not in src
    assert "_zip_cap" in src


# ── drone harvest commit pin ────────────────────────────────────────────────

def test_drone_harvest_refuses_to_archive_an_unpinned_commit(tmp_path, monkeypatch):
    m = _load("scripts/mac366_drone_harvest_fetch.py")
    monkeypatch.setattr(m, "ROOT", tmp_path)

    class _R:
        stdout = "f" * 40 + "\n"

    monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: _R())
    with pytest.raises(SystemExit, match="pinned"):
        m.pin_repos("20261213T000000Z")
    assert not list(tmp_path.rglob("*.tar.gz"))


# ── Legistar OData quoting ──────────────────────────────────────────────────

def test_legistar_filter_doubles_single_quotes():
    from urllib.parse import parse_qs, urlparse

    from db.sources import council_minutes
    url = council_minutes._build_legistar_url("x", "O'Brien Systems")
    f = parse_qs(urlparse(url).query)["$filter"][0]
    assert f == "substringof('O''Brien Systems',MatterTitle)"
