"""Write the release assets to dist/: AllSets.json, AllCards.json, AllPrintings.json, AllProducts.json, AllRules.json,
AllTranslations.json, Uuids.json, AllUuids.json and Legality.json, their release schemas (AllSets.schema.json, ...),
the copies of the two schemas they extend (dataset_release.schema.json, dataset_uuids.schema.json), a gzip copy of
each, and SHA256SUMS. Refuses to build invalid data, data whose UUIDs are not the ones data/uuids.json gives (run
tools/uuids.py), a record file its release schema refuses (tools/release_schema.py), or a Uuids.json that does not
describe the records (tools/uuids_file.py).

Uuids.json is the UUID registry in the shape the four datasets share. AllUuids.json is the registry as opjson
published it before Uuids.json, the raw keys and bridges, and stays as it was until its readers have moved: a reader
that stored an id opjson no longer uses (a printing Bandai listed after TCGplayer sold it) finds the record's UUID in
its bridges.

meta.date is the UTC day of the last commit that changed sets/, data/, legality/ or rules/, so building one commit
twice, on any day, gives the same bytes and the same SHA256SUMS. It needs the whole git history.

    uv run python tools/build.py --version 0.1.0
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import legality
import opjson
import release_schema
import sources
import uuids
import uuids_file

DIST = opjson.ROOT / "dist"
DATA_PATHS = ("sets", "data", "legality", "rules")


class Invalid(Exception):
    pass


def outputs(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], formats: dict, designations: dict,
            bans: dict, meta: dict, registry: dict, rules: dict[str, dict] | None = None,
            translations: dict | None = None, sources_manifest: dict | None = None) -> dict[str, dict]:
    """{file name: document} for the release data files and their release schemas. Raises
    Invalid, listing every problem, when the cards, their UUIDs, the legality data, the rules data, the
    translations, or sources.json are invalid, or a file breaks its release schema, so that a build writes every file
    or none."""
    errors = opjson.validate(sets, files, sealed) or uuids.errors(sets, files, sealed, registry)
    flat = opjson.flatten(sets, files, sealed)
    if not errors:
        errors = legality.validate(formats, designations, bans, set(flat["cards"]), check_schemas=True)
    if not errors and rules is not None:
        errors = opjson.validate_rules(rules, set(flat["cards"]))
    if not errors and translations is not None:
        errors = opjson.validate_translations(translations)
    if not errors and sources_manifest:
        errors = sources.problems(sources_manifest)
    release_meta = {**meta, "sources": sources.meta_sources(sources_manifest)} if sources_manifest else dict(meta)
    if not errors:
        c_leg, c_pairs, p_leg = legality.compute_legalities(flat, formats, designations, bans, release_meta["date"])
        for number, card in flat["cards"].items():
            card["legalities"] = c_leg[number]
            if number in c_pairs:
                card["bannedPairs"] = c_pairs[number]
        for pid, printing in flat["printings"].items():
            printing["legalities"] = p_leg[pid]
    docs = release_schema.documents(flat, release_meta)
    uuids_doc = uuids_file.document(flat, registry, release_meta) if not errors else {}
    legality_doc = {"meta": release_meta, "data": {
        "formats": formats["formats"],
        "blockDesignations": [{"source": designations["source"], **d} for d in designations["designations"]],
        "bans": bans["events"]}}
    rules_doc = {"meta": release_meta, "data": rules} if (not errors and rules is not None) else None
    translations_doc = {"meta": release_meta, "data": translations} if (not errors and translations is not None) else None
    if not errors:
        errors = (release_schema.errors(docs)
                  or uuids_file.errors(uuids_doc, flat)
                  or release_schema.legality_errors(legality_doc))
    if not errors and rules_doc is not None:
        errors = release_schema.rules_errors(rules_doc)
    if not errors and translations_doc is not None:
        errors = release_schema.translations_errors(translations_doc)
    if errors:
        raise Invalid("\n".join(errors))
    docs["Uuids.json"] = uuids_doc
    docs["AllUuids.json"] = {"meta": release_meta, "data": registry}
    docs["Legality.json"] = legality_doc
    extra_schemas: dict[str, dict] = {"Legality.schema.json": release_schema.legality_schema()}
    if rules_doc is not None:
        docs["AllRules.json"] = rules_doc
        extra_schemas["AllRules.schema.json"] = release_schema.rules_schema()
    if translations_doc is not None:
        docs["AllTranslations.json"] = translations_doc
        extra_schemas["AllTranslations.schema.json"] = release_schema.translations_schema()
    return docs | release_schema.schemas() | extra_schemas


def assets(docs: dict[str, dict]) -> dict[str, bytes]:
    """{asset name: bytes} for every file a release attaches: each document of outputs(), the shared schemas as
    schema/release/ has them, a gzip copy of each, and SHA256SUMS, one line per other asset. The gzip copies hold
    no time or file name, so the same documents always give the same bytes."""
    out = {name: (json.dumps(doc, ensure_ascii=False, indent=2) + "\n" if name.endswith(".schema.json")
                  else json.dumps(doc, ensure_ascii=False, sort_keys=True)).encode("utf-8")
           for name, doc in docs.items()}
    out |= {name: (release_schema.SHARED / name).read_bytes() for name in release_schema.SHARED_FILES}
    out |= {f"{name}.gz": gzip.compress(data, mtime=0) for name, data in out.items()}
    out["SHA256SUMS"] = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                                for name, data in sorted(out.items())).encode("utf-8")
    return out


def write(files: dict[str, bytes], dist: Path = DIST) -> None:
    dist.mkdir(exist_ok=True)
    for name, data in files.items():
        opjson.write_atomic(dist / name, data)


def data_date(root: Path = opjson.ROOT) -> str:
    """meta.date: the UTC day of the last commit that changed sets/, data/, legality/ or rules/. Refuses a shallow
    clone, where the oldest commit fetched looks as if it added every file."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    if git("rev-parse", "--is-shallow-repository") == "true":
        raise Invalid("meta.date needs the whole git history, and this clone is shallow (git fetch --unshallow)")
    stamp = git("log", "-1", "--format=%ct", "--", *DATA_PATHS)
    if not stamp:
        raise Invalid("meta.date: no commit changed sets/, data/, legality/ or rules/")
    return datetime.datetime.fromtimestamp(int(stamp), datetime.UTC).date().isoformat()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="0.0.0-dev")
    args = ap.parse_args()
    try:
        meta = {"version": args.version, "date": data_date()}
        docs = outputs(opjson.load_sets(), opjson.load_cards(), opjson.load_sealed(), *legality.load(), meta,
                       uuids.load(), rules=opjson.load_rules(), translations=opjson.load_translations(),
                       sources_manifest=sources.load() or None)
    except Invalid as e:
        sys.exit(f"refusing to build:\n{e}")
    files = assets(docs)
    write(files)
    data = {name: len(docs[name]["data"]) for name in release_schema.RECORD_FILES}
    extras = "".join(f", {name}" for name in ("AllRules.json", "AllTranslations.json") if name in docs)
    print(f"dist/ written, {len(files)} files dated {meta['date']}: {data['AllSets.json']} sets, "
          f"{data['AllCards.json']} cards, {data['AllPrintings.json']} printings, {data['AllProducts.json']} sealed "
          f"products, Uuids.json, AllUuids.json, Legality.json{extras}, the schemas, their gzip copies and SHA256SUMS")


if __name__ == "__main__":
    main()
