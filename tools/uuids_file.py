"""Uuids.json, the UUID registry in the shape the four datasets share (contract version 1, docs/architecture/
DATASET_UUID_CONTRACT.md in AutoMana), built from the flattened records and data/uuids.json.

    {"meta": {"version", "date", "uuidsVersion": 1}, "data": {kind: {uuid: entry}}}

The kinds are printings, oracles, sets, products (the four the contract requires) plus illustrations (opjson's artwork
identity kind). The card level and the versions of data/uuids.json stay out: no reader depends on them. A live entry is
``{"id": <the record's key>}``, and a printing's also has its ``oracleId``. An oracle has no record, so its id is its
card number, the key of its card in AllCards.json (One Piece counts the four-copy deck limit by number).

``aliases`` are the ids a record had before. Each id that data/uuids.json holds under ``id:`` in a kind's keys or
bridges (a printing's and a sealed product's id is in its bridges, a set's in its keys) and that no live record has
belongs to one UUID: the one its bridge names, else the one its key names. An oracle's id is its ``number:`` key.

A UUID no live record holds is retired. data/uuids.json records no successors, so they are read from its bridges:
a retired UUID's key that a bridge now leads to another UUID of the same kind says that UUID took its place
(a minted printing's ``tcgplayer:<product>`` key, once Bandai lists the product). For a retired illustration whose key
``<lang>:<printing uuid>`` points to a printing that later gained a ``twinOf`` or ``artOf`` link, its successor is
that printing's current live ``illustrationId``. A retired entry keeps an id when it has one and, for a printing, the
oracleId its card's bridge to an oracle still says. A successor may itself be retired; a reader follows the chain.

errors() is the build check: the document against dataset_uuids.schema.json, and every live record in it once, live,
under its kind, with its id (and a printing its oracleId), a UUID in two kinds, a successor of another kind and an
id two entries of a kind share.
"""
from __future__ import annotations

import collections
import functools
import json

from jsonschema import Draft202012Validator, FormatChecker

import release_schema

KINDS = ("printings", "oracles", "sets", "products", "illustrations")
MAX_ERRORS = release_schema.MAX_ERRORS
# {kind: its key in opjson.flatten}
RECORDS = {"printings": "printings", "sets": "sets", "products": "products"}


def _prefix(kind: str) -> str:
    return "number:" if kind == "oracles" else "id:"


def live(flat: dict[str, dict]) -> dict[str, dict[str, dict]]:
    """{kind: {UUID: {"id": the record's key, ("oracleId": ...)}}} for the records of ``flat`` (opjson.flatten)."""
    out: dict[str, dict[str, dict]] = {}
    for kind, key in RECORDS.items():
        out[kind] = {r["uuid"]: {"id": rid, **({"oracleId": r["oracleId"]} if kind == "printings" else {})}
                     for rid, r in flat[key].items() if "uuid" in r}
    out["oracles"] = {c["oracleId"]: {"id": c["id"]} for c in flat["cards"].values() if "oracleId" in c}
    illus: dict[str, list[dict]] = collections.defaultdict(list)
    for r in flat["printings"].values():
        if "illustrationId" in r:
            illus[r["illustrationId"]].append(r)
    out["illustrations"] = {}
    for u, members in illus.items():
        # Prefer the canonical art-owner printing (neither twinOf nor artOf); fall back to first id.
        root = next((m for m in members if "twinOf" not in m and "artOf" not in m),
                    min(members, key=lambda m: m["id"]))
        out["illustrations"][u] = {"id": root["id"]}
    return out


def _oracle_of(registry: dict, card_oracles: dict[str, str], printing: str) -> str | None:
    """The oracle of a printing that is gone: its card's oracleId when the card is live, else the oracle the card
    was last on."""
    card = registry["cards"]["bridges"].get(f"printing:{printing}")
    if card is None:
        return None
    return card_oracles.get(card) or registry["oracles"]["bridges"].get(f"card:{card}")


def _printing_illustrations(flat: dict[str, dict], registry: dict) -> dict[str, str]:
    """{printing UUID: current live illustrationId}, including retired printing UUIDs bridged to a live printing."""
    live_map = {p["uuid"]: p["illustrationId"]
                for p in flat["printings"].values() if "uuid" in p and "illustrationId" in p}
    p_reg = registry.get("printings") or {}
    p_keys, p_bridges = p_reg.get("keys") or {}, p_reg.get("bridges") or {}
    for pk, u in p_keys.items():
        if u not in live_map and (target := p_bridges.get(pk)) and (v := live_map.get(target)):
            live_map[u] = v
    return live_map


def _kind(kind: str, now: dict[str, dict], registry: dict, card_oracles: dict[str, str],
          elsewhere: set[str], printing_illustrations: dict[str, str] | None = None) -> dict[str, dict]:
    """The entries of one kind. ``elsewhere`` holds the live UUIDs of the other kinds: a bridge that leads to one is
    not a UUID of this kind."""
    keys, bridges = registry[kind]["keys"], registry[kind]["bridges"]
    prefix = _prefix(kind)
    everyone = (set(keys.values()) | set(bridges.values())) - elsewhere
    valid_targets = everyone | set(now)
    live_ids = {e["id"] for e in now.values()}
    owner: dict[str, str] = {}
    for part in (keys, bridges):  # a bridge says where an id is now, so it comes second and wins
        for k, u in part.items():
            if k.startswith(prefix) and k[len(prefix):] not in live_ids and u not in elsewhere:
                owner[k[len(prefix):]] = u
    ids: dict[str, list[str]] = collections.defaultdict(list)
    for x, u in sorted(owner.items()):
        ids[u].append(x)
    successors: dict[str, set[str]] = collections.defaultdict(set)
    for k, u in keys.items():
        if u not in now:
            if (v := bridges.get(k)) and v != u and v in valid_targets:
                successors[u].add(v)
            elif kind == "illustrations" and printing_illustrations and ":" in k:
                _, puuid = k.split(":", 1)
                if (v := printing_illustrations.get(puuid)) and v != u and v in valid_targets:
                    successors[u].add(v)
    out: dict[str, dict] = {}
    for u in sorted(valid_targets):
        if u in now:
            entry = dict(now[u])
            if ids.get(u):
                entry["aliases"] = ids[u]
        else:
            entry = {"status": "retired", "successors": sorted(successors.get(u, ()))}
            if ids.get(u):
                # the id its identity key names when it has one, else the first: the others are its aliases
                last = next((x for x in ids[u] if keys.get(prefix + x) == u), ids[u][0])
                entry["id"] = last
                if rest := [x for x in ids[u] if x != last]:
                    entry["aliases"] = rest
            if kind == "printings" and (oracle := _oracle_of(registry, card_oracles, u)):
                entry["oracleId"] = oracle
        out[u] = entry
    return out


def document(flat: dict[str, dict], registry: dict, meta: dict) -> dict:
    """Uuids.json for the records of ``flat`` and the registry. ``meta`` is the release's version and date."""
    now = live(flat)
    card_oracles = {c["uuid"]: c["oracleId"] for c in flat["cards"].values() if "uuid" in c and "oracleId" in c}
    printing_illustrations = _printing_illustrations(flat, registry)
    data = {kind: _kind(kind, now[kind], registry, card_oracles,
                        {u for other in KINDS if other != kind for u in now[other]},
                        printing_illustrations if kind == "illustrations" else None) for kind in KINDS}
    return {"meta": {**meta, "uuidsVersion": 1}, "data": data}


@functools.cache
def _validator() -> Draft202012Validator:
    schema = json.loads((release_schema.SHARED / "dataset_uuids.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=release_schema.registry(), format_checker=FormatChecker())


def _label(kind: str, entry: dict) -> str:
    return f"{kind[:-1] if kind != 'oracles' else 'oracle'} {entry['id']}"


def _capped(found: list[str]) -> list[str]:
    return found[:MAX_ERRORS] + ([f"Uuids.json: and {len(found) - MAX_ERRORS} more"] if len(found) > MAX_ERRORS else [])


def errors(doc: dict, flat: dict[str, dict]) -> list[str]:
    """What is wrong with ``doc``, the Uuids.json built from ``flat``: the document against dataset_uuids.schema.json,
    each live record not in it once, live, under its kind, with its id (and a printing its oracleId), a UUID in two
    kinds, a successor that is not a UUID of the same kind, and an id two entries of a kind share. At most
    MAX_ERRORS of each sort."""
    if found := [f"Uuids.json: {e.json_path}: {e.message}" for e in _validator().iter_errors(doc)]:
        return _capped(found)  # the checks below assume the shape the schema describes
    data, expected = doc["data"], live(flat)
    out: list[str] = []
    for kind in KINDS:
        entries, mine = data.get(kind, {}), []
        for u, want in sorted(expected[kind].items(), key=lambda kv: kv[1]["id"]):
            entry, label = entries.get(u), _label(kind, want)
            if entry is None:
                mine.append(f"{label}: its uuid {u} is not in Uuids.json under {kind}")
            elif entry.get("status") == "retired":
                mine.append(f"{label}: its uuid {u} is retired in Uuids.json")
            else:
                if entry["id"] != want["id"]:
                    mine.append(f"{label}: Uuids.json gives its uuid {u} the id {entry['id']}")
                if kind == "printings" and entry["oracleId"] != want["oracleId"]:
                    mine.append(f"{label}: Uuids.json gives its uuid {u} the oracleId {entry['oracleId']}, "
                                f"not {want['oracleId']}")
        mine += [f"Uuids.json {kind}: {_label(kind, e)} ({u}) is live but no record has it"
                 for u, e in sorted(entries.items()) if e.get("status") != "retired" and u not in expected[kind]]
        out += _capped(mine)
    where: dict[str, list[str]] = collections.defaultdict(list)
    for kind in KINDS:
        for u in data.get(kind, {}):
            where[u].append(kind)
    out += _capped([f"Uuids.json: uuid {u} is in {' and '.join(sorted(k))}"
                    for u, k in sorted(where.items()) if len(k) > 1])
    for kind in KINDS:
        entries = data.get(kind, {})
        out += _capped([f"Uuids.json {kind}: {u} has the successor {s}, which is not a uuid of {kind}"
                        for u, e in sorted(entries.items()) for s in e.get("successors", []) if s not in entries])
        count = collections.Counter(x for e in entries.values()
                                    for x in dict.fromkeys(([e["id"]] if "id" in e else []) + e.get("aliases", [])))
        out += _capped([f"Uuids.json: id {x} is on {n} entries of {kind}" for x, n in sorted(count.items()) if n > 1])
    return out
