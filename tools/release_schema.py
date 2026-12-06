"""The JSON schemas of the four record files of a release, AllSets.json, AllCards.json, AllPrintings.json and
AllProducts.json, built from the schemas of sets/ and data/ so that the two cannot drift apart.

Each record extends a record of dataset_release.schema.json, the schema AutoMana shares with the other datasets
(contract version 2, docs/architecture/DATASET_UUID_CONTRACT.md in AutoMana). schema/release/ holds unchanged
copies of it and of dataset_uuids.schema.json, and a release ships both. A release schema has no $id: a reader
resolves its $ref by registering the two copies under their file names, as registry() does.

The records are those of sets/ and data/ flattened (opjson.flatten): a card gains its number as id and loses its
printings, a printing gains its card's number, UUID and oracleId, and a sealed product's card items gain their
printing's UUID. Every field is declared, so a field flatten adds without a schema stops the build.
"""
from __future__ import annotations

import copy
import functools
import json

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

import opjson

SHARED = opjson.SCHEMAS / "release"
SHARED_FILES = ("dataset_release.schema.json", "dataset_uuids.schema.json")
# {record file: its key in opjson.flatten}
RECORD_FILES = {"AllSets.json": "sets", "AllCards.json": "cards", "AllPrintings.json": "printings",
                "AllProducts.json": "products"}
CONTRACT_VERSION = 2
UUID = {"type": "string", "format": "uuid"}
# Schema errors listed per file. A field gone wrong on every printing would otherwise list 13,000 lines.
MAX_ERRORS = 20


def _source(name: str) -> dict:
    return json.loads((opjson.SCHEMAS / name).read_text(encoding="utf-8"))


def _record(shared: str, source: dict, required: list[str], **properties: dict) -> dict:
    """source, a record of a schema in schema/, with properties added, extending the shared record. It is closed
    with unevaluatedProperties rather than additionalProperties, which would refuse the fields the $ref brings."""
    record = copy.deepcopy(source)
    del record["additionalProperties"]
    record["properties"].update(properties)
    record["required"] = list(dict.fromkeys([*record["required"], *required]))
    return {"$ref": f"dataset_release.schema.json#/$defs/{shared}", **record, "unevaluatedProperties": False}


def _file(title: str, description: str, record: dict, defs: dict | None = None) -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": title,
        "description": description,
        "$ref": "dataset_release.schema.json#/$defs/file",
        "properties": {"data": {"additionalProperties": {"$ref": "#/$defs/record"}}},
        "$defs": {**(defs or {}), "record": record},
    }


def schemas() -> dict[str, dict]:
    """{schema file name: schema} for the four record files: AllSets.schema.json for AllSets.json, and so on."""
    sets = _source("sets.schema.json")["items"]
    cards = _source("cards.schema.json")
    card, defs = cards["properties"]["cards"]["items"], cards["$defs"]
    number = card["properties"]["number"]

    bare = copy.deepcopy(card)
    del bare["properties"]["printings"]
    bare["required"].remove("printings")
    card_record = _record("cardRecord", bare, ["id", "uuid", "oracleId"],
                          id={**number, "description": "The card number, the card's key."})
    printing = _record("printingRecord", defs["printing"], ["card", "cardUuid", "uuid", "oracleId"],
                       card={**number, "description": "The number of the printing's card, its key in AllCards.json."},
                       cardUuid={**UUID, "description": "The UUID of the printing's card."},
                       oracleId=card["properties"]["oracleId"])

    product = copy.deepcopy(_source("sealed.schema.json")["properties"]["products"]["items"])
    item = product["properties"]["contents"]["properties"]["cards"]["items"]
    item["properties"]["printingUuid"] = {**UUID, "description": "The UUID of the printing."}
    item["required"].append("printingUuid")

    return {
        "AllSets.schema.json": _file(
            "opjson AllSets.json", "Every set, keyed by set id.", _record("setRecord", sets, ["uuid"])),
        "AllCards.schema.json": _file(
            "opjson AllCards.json", "Every card, keyed by card number: the facts its printings share.", card_record,
            {"names": defs["names"]}),
        "AllPrintings.schema.json": _file(
            "opjson AllPrintings.json", "Every printing, keyed by printing id, with its card's UUID and oracleId.",
            printing),
        "AllProducts.schema.json": _file(
            "opjson AllProducts.json", "Every sealed product, keyed by product id.",
            _record("productRecord", product, ["uuid"])),
    }


@functools.cache
def registry() -> Registry:
    """The two shared schemas under their file names, which the release schemas' $ref name."""
    return Registry().with_resources(
        (name, Resource.from_contents(json.loads((SHARED / name).read_text(encoding="utf-8"))))
        for name in SHARED_FILES)


@functools.cache
def _validators() -> dict[str, Draft202012Validator]:
    return {name: Draft202012Validator(schemas()[name.replace(".json", ".schema.json")], registry=registry(),
                                       format_checker=FormatChecker())
            for name in RECORD_FILES}


def documents(flat: dict[str, dict], meta: dict) -> dict[str, dict]:
    """{record file name: {"meta": meta plus contractVersion, "data": records}}, from opjson.flatten's output. The
    release carries Uuids.json (tools/uuids_file.py), so its record files meet contract version 2."""
    meta = {**meta, "contractVersion": CONTRACT_VERSION}
    return {name: {"meta": meta, "data": flat[key]} for name, key in RECORD_FILES.items()}


def errors(docs: dict[str, dict]) -> list[str]:
    """A message for each record of the four record files in docs whose id is not its key, then for each place a
    file breaks its release schema, at most MAX_ERRORS a file. JSON Schema cannot compare an id with its key."""
    out = [f"{name}: {key}: " + (f"id is {record['id']}, not its key" if "id" in record else "has no id")
           for name in RECORD_FILES for key, record in docs[name]["data"].items() if record.get("id") != key]
    for name, validator in _validators().items():
        found = [f"{name}: {e.json_path}: {e.message}" for e in validator.iter_errors(docs[name])]
        out += found[:MAX_ERRORS]
        if len(found) > MAX_ERRORS:
            out.append(f"{name}: and {len(found) - MAX_ERRORS} more")
    return out
