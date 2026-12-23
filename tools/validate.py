"""Check sets/sets.json and data/cards against the schemas and each other. Exits 1 on any problem.

    uv run python tools/validate.py [--since REF] [--online [--images]]

Every record must carry the UUID data/uuids.json gives it (run tools/uuids.py after the import tools), and the four
record files and Uuids.json a build would write must pass what build.py checks: every record's id is its key, each
file matches its release schema (tools/release_schema.py), and Uuids.json lists every live record once
(tools/uuids_file.py). --since also checks that no UUID data/uuids.json gave at git REF was
dropped or changed: a UUID, once given, never changes.

--online also asks TCGCSV whether every TCGplayer product id, on a printing or a sealed product, still exists in
category 68. --images also asks Bandai whether every Bandai printing's image is still served across all 5 portals
(~22,400 requests), so CI runs it only for a release tag. They go IMAGE_WORKERS at a time to each host. An image that
gets a 429, a 5xx or no answer is asked again after the host's other images, up to IMAGE_PASSES times. A host has
IMAGE_BUDGET seconds in all, so one that stalls fails the check and does not hang it.
"""
from __future__ import annotations

import argparse
import collections
import http.client
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import decisions
import legality
import opjson
import release_schema
import sources
import tcgcsv
import uuids
import uuids_file

USER_AGENT = opjson.USER_AGENT
# The meta of the record files checked here. build.py stamps the real version and date.
CHECK_META = {"version": "0.0.0-dev", "date": "2000-01-01"}
IMAGE_WORKERS = 6
IMAGE_TRIES = 3
IMAGE_PASSES = 4
IMAGE_PASS_PAUSE = 30
IMAGE_TIMEOUT = 10
# A slow spell at Bandai CN's host needs about 40 minutes for its 5,300 images. A good day needs 6.
IMAGE_BUDGET = 45 * 60
# With more images than this unanswered, a host gets one message and not one for each image.
UNANSWERED_NAMED = 20


def online_errors(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict] | None = None,
                  images: bool = False) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="opjson-online-") as tmp:
        cache = Path(tmp)
        live = {p.product_id for g in tcgcsv.groups(cache) for p in tcgcsv.products(g["groupId"], cache)}
    flat = opjson.flatten(sets, files, sealed)
    errors = gone_products(live, flat)
    if images:
        errors += image_errors(flat["printings"], broken_images=decisions.broken_images())
    return errors


def gone_products(live: set[int], flat: dict[str, dict]) -> list[str]:
    """A message for each TCGplayer product id, on a printing or a sealed product, that category 68 no longer
    lists."""
    errors = []
    for kind, key in (("printing", "printings"), ("sealed product", "products")):
        for item_id, item in flat[key].items():
            for product_id in item.get("identifiers", {}).get("tcgplayerProductIds", []):
                if product_id not in live:
                    errors.append(f"{kind} {item_id}: TCGplayer product {product_id} is gone from category 68")
    return errors


def head_status(url: str, tries: int = IMAGE_TRIES) -> int | None:
    """None when the URL answers, else the last status (0 when no answer came). A 4xx other than 429 is final; a
    429, 5xx, timeout or dropped connection is tried again after a pause that doubles each time."""
    status = 0
    for attempt in range(tries):
        if attempt:
            time.sleep(2 ** attempt)
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        try:
            urllib.request.urlopen(req, timeout=30).close()
            return None
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                return e.code
            status = e.code
        except (urllib.error.URLError, TimeoutError):
            status = 0
    return status


class _KeepAliveHead:
    """Thread-safe HTTP/1.1 keep-alive HEAD checker with transparent stale-socket reconnect and retries."""

    def __init__(self, tries: int = IMAGE_TRIES + 1, timeout: int = 30, conn_factory=None) -> None:
        self.tries = tries
        self.timeout = timeout
        self._conn_factory = conn_factory
        self._local = threading.local()
        self._lock = threading.Lock()
        self._all_conns: set[http.client.HTTPConnection] = set()

    def _conns(self) -> dict[tuple[str, str], http.client.HTTPConnection]:
        conns = getattr(self._local, "conns", None)
        if conns is None:
            conns = {}
            self._local.conns = conns
        return conns

    def _open(self, scheme: str, netloc: str) -> http.client.HTTPConnection:
        if self._conn_factory is not None:
            conn = self._conn_factory(scheme, netloc, self.timeout)
        elif scheme == "http":
            conn = http.client.HTTPConnection(netloc, timeout=self.timeout)
        else:
            conn = http.client.HTTPSConnection(netloc, timeout=self.timeout)
        with self._lock:
            self._all_conns.add(conn)
        return conn

    def _drop(self, key: tuple[str, str]) -> None:
        conn = self._conns().pop(key, None)
        if conn is not None:
            with self._lock:
                self._all_conns.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _request_once(self, url: str) -> int:
        current = url
        for _ in range(5):
            parsed = urllib.parse.urlsplit(current)
            key = (parsed.scheme or "https", parsed.netloc)
            path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
            conns = self._conns()
            reused = key in conns
            conn = conns[key] if reused else self._open(*key)
            conns[key] = conn
            try:
                conn.request("HEAD", path, headers={"User-Agent": USER_AGENT, "Connection": "keep-alive"})
                resp = conn.getresponse()
                resp.read()
            except (http.client.HTTPException, OSError):
                self._drop(key)
                if not reused:
                    raise
                conn = self._open(*key)
                conns[key] = conn
                try:
                    conn.request("HEAD", path, headers={"User-Agent": USER_AGENT, "Connection": "keep-alive"})
                    resp = conn.getresponse()
                    resp.read()
                except (http.client.HTTPException, OSError):
                    self._drop(key)
                    raise
            status = resp.status
            if getattr(resp, "will_close", False) or (resp.getheader("Connection") or "").lower() == "close":
                self._drop(key)
            if status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if loc:
                    current = urllib.parse.urljoin(current, loc)
                    continue
            return status
        return 0

    def __call__(self, url: str) -> int | None:
        status = 0
        for attempt in range(self.tries):
            if attempt:
                time.sleep(2 ** attempt)
            try:
                code = self._request_once(url)
            except (http.client.HTTPException, OSError, TimeoutError):
                status = 0
                continue
            if 200 <= code < 400:
                return None
            if code < 500 and code != 429:
                return code
            status = code
        return status

    def close(self) -> None:
        with self._lock:
            conns, self._all_conns = list(self._all_conns), set()
        for conn in conns:
            try:
                conn.close()
            except OSError:
                pass

    def __enter__(self) -> _KeepAliveHead:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _unanswered(status: int | None) -> bool:
    """Whether a status says nothing about the image: no answer (0), a 429 or a 5xx."""
    return status is not None and (status == 0 or status == 429 or status >= 500)


def host_statuses(host: str, urls: list[str], head, workers: int = IMAGE_WORKERS,
                  budget: float = IMAGE_BUDGET) -> dict[str, int | None]:
    """What head says of each of one host's URLs. The unanswered ones are asked again in a later pass, not on the
    spot, so a stall does not hold a worker. No request starts once budget seconds are gone, and a URL never asked
    keeps 0."""
    start = time.monotonic()
    statuses: dict[str, int | None] = dict.fromkeys(urls, 0)

    def ask(url: str) -> int | None:
        return head(url) if time.monotonic() - start < budget else statuses[url]

    pending = list(statuses)
    for attempt in range(IMAGE_PASSES):
        if attempt:
            time.sleep(IMAGE_PASS_PAUSE)
        with ThreadPoolExecutor(workers) as pool:
            statuses.update(zip(pending, pool.map(ask, pending)))
        asked, pending = len(pending), [url for url in pending if _unanswered(statuses[url])]
        spent = time.monotonic() - start
        print(f"{host}: pass {attempt + 1}, {asked - len(pending)} of {asked} images answered, {spent:.0f}s in all",
              flush=True)
        if not pending or spent >= budget:
            break
    return statuses


def image_errors(printings: dict[str, dict], head=None, workers: int = IMAGE_WORKERS,
                 broken_images: dict[str, str] | None = None) -> list[str]:
    """A message for each Bandai printing whose image is not served, and one for each host that left more than
    UNANSWERED_NAMED images unanswered."""
    if head is None:
        with _KeepAliveHead(tries=1, timeout=IMAGE_TIMEOUT) as checker:
            return image_errors(printings, checker, workers, broken_images)
    skip = broken_images or {}
    by_host: dict[str, dict[str, str]] = collections.defaultdict(dict)
    for pid, p in printings.items():
        if p["source"] == "bandai" and skip.get(pid) != p["image"]:
            by_host[urllib.parse.urlsplit(p["image"]).netloc][pid] = p["image"]
    if not by_host:
        return []
    with ThreadPoolExecutor(len(by_host)) as pool:
        found = dict(zip(by_host, pool.map(
            lambda host: host_statuses(host, list(by_host[host].values()), head, workers), by_host)))
    hosts, images = [], {}
    for host, urls in by_host.items():
        bad = {pid: found[host][url] for pid, url in urls.items() if found[host][url] is not None}
        unanswered = [pid for pid, status in bad.items() if _unanswered(status)]
        if len(unanswered) > UNANSWERED_NAMED:
            hosts.append(f"{host}: {len(unanswered)} of {len(urls)} Bandai images gave no answer, so they are "
                         "unchecked. Run this again when the host answers.")
            for pid in unanswered:
                del bad[pid]
        images.update(bad)
    return sorted(hosts) + [f"printing {pid}: Bandai image answers {status or 'nothing'}"
                            for pid, status in sorted(images.items())]


def registry_at(ref: str) -> dict:
    """data/uuids.json as git ``ref`` has it; empty at a commit from before the registry existed."""
    path = uuids.REGISTRY.relative_to(opjson.ROOT).as_posix()

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=opjson.ROOT, capture_output=True, text=True)
    if git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise SystemExit(f"--since {ref}: git knows no such commit")
    if git("cat-file", "-e", f"{ref}:{path}").returncode != 0:
        return uuids.empty()
    return uuids.parse(git("show", f"{ref}:{path}").stdout)


def offline_errors(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], registry: dict,
                   before: dict | None = None, settlements: dict | None = None,
                   rules: dict[str, dict] | None = None, translations: dict | None = None,
                   legality_data: tuple[dict, dict, dict] | None = None,
                   blocks: dict | None = None, overrides: dict[str, dict] | None = None,
                   sources_manifest: dict | None = None,
                   ignore: dict[str, dict] | None = None) -> list[str]:
    """Every problem found without the network: the data and its references, then every record's UUID against
    registry, then the record files and Uuids.json a build would write, then legality, rules, translations, blocks,
    print overrides, ignore.json brokenImages, and sources.json when given, then, given an earlier registry, any UUID
    it gave that registry dropped or changed, unless settlements (mappings/uuid_settlements.json) names its key."""
    errors = opjson.validate(sets, files, sealed) or uuids.errors(sets, files, sealed, registry)
    if not errors:
        flat = opjson.flatten(sets, files, sealed)
        legality_doc = None
        if legality_data is not None:
            formats, designations, bans = legality_data
            errors = legality.validate(formats, designations, bans, set(flat["cards"]), check_schemas=True)
            if not errors:
                c_leg, c_pairs, p_leg = legality.compute_legalities(flat, formats, designations, bans, CHECK_META["date"])
                for number, card in flat["cards"].items():
                    card["legalities"] = c_leg[number]
                    if number in c_pairs:
                        card["bannedPairs"] = c_pairs[number]
                for pid, printing in flat["printings"].items():
                    printing["legalities"] = p_leg[pid]
                legality_doc = {"meta": CHECK_META, "data": {
                    "formats": formats["formats"],
                    "blockDesignations": [{"source": designations["source"], **d}
                                          for d in designations["designations"]],
                    "bans": bans["events"]}}
        if not errors:
            errors = (release_schema.errors(release_schema.documents(flat, CHECK_META))
                      or uuids_file.errors(uuids_file.document(flat, registry, CHECK_META), flat))
        if not errors and legality_doc is not None:
            errors = release_schema.legality_errors(legality_doc)
        if not errors and rules is not None:
            errors = opjson.validate_rules(rules, set(flat["cards"])) or release_schema.rules_errors(
                {"meta": CHECK_META, "data": rules})
        if not errors and translations is not None:
            errors = opjson.validate_translations(translations) or release_schema.translations_errors(
                {"meta": CHECK_META, "data": translations})
        if not errors and blocks is not None:
            errors = opjson.validate_blocks(blocks)
        if not errors and overrides is not None:
            errors = decisions.validate_overrides(files, overrides)
        if not errors and ignore is not None:
            errors = decisions.validate_broken_images(files, ignore)
        if not errors and sources_manifest is not None:
            errors = sources.problems(sources_manifest)
    if before is not None:
        errors += uuids.history_errors(before, registry, settlements)
    return errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--images", action="store_true", help="with --online, also HEAD every Bandai printing image")
    ap.add_argument("--since", metavar="REF", help="also check that no UUID changed or was dropped since git REF")
    args = ap.parse_args()
    sets, files, sealed = opjson.load_sets(), opjson.load_cards(), opjson.load_sealed()
    errors = offline_errors(sets, files, sealed, uuids.load(), registry_at(args.since) if args.since else None,
                            uuids.load_settlements(), rules=opjson.load_rules(),
                            translations=opjson.load_translations(), legality_data=legality.load(),
                            blocks=opjson.load_blocks(), overrides=decisions.load_print_overrides(),
                            sources_manifest=sources.load() or None, ignore=decisions.load_ignore())
    if not errors and args.online:
        errors = online_errors(sets, files, sealed, images=args.images)
    for e in errors:
        print(e)
    flat = opjson.flatten(sets, files)
    print(f"{len(errors)} problems in {len(flat['sets'])} sets, {len(flat['cards'])} cards, "
          f"{len(flat['printings'])} printings")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
