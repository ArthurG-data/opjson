import copy
import subprocess
import urllib.error
import uuid as uuidlib

import pytest

import opjson
import uuids
import uuids_file
import validate


class _Answer:
    def close(self):
        pass


def _urlopen(answers, calls):
    """A urlopen that raises or answers from `answers` in order and records each call."""
    def fake(req, timeout):
        calls.append(req.full_url)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return _Answer()
    return fake


def _http(code):
    return urllib.error.HTTPError("https://x", code, "err", {}, None)


def test_a_5xx_is_retried_and_a_later_answer_passes(monkeypatch):
    calls = []
    monkeypatch.setattr(validate.urllib.request, "urlopen", _urlopen([_http(502), _http(503), "ok"], calls))
    monkeypatch.setattr(validate.time, "sleep", lambda s: None)
    assert validate.head_status("https://x/a.png") is None
    assert len(calls) == 3


def test_a_4xx_is_final_without_a_retry(monkeypatch):
    calls = []
    monkeypatch.setattr(validate.urllib.request, "urlopen", _urlopen([_http(404)], calls))
    assert validate.head_status("https://x/a.png") == 404
    assert len(calls) == 1


def test_a_429_is_retried_and_a_later_answer_passes(monkeypatch):
    calls = []
    monkeypatch.setattr(validate.urllib.request, "urlopen", _urlopen([_http(429), "ok"], calls))
    monkeypatch.setattr(validate.time, "sleep", lambda s: None)
    assert validate.head_status("https://x/a.png") is None
    assert len(calls) == 2


def test_a_server_that_keeps_failing_reports_its_last_status(monkeypatch):
    calls = []
    answers = [_http(502), urllib.error.URLError("reset"), _http(500)]
    monkeypatch.setattr(validate.urllib.request, "urlopen", _urlopen(answers, calls))
    monkeypatch.setattr(validate.time, "sleep", lambda s: None)
    assert validate.head_status("https://x/a.png") == 500


def test_image_errors_checks_only_bandai_printings_and_names_each_failure(monkeypatch):
    _use_clock(monkeypatch)
    printings = {
        "OP01-002": {"source": "bandai", "image": "https://b/OP01-002.png"},
        "OP01-001": {"source": "bandai", "image": "https://b/OP01-001.png"},
        "OP01-003": {"source": "bandai", "image": "https://b/OP01-003.png"},
        "OP01-001~tcg9": {"source": "tcgplayer", "image": "https://t/9.jpg"},
    }
    statuses = {"https://b/OP01-001.png": 404, "https://b/OP01-002.png": None, "https://b/OP01-003.png": 0}
    seen = []

    def head(url):
        seen.append(url)
        return statuses[url]

    assert validate.image_errors(printings, head=head, workers=2) == [
        "printing OP01-001: Bandai image answers 404",
        "printing OP01-003: Bandai image answers nothing",
    ]
    assert set(seen) == set(statuses)


def test_a_product_gone_from_tcgplayer_is_an_error_on_printings_and_sealed_products():
    flat = {"printings": {"OP01-001": {"identifiers": {"tcgplayerProductIds": [1, 2]}}, "OP01-002": {}},
            "products": {"op01-booster-box": {"identifiers": {"tcgplayerProductIds": [3]}}}}
    assert validate.gone_products({1, 2, 3}, flat) == []
    assert validate.gone_products({1}, flat) == [
        "printing OP01-001: TCGplayer product 2 is gone from category 68",
        "sealed product op01-booster-box: TCGplayer product 3 is gone from category 68"]


_SETS = [{"id": "OP01", "type": "booster", "releases": [
    {"language": "en", "name": "Romance Dawn", "source": "https://example.com/op01"}]}]


def _files():
    return {"OP01": {"cards": [{"number": "OP01-001", "name": "Zoro", "names": {"en": "Zoro"}, "category": "Leader",
                                "printings": [{"id": "OP01-001", "set": "OP01", "rarity": "L",
                                               "image": "https://example.com/a.png", "source": "bandai"}]}]}}


def _repo(tmp_path, monkeypatch):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q")
    git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "before")
    monkeypatch.setattr(opjson, "ROOT", tmp_path)
    monkeypatch.setattr(uuids, "REGISTRY", tmp_path / "data" / "uuids.json")
    return git


def test_registry_at_a_commit_before_the_registry_is_empty(tmp_path, monkeypatch):
    _repo(tmp_path, monkeypatch)
    assert validate.registry_at("HEAD") == uuids.empty()


def test_registry_at_reads_the_registry_a_commit_holds(tmp_path, monkeypatch):
    git = _repo(tmp_path, monkeypatch)
    registry = uuids.empty()
    registry["cards"]["keys"]["id:OP01-001"] = "u"
    uuids.save(registry, tmp_path / "data" / "uuids.json")
    git("add", "data/uuids.json")
    git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "registry")
    assert validate.registry_at("HEAD")["cards"]["keys"] == {"id:OP01-001": "u"}


def test_registry_at_an_unknown_ref_exits(tmp_path, monkeypatch):
    _repo(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="no such commit"):
        validate.registry_at("nope")


def test_the_schemas_accept_uuid_version_id_and_oracle_id_and_require_uuid():
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    assert any("has no uuid" in e for e in validate.offline_errors(sets, files, sealed, registry))
    uuids.assign(sets, files, sealed, registry)
    assert opjson.validate(sets, files) == []
    assert validate.offline_errors(sets, files, sealed, registry) == []
    files["OP01"]["cards"][0]["oracleId"] = "not-a-uuid"
    assert any("oracleId" in e and "is not a 'uuid'" in e for e in opjson.validate(sets, files))


def test_offline_errors_with_an_earlier_registry_refuses_a_changed_uuid():
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    uuids.assign(sets, files, sealed, registry)
    before = copy.deepcopy(registry)
    before["printings"]["keys"]["bandai:en:OP01-001"] = str(uuidlib.uuid4())
    found = validate.offline_errors(sets, files, sealed, registry, before)
    assert any("its uuid changed" in e for e in found)


def test_offline_errors_accepts_a_changed_uuid_a_settlement_names():
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    uuids.assign(sets, files, sealed, registry)
    before = copy.deepcopy(registry)
    before["printings"]["keys"]["bandai:en:OP01-001"] = str(uuidlib.uuid4())
    settled = {"printings": {"bandai:en:OP01-001": "settled by hand"}}
    assert validate.offline_errors(sets, files, sealed, registry, before, settled) == []


def test_offline_errors_checks_the_record_files_a_build_would_write(monkeypatch):
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    uuids.assign(sets, files, sealed, registry)
    number, flatten = files["OP01"]["cards"][0]["number"], opjson.flatten

    def flatten_with_a_wrong_card_id(*args):
        flat = flatten(*args)
        flat["cards"][number]["id"] = "OP99-999"
        return flat
    monkeypatch.setattr(opjson, "flatten", flatten_with_a_wrong_card_id)
    assert validate.offline_errors(sets, files, sealed, registry) == [
        f"AllCards.json: {number}: id is OP99-999, not its key"]


def test_offline_errors_checks_the_uuids_json_a_build_would_write(monkeypatch):
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    uuids.assign(sets, files, sealed, registry)
    document = uuids_file.document

    def document_without_the_sets(flat, registry, meta):
        doc = document(flat, registry, meta)
        doc["data"]["sets"] = {}
        return doc
    monkeypatch.setattr(uuids_file, "document", document_without_the_sets)
    assert any("set OP01" in e and "not in Uuids.json" in e for e in validate.offline_errors(sets, files, sealed, registry))


def test_offline_errors_validates_sources_manifest():
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    uuids.assign(sets, files, sealed, registry)
    good = {"bandai": {"en": {"pages": 1, "fetchedThrough": "2026-12-13"}}}
    assert validate.offline_errors(sets, files, sealed, registry, sources_manifest=good) == []
    bad = {"unknown": {}}
    assert any("sources.json" in e for e in validate.offline_errors(sets, files, sealed, registry, sources_manifest=bad))


def test_image_errors_skips_exact_broken_image_match_only():
    printings = {
        "OP01-001": {"source": "bandai", "image": "https://b/dead.png"},
        "OP01-002": {"source": "bandai", "image": "https://b/replaced.png"},
    }
    seen = []

    def head(url):
        seen.append(url)
        return 404

    broken = {
        "OP01-001": "https://b/dead.png",
        "OP01-002": "https://b/old-dead.png",
    }
    assert validate.image_errors(printings, head=head, workers=2, broken_images=broken) == [
        "printing OP01-002: Bandai image answers 404",
    ]
    assert seen == ["https://b/replaced.png"]


def test_offline_errors_validates_broken_images_in_ignore():
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    uuids.assign(sets, files, sealed, registry)
    good = {"brokenImages": {"OP01-001": {"image": "https://example.com/a.png", "why": "upstream 404"}}}
    assert validate.offline_errors(sets, files, sealed, registry, ignore=good) == []
    bad = {"brokenImages": {"NOPE-001": {"image": "", "why": ""}}}
    errs = validate.offline_errors(sets, files, sealed, registry, ignore=bad)
    assert any("not a live printing" in e for e in errs)
    assert any("image" in e for e in errs)
    assert any("why" in e for e in errs)


def test_keepalive_head_reuses_connection_reconnects_stale_and_follows_redirects(monkeypatch):
    import http.client

    class FakeResp:
        def __init__(self, status, headers=None, will_close=False):
            self.status = status
            self._headers = {k.lower(): v for k, v in (headers or {}).items()}
            self.will_close = will_close

        def getheader(self, name, default=None):
            return self._headers.get(name.lower(), default)

        def read(self):
            return b""

    opened = []
    scripts = [
        # Conn 1: 200 OK, then stale RemoteDisconnected on reused socket
        [FakeResp(200), http.client.RemoteDisconnected("closed")],
        # Conn 2 (reopened transparently): 200 OK, then 302 redirect, then 429, then 200 OK, then 404
        [FakeResp(200), FakeResp(302, {"Location": "/final.png"}), FakeResp(200),
         FakeResp(429), FakeResp(200), FakeResp(404)],
    ]

    class FakeConn:
        def __init__(self, script):
            self.script = script
            self.closed = False
            self.paths = []

        def request(self, method, path, headers=None):
            assert method == "HEAD"
            self.paths.append(path)

        def getresponse(self):
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        def close(self):
            self.closed = True

    def factory(scheme, netloc, timeout):
        conn = FakeConn(scripts[len(opened)])
        opened.append(conn)
        return conn

    monkeypatch.setattr(validate.time, "sleep", lambda s: None)
    with validate._KeepAliveHead(tries=3, conn_factory=factory) as head:
        assert head("https://cdn.example/a.png") is None
        # Stale keep-alive socket triggers transparent reconnect on Conn 2 without failing.
        assert head("https://cdn.example/b.png") is None
        # Follows 302 redirect on Conn 2.
        assert head("https://cdn.example/redir.png") is None
        # Retries 429 on Conn 2 and passes.
        assert head("https://cdn.example/rate.png") is None
        # 404 is final without retry.
        assert head("https://cdn.example/missing.png") == 404

    assert len(opened) == 2
    assert opened[0].closed and opened[1].closed
    assert opened[0].paths == ["/a.png", "/b.png"]
    assert opened[1].paths == ["/b.png", "/redir.png", "/final.png", "/rate.png", "/rate.png", "/missing.png"]




class _Clock:
    """A monotonic clock that only sleep() and the fake HEADs move."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _use_clock(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(validate.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(validate.time, "sleep", clock.sleep)
    return clock


def test_a_host_that_stalls_stops_at_its_budget(monkeypatch):
    clock, calls = _use_clock(monkeypatch), []

    def stalled(url):
        calls.append(url)
        clock.now += 60
        return 0

    urls = [f"https://cn/{n}.png" for n in range(5000)]
    statuses = validate.host_statuses("cn", urls, stalled, workers=1, budget=600)
    assert len(calls) == 10
    assert set(statuses) == set(urls)
    assert set(statuses.values()) == {0}


def test_an_image_without_an_answer_is_asked_again_after_the_others(monkeypatch):
    _use_clock(monkeypatch)
    answers = {"https://cn/a.png": [0, 503, None], "https://cn/b.png": [None], "https://cn/c.png": [404]}
    calls = []

    def head(url):
        calls.append(url)
        return answers[url].pop(0)

    assert validate.host_statuses("cn", list(answers), head, workers=1, budget=600) == {
        "https://cn/a.png": None, "https://cn/b.png": None, "https://cn/c.png": 404}
    assert calls == ["https://cn/a.png", "https://cn/b.png", "https://cn/c.png", "https://cn/a.png", "https://cn/a.png"]


def test_an_image_that_never_answers_is_still_a_failure(monkeypatch):
    _use_clock(monkeypatch)
    calls = []

    def head(url):
        calls.append(url)
        return 503

    assert validate.host_statuses("cn", ["https://cn/a.png"], head, workers=1, budget=600) == {"https://cn/a.png": 503}
    assert len(calls) == validate.IMAGE_PASSES


def test_image_errors_sums_up_a_host_that_gives_no_answer_and_names_each_dead_image(monkeypatch):
    _use_clock(monkeypatch)
    printings = {f"OP01-{n:03}": {"source": "bandai", "image": f"https://cn/{n}.png"} for n in range(50)}
    printings["OP02-001"] = {"source": "bandai", "image": "https://en/1.png"}
    printings["OP02-002"] = {"source": "bandai", "image": "https://en/2.png"}
    statuses = {"https://en/1.png": None, "https://en/2.png": 404}
    assert validate.image_errors(printings, head=lambda url: statuses.get(url, 0), workers=2) == [
        "cn: 50 of 50 Bandai images gave no answer, so they are unchecked. Run this again when the host answers.",
        "printing OP02-002: Bandai image answers 404",
    ]


def test_a_printing_whose_block_is_not_its_english_twins_is_an_error():
    sets, files, sealed, registry = copy.deepcopy(_SETS), _files(), {}, uuids.empty()
    sets[0]["releases"].append({"language": "ja", "name": "ROMANCE DAWN", "source": "https://example.com/ja"})
    files["OP01"]["cards"][0]["names"]["ja"] = "ゾロ"
    printings = files["OP01"]["cards"][0]["printings"]
    printings[0]["block"] = "2"
    printings.append({"id": "OP01-001~ja", "language": "ja", "set": "OP01", "rarity": "L", "block": "1",
                      "image": "https://example.com/ja.png", "source": "bandai", "twinOf": "OP01-001"})
    uuids.assign(sets, files, sealed, registry)
    message = "printing OP01-001~ja: block 1, but its twin OP01-001 has block 2"
    assert opjson.validate(sets, files) == [message]
    printings[1]["block"] = "2"
    assert opjson.validate(sets, files) == []
