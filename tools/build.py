"""Write the release assets to dist/: AllSets.json, AllCards.json, AllPrintings.json, AllProducts.json, Uuids.json,
AllUuids.json and Legality.json, the release schema of each of the four record files (AllSets.schema.json, ...), the
copies of the two schemas they extend (dataset_release.schema.json, dataset_uuids.schema.json), a gzip copy of each,
and SHA256SUMS. Refuses to build invalid data, data whose UUIDs are not the ones data/uuids.json gives (run
tools/uuids.py), a record file its release schema refuses (tools/release_schema.py), or a Uuids.json that does not
describe the records (tools/uuids_file.py).

Uuids.json is the UUID registry in the shape the four datasets share. AllUuids.json is the registry as opjson
published it before Uuids.json, the raw keys and bridges, and stays as it was until its readers have moved: a reader
that stored an id opjson no longer uses (a printing Bandai listed after TCGplayer sold it) finds the record's UUID in
its bridges.

meta.date is the UTC day of the last commit that changed sets/, data/ or legality/, so building one commit twice,
on any day, gives the same bytes and the same SHA256SUMS. It needs the whole git history.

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
import uuids
import uuids_file

DIST = opjson.ROOT / "dist"
DATA_PATHS = ("sets", "data", "legality")


class Invalid(Exception):
    pass


def outputs(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], formats: dict, designations: dict,
            bans: dict, meta: dict, registry: dict) -> dict[str, dict]:
    """{file name: document} for the seven data files and the release schemas of the four record files. Raises
    Invalid, listing every problem, when the cards, their UUIDs or the legality data are invalid, or a record file
    breaks its release schema, so that a build writes every file or none."""
    errors = opjson.validate(sets, files, sealed) or uuids.errors(sets, files, sealed, registry)
    flat = opjson.flatten(sets, files, sealed)
    if not errors:
        errors = legality.validate(formats, designations, bans, set(flat["cards"]))
    docs = release_schema.documents(flat, meta)
    uuids_doc = uuids_file.document(flat, registry, meta) if not errors else {}
    if not errors:
        errors = release_schema.errors(docs) or uuids_file.errors(uuids_doc, flat)
    if errors:
        raise Invalid("\n".join(errors))
    docs["Uuids.json"] = uuids_doc
    docs["AllUuids.json"] = {"meta": meta, "data": registry}
    docs["Legality.json"] = {"meta": meta, "data": {
        "formats": formats["formats"],
        "blockDesignations": [{"source": designations["source"], **d} for d in designations["designations"]],
        "bans": bans["events"]}}
    return docs | release_schema.schemas()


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
    """meta.date: the UTC day of the last commit that changed sets/, data/ or legality/. Refuses a shallow clone,
    where the oldest commit fetched looks as if it added every file."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    if git("rev-parse", "--is-shallow-repository") == "true":
        raise Invalid("meta.date needs the whole git history, and this clone is shallow (git fetch --unshallow)")
    stamp = git("log", "-1", "--format=%ct", "--", *DATA_PATHS)
    if not stamp:
        raise Invalid("meta.date: no commit changed sets/, data/ or legality/")
    return datetime.datetime.fromtimestamp(int(stamp), datetime.UTC).date().isoformat()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="0.0.0-dev")
    args = ap.parse_args()
    try:
        meta = {"version": args.version, "date": data_date()}
        docs = outputs(opjson.load_sets(), opjson.load_cards(), opjson.load_sealed(), *legality.load(), meta,
                       uuids.load())
    except Invalid as e:
        sys.exit(f"refusing to build:\n{e}")
    files = assets(docs)
    write(files)
    data = {name: len(docs[name]["data"]) for name in release_schema.RECORD_FILES}
    print(f"dist/ written, {len(files)} files dated {meta['date']}: {data['AllSets.json']} sets, "
          f"{data['AllCards.json']} cards, {data['AllPrintings.json']} printings, {data['AllProducts.json']} sealed "
          "products, Uuids.json, AllUuids.json, Legality.json, the schemas, their gzip copies and SHA256SUMS")


if __name__ == "__main__":
    main()
