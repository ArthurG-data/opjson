"""Compare live stamped UUIDs against an earlier git revision to emit dist/Changes.json, dist/Changes.json.gz, and dist/CHANGES.md.

    uv run python tools/changelog.py [--since REV] [--version 0.6.0] [--date YYYY-MM-DD] [--dist dist]

For each UUID kind in uuids.KINDS (sets, printings, versions, illustrations, cards, oracles, products), reports:
  added     UUIDs live now that were not live at REV.
  retired   UUIDs live at REV that are no longer live now.
  rekeyed   UUIDs live in both whose identity key changed (e.g. a TCGplayer printing matched to Bandai).
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import json
import tempfile
from collections.abc import Mapping
from pathlib import Path

import check_losses
import opjson
import uuids

DIST = opjson.ROOT / "dist"
SHOWN = 25


def empty_live() -> dict[str, dict[str, str]]:
    return {kind: {} for kind in uuids.KINDS}


def live_by_uuid(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict]) -> dict[str, dict[str, str]]:
    """{kind: {uuid: identity_key}} for every live stamped record in sets/files/sealed."""
    out: dict[str, dict[str, str]] = {}
    for kind, records in uuids._live(sets, files, sealed).items():
        by_uid: dict[str, str] = {}
        for record in records.values():
            held = uuids._held(kind, record)
            if not held:
                continue
            uid = next(iter(sorted(held)))
            by_uid[uid] = uuids.identity(kind, record)
        out[kind] = by_uid
    return out


def live_at(rev: str) -> dict[str, dict[str, str]]:
    """Live stamped UUID map at git revision `rev`."""
    with tempfile.TemporaryDirectory(prefix="opjson-changelog-") as tmp:
        sets, files, sealed = check_losses.load_at(rev, Path(tmp))
    return live_by_uuid(sets, files, sealed)


def _as_uuid_map(source: Mapping) -> dict[str, dict[str, str]]:
    """Accept either a live `{kind: {uuid: key}}` map or a `data/uuids.json` registry shape."""
    out: dict[str, dict[str, str]] = {}
    for kind in uuids.KINDS:
        entry = source.get(kind) or {}
        if isinstance(entry, Mapping) and "keys" in entry and isinstance(entry["keys"], Mapping):
            out[kind] = {uid: key for key, uid in entry["keys"].items()}
        else:
            out[kind] = dict(entry)
    return out


def changes(before: Mapping, after: Mapping) -> dict[str, dict]:
    """{kind: {"added": [uuid], "retired": [uuid], "rekeyed": [{"uuid", "from", "to"}]}}."""
    old_all = _as_uuid_map(before)
    new_all = _as_uuid_map(after)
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
    first = not any(_as_uuid_map(before).values())
    data = changes(before, after)
    meta = {"version": version, "date": date, "since": None if first else since}
    payload = json.dumps({"meta": meta, "data": data}, ensure_ascii=False, sort_keys=True).encode("utf-8")
    dist.mkdir(parents=True, exist_ok=True)
    opjson.write_atomic(dist / "Changes.json", payload)
    opjson.write_atomic(dist / "Changes.json.gz", gzip.compress(payload, mtime=0))
    opjson.write_atomic(dist / "CHANGES.md", markdown(data, since, first))
    return data


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Build dist/Changes.json and dist/CHANGES.md from live UUID history.")
    ap.add_argument("--since", metavar="REV", help="previous release tag or git ref")
    ap.add_argument("--version", default="0.0.0-dev")
    ap.add_argument("--date", default=datetime.datetime.now(datetime.UTC).date().isoformat())
    ap.add_argument("--dist", type=Path, default=DIST)
    args = ap.parse_args(argv)

    before = live_at(args.since) if args.since else empty_live()
    after = live_by_uuid(opjson.load_sets(), opjson.load_cards(), opjson.load_sealed())
    data = write(before, after, since=args.since, version=args.version, date=args.date, dist=args.dist)
    print(f"{args.dist}/Changes.json written: " + ", ".join(
        f"{k} +{len(d['added'])} -{len(d['retired'])} ~{len(d['rekeyed'])}" for k, d in data.items()))


if __name__ == "__main__":
    main()
