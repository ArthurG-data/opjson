"""Check sets/sets.json and data/cards against the schemas and each other. Exits 1 on any problem.

    uv run python tools/validate.py [--since REF] [--online [--images]]

Every record must carry the UUID data/uuids.json gives it (run tools/uuids.py after the import tools), and the four
record files and Uuids.json a build would write must pass what build.py checks: every record's id is its key, each
file matches its release schema (tools/release_schema.py), and Uuids.json lists every live record once
(tools/uuids_file.py). --since also checks that no UUID data/uuids.json gave at git REF was
dropped or changed: a UUID, once given, never changes.

--online also asks TCGCSV whether every TCGplayer product id, on a printing or a sealed product, still exists in
category 68. --images also asks Bandai whether every Bandai printing's image is still served across all 5 portals
(~22,400 requests), so CI runs it only for a release tag. They go IMAGE_WORKERS at a time, and a 429, 5xx or a
dropped connection is retried before it counts.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
import urllib.error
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


def online_errors(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict] | None = None,
                  images: bool = False) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="opjson-online-") as tmp:
        cache = Path(tmp)
        live = {p.product_id for g in tcgcsv.groups(cache) for p in tcgcsv.products(g["groupId"], cache)}
    flat = opjson.flatten(sets, files, sealed)
    errors = gone_products(live, flat)
    if images:
        errors += image_errors(flat["printings"])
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


def image_errors(printings: dict[str, dict], head=head_status, workers: int = IMAGE_WORKERS) -> list[str]:
    urls = {pid: p["image"] for pid, p in printings.items() if p["source"] == "bandai"}
    with ThreadPoolExecutor(workers) as pool:
        statuses = dict(zip(urls, pool.map(head, urls.values())))
    return [f"printing {pid}: Bandai image answers {status or 'nothing'}"
            for pid, status in sorted(statuses.items()) if status is not None]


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
                   sources_manifest: dict | None = None) -> list[str]:
    """Every problem found without the network: the data and its references, then every record's UUID against
    registry, then the record files and Uuids.json a build would write, then legality, rules, translations, blocks,
    print overrides, and sources.json when given, then, given an earlier registry, any UUID it gave that registry
    dropped or changed, unless settlements (mappings/uuid_settlements.json) names its key."""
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
                            sources_manifest=sources.load() or None)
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
