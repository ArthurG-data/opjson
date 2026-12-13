"""Load, validate and flatten opjson sets and cards."""
from __future__ import annotations

import collections
import json
import os
import tomllib
import uuid
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SETS = ROOT / "sets" / "sets.json"
CARDS = ROOT / "data" / "cards"
SEALED = ROOT / "data" / "sealed"
RULES_DIR = ROOT / "rules"
SCHEMAS = ROOT / "schema"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
# Sent with every request to Bandai, TCGCSV, TCGplayer's CDN and Limitless.
USER_AGENT = f"opjson/{VERSION} (+https://github.com/ArthurG-data/opjson)"
# Every opjson UUID is made in this namespace (tools/uuids.py).
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/ArthurG-data/opjson")


def write_atomic(path: Path, data: str | bytes) -> None:
    """Write data (text as UTF-8) to path through a temporary file beside it, so that an interrupted run leaves the
    old file or the new one and never part of one. The caches trust any file they find."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _schema(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMAS / name).read_text(encoding="utf-8")), format_checker=FormatChecker())


def language(p: dict) -> str:
    """A printing's language: "ja" for one from Bandai's Japanese card list, else "en"."""
    return p.get("language", "en")


def has_release(s: dict, lang: str) -> bool:
    return any(r["language"] == lang for r in s["releases"])


def english_set_ids(sets: list[dict]) -> set[str]:
    """The sets with an English release: the only ones TCGplayer's groups are matched against."""
    return {s["id"] for s in sets if has_release(s, "en")}


def set_aside_japanese(files: dict[str, dict]) -> dict[str, list]:
    """Take the Japanese printings, and the cards that have no other, out of files in place, so that a tool that
    rebuilds the English printings never sees them. restore_japanese puts them back."""
    aside: dict[str, list] = {}
    for stem, body in files.items():
        kept = []
        for card in body["cards"]:
            ja = [p for p in card["printings"] if language(p) == "ja"]
            if ja:
                card["printings"] = [p for p in card["printings"] if language(p) != "ja"]
                aside.setdefault(stem, []).append((card if not card["printings"] else None, card["number"], ja))
            if card["printings"]:
                kept.append(card)
        body["cards"] = kept
    return aside


def restore_japanese(files: dict[str, dict], aside: dict[str, list]) -> None:
    """Put back what set_aside_japanese took. A Japanese-only card that has since gained English printings
    (TCGplayer minted one) is merged into that card. Each file's cards stay in number order."""
    for stem, entries in aside.items():
        body = files.setdefault(stem, {"cards": []})
        by_number = {c["number"]: c for c in body["cards"]}
        for whole, number, ja in entries:
            card = by_number.get(number)
            if card is None:
                card = whole
                card["printings"] = []
                body["cards"].append(card)
                by_number[number] = card
            elif whole is not None and "ja" in whole.get("names", {}):
                card.setdefault("names", {"en": card["name"]})["ja"] = whole["names"]["ja"]
            card["printings"] += ja
        body["cards"].sort(key=lambda c: c["number"])


def load_sets(path: Path = SETS) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_cards(cards_dir: Path = CARDS) -> dict[str, dict]:
    """{file stem: file body}, sorted by stem."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(cards_dir.glob("*.json"))}


def load_sealed(sealed_dir: Path = SEALED) -> dict[str, dict]:
    """{set id: file body}, sorted by set id."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(sealed_dir.glob("*.json"))}


def load_rules(rules_dir: Path = RULES_DIR) -> dict[str, dict] | None:
    """Load rules.json, errata.json, and rulings.json from rules_dir, or None when rules_dir is absent."""
    paths = {k: rules_dir / f"{k}.json" for k in ("rules", "errata", "rulings")}
    if not all(p.exists() for p in paths.values()):
        return None
    return {k: json.loads(p.read_text(encoding="utf-8")) for k, p in paths.items()}


def validate_rules(rules: dict[str, dict], card_numbers: set[str] | None = None) -> list[str]:
    """Validate rules, errata, and rulings against their JSON Schemas and verify every card reference exists."""
    errors: list[str] = []
    for key in ("rules", "errata", "rulings"):
        if key not in rules:
            errors.append(f"rules: missing {key}.json")
            continue
        errors += [f"rules/{key}.json: {e.json_path}: {e.message}"
                   for e in _schema(f"{key}.schema.json").iter_errors(rules[key])]
    if errors or card_numbers is None:
        return errors
    for entry in rules["errata"]["entries"]:
        if entry["card"] not in card_numbers:
            errors.append(f"rules/errata.json: card {entry['card']} is not in data/cards")
    doc_ids = {d["id"] for d in rules["rulings"]["documents"]}
    seen_ruling_ids: set[str] = set()
    for r in rules["rulings"]["rulings"]:
        if r["id"] in seen_ruling_ids:
            errors.append(f"rules/rulings.json: duplicate ruling id {r['id']}")
        seen_ruling_ids.add(r["id"])
        if r["document"] not in doc_ids:
            errors.append(f"rules/rulings.json: ruling {r['id']} references unknown document {r['document']}")
        if "card" in r and r["card"] not in card_numbers:
            errors.append(f"rules/rulings.json: ruling {r['id']} references unknown card {r['card']}")
    return errors


def validate(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict] | None = None) -> list[str]:
    """Every problem found offline, one message each. Empty when the data is valid."""
    sealed = sealed or {}
    errors = [f"sets.json: {e.json_path}: {e.message}" for e in _schema("sets.schema.json").iter_errors(sets)]
    card_schema = _schema("cards.schema.json")
    for stem, body in files.items():
        errors += [f"cards/{stem}.json: {e.json_path}: {e.message}" for e in card_schema.iter_errors(body)]
    sealed_schema = _schema("sealed.schema.json")
    for stem, body in sealed.items():
        errors += [f"sealed/{stem}.json: {e.json_path}: {e.message}" for e in sealed_schema.iter_errors(body)]
    if errors:
        return errors  # the checks below assume the documents have the right shape

    set_ids = collections.Counter(s["id"] for s in sets)
    releases = {s["id"]: {r["language"] for r in s["releases"]} for s in sets}
    for s in sets:
        langs = collections.Counter(r["language"] for r in s["releases"])
        errors += [f"sets.json: set {s['id']} has {n} {lang} releases" for lang, n in langs.items() if n > 1]
    errors += [f"sets.json: set {s} is listed {n} times" for s, n in set_ids.items() if n > 1]
    parent_of = {s["id"]: s.get("parent") for s in sets}
    for s in sets:
        if "parent" in s and s["parent"] not in set_ids:
            errors.append(f"sets.json: set {s['id']} has parent {s['parent']}, which is not a set")
        seen, cur = {s["id"]}, s.get("parent")
        while cur:
            if cur in seen:
                errors.append(f"sets.json: set {s['id']} is its own ancestor")
                break
            seen.add(cur)
            cur = parent_of.get(cur)
    group_owner: dict[int, str] = {}
    for s in sets:
        for gid in s.get("tcgplayerGroupIds", []):
            if gid in group_owner:
                errors.append(f"sets.json: TCGplayer group {gid} is on {group_owner[gid]} and {s['id']}")
            group_owner[gid] = s["id"]

    numbers = collections.Counter()
    printing_ids: dict[str, str] = {}
    product_owner: dict[int, str] = {}
    art_refs = []
    for stem, body in files.items():
        for card in body["cards"]:
            number = card["number"]
            numbers[number] += 1
            if card["name"] != card["names"].get("en", card["names"].get("ja")):
                errors.append(f"card {number}: name must be its English name, else its Japanese one")
            if number.split("-", 1)[0] != stem:
                errors.append(f"cards/{stem}.json: card {number} belongs in cards/{number.split('-', 1)[0]}.json")
            for p in card["printings"]:
                pid = p["id"]
                if pid in printing_ids:
                    errors.append(f"printing {pid} is listed twice ({printing_ids[pid]} and {number})")
                printing_ids[pid] = number
                if not (pid == number or pid.startswith(number + "_") or pid.startswith(number + "~")):
                    errors.append(f"printing {pid} is filed under card {number}")
                if p["set"] not in set_ids:
                    errors.append(f"printing {pid}: set {p['set']} is not in sets.json")
                if (p["source"] == "bandai") == ("~tcg" in pid):
                    errors.append(f"printing {pid}: a minted id (with ~tcg) must have source tcgplayer, and only it")
                lang = language(p)
                if pid.endswith("~ja") != (lang == "ja"):
                    errors.append(f"printing {pid}: a ~ja id must have language ja, and only it")
                if lang not in card["names"]:
                    errors.append(f"card {number}: has a {lang} printing ({pid}) but no {lang} name")
                if p["set"] in releases and lang not in releases[p["set"]]:
                    errors.append(f"printing {pid}: set {p['set']} has no {lang} release")
                if lang == "ja" and p.get("identifiers", {}).get("tcgplayerProductIds"):
                    errors.append(f"printing {pid}: a Japanese printing has no TCGplayer product")
                for product_id in p.get("identifiers", {}).get("tcgplayerProductIds", []):
                    if product_id in product_owner:
                        errors.append(f"TCGplayer product {product_id} is on {product_owner[product_id]} and {pid}")
                    product_owner[product_id] = pid
                if "artOf" in p:
                    art_refs.append((pid, p["artOf"]))
                if p["source"] == "tcgplayer" and not p.get("identifiers", {}).get("tcgplayerProductIds"):
                    errors.append(f"printing {pid}: a TCGplayer-only printing needs its TCGplayer product id")
    errors += [f"card {n} is listed {c} times" for n, c in numbers.items() if c > 1]
    art_of = dict(art_refs)
    for pid, art in art_refs:
        if art not in printing_ids:
            errors.append(f"printing {pid}: artOf {art} is not a printing")
        elif "~" in art:
            errors.append(f"printing {pid}: artOf must name a Bandai printing, not {art}")
        elif art in art_of:
            errors.append(f"printing {pid}: artOf {art} itself shares another printing's art; name {art_of[art]}")
    errors += twin_errors(files)

    products = collections.Counter(p["id"] for body in sealed.values() for p in body["products"])
    printing_languages = {p["id"]: language(p) for body in files.values() for c in body["cards"] for p in c["printings"]}
    product_languages = {p["id"]: language(p) for body in sealed.values() for p in body["products"]}
    errors += [f"sealed product id {i} is used {n} times" for i, n in products.items() if n > 1]
    for stem, body in sealed.items():
        for p in body["products"]:
            where = f"sealed/{stem}.json: {p['id']}"
            if p["set"] != stem:
                errors.append(f"{where}: filed under {stem} but its set is {p['set']}")
            if p["set"] not in set_ids:
                errors.append(f"{where}: set {p['set']} is not in sets.json")
            lang = language(p)
            if p["set"] in releases and lang not in releases[p["set"]]:
                errors.append(f"{where}: set {p['set']} has no {lang} release")
            for product_id in p.get("identifiers", {}).get("tcgplayerProductIds", []):
                if product_id in product_owner:
                    errors.append(f"TCGplayer product {product_id} is on {product_owner[product_id]} and {p['id']}")
                product_owner[product_id] = p["id"]
            contents = p["contents"]
            for item in contents.get("sealed", []):
                if item["product"] not in products or item["product"] == p["id"]:
                    errors.append(f"{where}: holds {item['product']}, which is not another sealed product")
                elif product_languages[item["product"]] != lang:
                    errors.append(f"{where}: product {item['product']} has another language")
            for item in contents.get("cards", []):
                if item["printing"] not in printing_ids:
                    errors.append(f"{where}: holds printing {item['printing']}, which does not exist")
                elif printing_languages[item["printing"]] != lang:
                    errors.append(f"{where}: printing {item['printing']} has another language")
            for item in contents.get("pool", []):
                if item["set"] not in set_ids:
                    errors.append(f"{where}: pool set {item['set']} is not in sets.json")
                elif lang not in releases[item["set"]]:
                    errors.append(f"{where}: pool set {item['set']} has no {lang} release")
            if p["contentsStatus"] == "unknown" and any(contents.values()):
                errors.append(f"{where}: lists contents but says contentsStatus unknown")
            if p["contentsStatus"] == "complete" and any("count" not in i for k in ("sealed", "cards")
                                                       for i in contents.get(k, [])):
                errors.append(f"{where}: complete contents need a count on every item")
    return errors


def twin_errors(files: dict[str, dict]) -> list[str]:
    """A message for each twinOf that is not on a Japanese printing, does not name an English printing of the same
    card, or names an English printing another Japanese printing already names."""
    errors = []
    claims: dict[str, list[str]] = collections.defaultdict(list)
    for body in files.values():
        for card in body["cards"]:
            english = {p["id"] for p in card["printings"] if language(p) == "en"}
            for p in card["printings"]:
                if "twinOf" not in p:
                    continue
                if language(p) != "ja":
                    errors.append(f"printing {p['id']}: only a Japanese printing has a twinOf")
                elif p["twinOf"] not in english:
                    errors.append(f"printing {p['id']}: twinOf {p['twinOf']} is not an English printing of "
                                  f"{card['number']}")
                else:
                    claims[p["twinOf"]].append(p["id"])
    errors += [f"printing {en}: {en} is the twin of {' and '.join(sorted(ja))}"
               for en, ja in sorted(claims.items()) if len(ja) > 1]
    return errors


def flatten(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict] | None = None) -> dict[str, dict]:
    """{"sets": {id: set}, "cards": {number: card without printings}, "printings": {id: printing + card},
    "products": {id: sealed product}}. A card's id is its number, its key. Once stamped (tools/uuids.py), a printing
    also carries its card's UUID and oracleId, as Scryfall gives every card object its oracle_id, and a product's
    card items their printing's UUID. The inputs are not changed."""
    out = {"sets": {s["id"]: s for s in sets}, "cards": {}, "printings": {}, "products": {}}
    for body in files.values():
        for card in body["cards"]:
            out["cards"][card["number"]] = {"id": card["number"],
                                            **{k: v for k, v in card.items() if k != "printings"}}
            ids = {k: card[f] for k, f in (("cardUuid", "uuid"), ("oracleId", "oracleId")) if f in card}
            for p in card["printings"]:
                out["printings"][p["id"]] = {"card": card["number"], **ids, **p}
    uuid_of = {pid: p["uuid"] for pid, p in out["printings"].items() if "uuid" in p}
    for body in (sealed or {}).values():
        for p in body["products"]:
            contents = dict(p["contents"])
            if "cards" in contents:
                contents["cards"] = [{**item, "printingUuid": uuid_of[item["printing"]]}
                                     if item["printing"] in uuid_of else item for item in contents["cards"]]
            out["products"][p["id"]] = {**p, "contents": contents}
    return out
