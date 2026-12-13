"""Compare data/uuids.json against an earlier git revision to emit dist/Changes.json, dist/Changes.json.gz, and dist/CHANGES.md.

    uv run python tools/changelog.py [--since REV] [--version 0.6.0] [--date YYYY-MM-DD] [--dist dist]

For each UUID kind in uuids.KINDS (sets, printings, versions, illustrations, cards, oracles, products), reports:
  added     UUIDs present now that REV did not contain.
  retired   UUIDs present at REV that are no longer present in the current registry.
  rekeyed   UUIDs present in both whose identity key changed (e.g. a TCGplayer printing matched to Bandai).
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import json
from collections.abc import Mapping
from pathlib import Path

import opjson
import uuids
import validate

DIST = opjson.ROOT / "dist"
SHOWN = 25


def _by_uuid(registry: Mapping) -> dict[str, dict[str, str]]:
    """{kind: {uuid: key}} for every kind in a data/uuids.json registry."""
    out: dict[str, dict[str, str]] = {}
    for kind in uuids.KINDS:
        keys_map = (registry.get(kind) or {}).get("keys") or {}
        out[kind] = {uid: key for key, uid in keys_map.items()}
    return out


def changes(before: Mapping, after: Mapping) -> dict[str, dict]:
    """{kind: {"added": [uuid], "retired": [uuid], "rekeyed": [{"uuid", "from", "to"}]}}."""
    old_all = _by_uuid(before)
    new_all = _by_uuid(after)
    out: dict[str, dict] = {}
    for kind in uuids.KINDS:
        old, new = old_all.get(kind, {}), new_all.get(kind, {})
        added = sorted(uid for uid in new if uid not in old)
        retired = sorted(uid for uid in old if uid not in new)
        rekeyed = [
            {"uuid": uid, "from": old[uid], "to": new[uid]}
            for uid in sorted(uid for uid in new if uid in old and new[uid] != old[uid])
        ]
        out[kind] = {"added": added, "retired": retired, "rekeyed": rekeyed}
    return out


def markdown(data: Mapping[str, dict], since: str | None, first: bool) -> str:
    if first:
        total = sum(len(d["added"]) for d in data.values())
        return (
            f"## UUIDs\n\nInitial UUID changelog: {total:,} live UUIDs recorded across "
            f"{len(data)} kinds. See `Changes.json` for full details.\n"
        )
    lines = [
        f"## Changes since {since}",
        "",
        "| Kind | Added | Retired | Rekeyed |",
        "|---|---:|---:|---:|",
    ]
    for kind, d in data.items():
        lines.append(f"| {kind} | {len(d['added']):,} | {len(d['retired']):,} | {len(d['rekeyed']):,} |")
    for kind, d in data.items():
        shown = [
            *(f"- retired `{uid}`" for uid in d["retired"][:SHOWN]),
            *(f"- rekeyed `{r['uuid']}`: `{r['from']}` -> `{r['to']}`" for r in d["rekeyed"][:SHOWN]),
        ]
        if not shown:
            continue
        lines += ["", f"### {kind}", "", *shown]
        hidden = max(len(d["retired"]) - SHOWN, 0) + max(len(d["rekeyed"]) - SHOWN, 0)
        if hidden:
            lines.append(f"- and {hidden:,} more in `Changes.json`")
    return "\n".join(lines) + "\n"


def write(before: Mapping, after: Mapping, *, since: str | None, version: str, date: str,
          dist: Path = DIST) -> dict[str, dict]:
    """Compute UUID diff and write Changes.json, Changes.json.gz, and CHANGES.md into `dist`."""
    first = not any((before.get(k) or {}).get("keys") for k in uuids.KINDS)
    data = changes(before, after)
    meta = {"version": version, "date": date, "since": None if first else since}
    payload = json.dumps({"meta": meta, "data": data}, ensure_ascii=False, sort_keys=True).encode("utf-8")
    dist.mkdir(parents=True, exist_ok=True)
    opjson.write_atomic(dist / "Changes.json", payload)
    opjson.write_atomic(dist / "Changes.json.gz", gzip.compress(payload, mtime=0))
    opjson.write_atomic(dist / "CHANGES.md", markdown(data, since, first))
    return data


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Build dist/Changes.json and dist/CHANGES.md from UUID registry history.")
    ap.add_argument("--since", metavar="REV", help="previous release tag or git ref")
    ap.add_argument("--version", default="0.0.0-dev")
    ap.add_argument("--date", default=datetime.datetime.now(datetime.UTC).date().isoformat())
    ap.add_argument("--dist", type=Path, default=DIST)
    args = ap.parse_args(argv)

    before = validate.registry_at(args.since) if args.since else uuids.empty()
    data = write(before, uuids.load(), since=args.since, version=args.version, date=args.date, dist=args.dist)
    print(f"{args.dist}/Changes.json written: " + ", ".join(
        f"{k} +{len(d['added'])} -{len(d['retired'])} ~{len(d['rekeyed'])}" for k, d in data.items()))


if __name__ == "__main__":
    main()
