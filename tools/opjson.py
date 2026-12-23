"""Load, validate and flatten opjson sets and cards."""
from __future__ import annotations

import collections
import json
import os
import tomllib
import uuid
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

import rarities

ROOT = Path(__file__).resolve().parents[1]
SETS = ROOT / "sets" / "sets.json"
BLOCKS = ROOT / "sets" / "blocks.json"
CARDS = ROOT / "data" / "cards"
SEALED = ROOT / "data" / "sealed"
RULES_DIR = ROOT / "rules"
TRANSLATIONS = ROOT / "data" / "translations.json"
SCHEMAS = ROOT / "schema"
LANGUAGES = ("en", "ja", "fr", "zh-cn", "ko")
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
    """A printing's or product's language: one of LANGUAGES, defaulting to "en"."""
    return p.get("language", "en")


def strip_lang_suffix(pid: str, lang: str | None = None) -> str:
    """Strip a trailing ~<language> suffix from a non-English printing id."""
    if lang is not None:
        return pid.removesuffix(f"~{lang}") if lang != "en" else pid
    for code in LANGUAGES:
        if code != "en" and pid.endswith(f"~{code}"):
            return pid.removesuffix(f"~{code}")
    return pid


def canonical_name(names: dict[str, str]) -> str | None:
    """Canonical display name from a card's names map: en, then ja, then remaining LANGUAGES."""
    return next((names[lang] for lang in LANGUAGES if lang in names), None)


def has_release(s: dict, lang: str) -> bool:
    return any(r["language"] == lang for r in s["releases"])


def english_set_ids(sets: list[dict]) -> set[str]:
    """The sets with an English release: the only ones TCGplayer's groups are matched against."""
    return {s["id"] for s in sets if has_release(s, "en")}


def set_aside_non_english(files: dict[str, dict]) -> dict[str, list]:
    """Take all non-English printings (ja, fr, zh-cn, ko), and cards that have no English printing, out of files in
    place so that English-only rebuild tools never see them. restore_non_english puts them back."""
    aside: dict[str, list] = {}
    for stem, body in files.items():
        kept = []
        for card in body["cards"]:
            other = [p for p in card["printings"] if language(p) != "en"]
            if other:
                extra_names = {k: v for k, v in card.get("names", {}).items() if k != "en"}
                extra_texts = {k: v for k, v in card.get("texts", {}).items() if k != "en"}
                card["printings"] = [p for p in card["printings"] if language(p) == "en"]
                aside.setdefault(stem, []).append(
                    (card if not card["printings"] else None, card["number"], other, extra_names, extra_texts)
                )
            if card["printings"]:
                kept.append(card)
        body["cards"] = kept
    return aside


def restore_non_english(files: dict[str, dict], aside: dict[str, list]) -> None:
    """Put back what set_aside_non_english took, merging non-English printings, names, and texts into any card that
    now has English printings too."""
    for stem, entries in aside.items():
        body = files.setdefault(stem, {"cards": []})
        by_number = {c["number"]: c for c in body["cards"]}
        for entry in entries:
            if len(entry) == 3:
                whole, number, other = entry
                extra_names = {k: v for k, v in (whole.get("names", {}) if whole else {}).items() if k != "en"}
                extra_texts = {k: v for k, v in (whole.get("texts", {}) if whole else {}).items() if k != "en"}
            else:
                whole, number, other, extra_names, extra_texts = entry
            card = by_number.get(number)
            if card is None:
                card = whole
                card["printings"] = []
                body["cards"].append(card)
                by_number[number] = card
            else:
                if extra_names:
                    names = card.setdefault("names", {"en": card["name"]})
                    for k, v in extra_names.items():
                        names.setdefault(k, v)
                if extra_texts:
                    texts = card.setdefault("texts", {})
                    for k, v in extra_texts.items():
                        texts.setdefault(k, v)
            card["printings"] += other
        body["cards"].sort(key=lambda c: c["number"])


set_aside_japanese = set_aside_non_english
restore_japanese = restore_non_english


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


def load_translations(path: Path = TRANSLATIONS) -> dict[str, dict[str, dict[str, str]]] | None:
    """Load data/translations.json, or None when absent."""
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def validate_translations(translations: dict) -> list[str]:
    """Validate data/translations.json against schema/translations.schema.json."""
    return [f"data/translations.json: {e.json_path}: {e.message}"
            for e in _schema("translations.schema.json").iter_errors(translations)]


def load_blocks(path: Path = BLOCKS) -> dict | None:
    """Load sets/blocks.json, or None when absent."""
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def validate_blocks(blocks: dict) -> list[str]:
    """Validate sets/blocks.json against schema/blocks.schema.json and check unique block ids."""
    errors = [f"sets/blocks.json: {e.json_path}: {e.message}"
              for e in _schema("blocks.schema.json").iter_errors(blocks)]
    if not errors:
        ids = collections.Counter(b["id"] for b in blocks["blocks"])
        errors += [f"sets/blocks.json: block {bid} is listed {n} times" for bid, n in ids.items() if n > 1]
    return errors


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
        for cp in s.get("counterparts", []):
            if cp not in set_ids:
                errors.append(f"sets.json: set {s['id']} has counterpart {cp}, which is not a set")
            elif cp == s["id"]:
                errors.append(f"sets.json: set {s['id']} lists itself as a counterpart")
    group_owner: dict[int, str] = {}
    for s in sets:
        for gid in s.get("tcgplayerGroupIds", []):
            if gid in group_owner:
                errors.append(f"sets.json: TCGplayer group {gid} is on {group_owner[gid]} and {s['id']}")
            group_owner[gid] = s["id"]

    numbers = collections.Counter()
    printing_ids: dict[str, str] = {}
    product_owner: dict[int, str] = {}
    cm_owner: dict[int, str] = {}
    ct_owner: dict[int, str] = {}
    art_refs = []
    for stem, body in files.items():
        for card in body["cards"]:
            number = card["number"]
            numbers[number] += 1
            if card["name"] != canonical_name(card["names"]):
                errors.append(f"card {number}: name must match canonical language priority ({', '.join(LANGUAGES)})")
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
                if lang == "en":
                    if any(pid.endswith(f"~{other}") for other in LANGUAGES if other != "en"):
                        errors.append(f"printing {pid}: an English printing must not carry a non-English language suffix")
                elif not pid.endswith(f"~{lang}"):
                    errors.append(f"printing {pid}: a {lang} printing id must end with ~{lang}")
                if lang not in card["names"]:
                    errors.append(f"card {number}: has a {lang} printing ({pid}) but no {lang} name")
                if p["set"] in releases and lang not in releases[p["set"]]:
                    errors.append(f"printing {pid}: set {p['set']} has no {lang} release")
                if lang != "en" and p.get("identifiers", {}).get("tcgplayerProductIds"):
                    errors.append(f"printing {pid}: a {lang} printing has no TCGplayer product")
                for product_id in p.get("identifiers", {}).get("tcgplayerProductIds", []):
                    if product_id in product_owner:
                        errors.append(f"TCGplayer product {product_id} is on {product_owner[product_id]} and {pid}")
                    product_owner[product_id] = pid
                if (cm_id := p.get("identifiers", {}).get("cardmarketProductId")) is not None:
                    if cm_id in cm_owner:
                        errors.append(f"Cardmarket product {cm_id} is on {cm_owner[cm_id]} and {pid}")
                    cm_owner[cm_id] = pid
                if (ct_id := p.get("identifiers", {}).get("cardtraderId")) is not None:
                    if ct_id in ct_owner:
                        errors.append(f"CardTrader blueprint {ct_id} is on {ct_owner[ct_id]} and {pid}")
                    ct_owner[ct_id] = pid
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
            if (cm_id := p.get("identifiers", {}).get("cardmarketProductId")) is not None:
                if cm_id in cm_owner:
                    errors.append(f"Cardmarket product {cm_id} is on {cm_owner[cm_id]} and {p['id']}")
                cm_owner[cm_id] = p["id"]
            if (ct_id := p.get("identifiers", {}).get("cardtraderId")) is not None:
                if ct_id in ct_owner:
                    errors.append(f"CardTrader blueprint {ct_id} is on {ct_owner[ct_id]} and {p['id']}")
                ct_owner[ct_id] = p["id"]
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
            if p["contentsStatus"] == "complete" and (
                not any(contents.values())
                or any("count" not in i for k in ("sealed", "cards", "pool", "other") for i in contents.get(k, []))
            ):
                errors.append(f"{where}: complete contents need at least one item and a count on every item")
    return errors


def twin_errors(files: dict[str, dict]) -> list[str]:
    """A message for each twinOf that is on an English printing, does not name an English printing of the same
    card, names an English printing another printing of the same language already names, or names one whose block
    differs."""
    errors = []
    claims: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for body in files.values():
        for card in body["cards"]:
            english = {p["id"]: p for p in card["printings"] if language(p) == "en"}
            for p in card["printings"]:
                if "twinOf" not in p:
                    continue
                lang = language(p)
                if lang == "en":
                    errors.append(f"printing {p['id']}: only a non-English printing has a twinOf")
                elif p["twinOf"] not in english:
                    errors.append(f"printing {p['id']}: twinOf {p['twinOf']} is not an English printing of "
                                  f"{card['number']}")
                else:
                    claims[(p["twinOf"], lang)].append(p["id"])
                    ours, theirs = p.get("block"), english[p["twinOf"]].get("block")
                    if ours and theirs and ours != theirs:
                        errors.append(f"printing {p['id']}: block {ours}, but its twin {p['twinOf']} has block "
                                      f"{theirs}")
    errors += [f"printing {en}: {en} is the {lang} twin of {' and '.join(sorted(who))}"
               for (en, lang), who in sorted(claims.items()) if len(who) > 1]
    return errors


TCGPLAYER_IMAGE_TEMPLATE = "https://tcgplayer-cdn.tcgplayer.com/product/{product_id}_in_400x400.jpg"
# Bandai portals whose cardlist images carry a "SAMPLE" watermark across the card.
SAMPLE_WATERMARK_LANGUAGES = ("en", "fr")


def image_metadata(printing: dict) -> tuple[str, dict[str, str]]:
    """Derive Scryfall-style `(imageStatus, imageUris)` for a printing while preserving `image`.

    `imageStatus` is one of: `official_sample`, `official_clean`, `highres_scan`, `placeholder`, `missing`.
    `imageUris` carries `official` (for Bandai-sourced printings) and/or `tcgplayer` (when a TCGplayer scan is matched).
    """
    uris: dict[str, str] = {}
    img = printing.get("image")
    source = printing.get("source")
    tcg_ids = printing.get("identifiers", {}).get("tcgplayerProductIds", [])
    if source == "bandai":
        if img:
            uris["official"] = img
        if tcg_ids:
            uris["tcgplayer"] = TCGPLAYER_IMAGE_TEMPLATE.format(product_id=tcg_ids[0])
        if not img:
            status = "missing"
        elif language(printing) in SAMPLE_WATERMARK_LANGUAGES:
            status = "official_sample"
        else:
            status = "official_clean"
    else:
        if img:
            uris["tcgplayer"] = img
            status = "highres_scan"
        else:
            status = "missing"
    return status, uris


def _primary_language(s: dict) -> str:
    """Canonical release language for a set: en if released in en, else first language in LANGUAGES."""
    langs = {r["language"] for r in s.get("releases", [])}
    return next((lang for lang in LANGUAGES if lang in langs), "en")


def flatten(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict] | None = None) -> dict[str, dict]:
    """{"sets": {id: set}, "cards": {number: card without printings}, "printings": {id: printing + card},
    "products": {id: sealed product}}. A card's id is its number, its key. Once stamped (tools/uuids.py), a printing
    also carries its card's UUID and oracleId, as Scryfall gives every card object its oracle_id, and a product's
    card items their printing's UUID. Sets gain cardCount {base, total} and printings gain rarityTier, imageStatus,
    and imageUris. The inputs are not changed."""
    primary_lang = {s["id"]: _primary_language(s) for s in sets}
    set_base_cards: dict[str, set[str]] = collections.defaultdict(set)
    set_total_printings: collections.Counter[str] = collections.Counter()

    out = {"sets": {}, "cards": {}, "printings": {}, "products": {}}
    for body in files.values():
        for card in body["cards"]:
            number = card["number"]
            out["cards"][number] = {"id": number,
                                    **{k: v for k, v in card.items() if k != "printings"}}
            ids = {k: card[f] for k, f in (("cardUuid", "uuid"), ("oracleId", "oracleId")) if f in card}
            for p in card["printings"]:
                status, uris = image_metadata(p)
                extra: dict = {"imageStatus": status, "imageUris": uris}
                if (rt := rarities.tier(p.get("rarity"))) is not None:
                    extra["rarityTier"] = rt
                out["printings"][p["id"]] = {"card": number, **ids, **p, **extra}
                sid = p["set"]
                if sid in primary_lang and language(p) == primary_lang[sid]:
                    if number != "DON":
                        set_base_cards[sid].add(number)
                    set_total_printings[sid] += 1
    for s in sets:
        sid = s["id"]
        out["sets"][sid] = {
            **s,
            "cardCount": {"base": len(set_base_cards[sid]), "total": set_total_printings[sid]},
        }
    uuid_of = {pid: p["uuid"] for pid, p in out["printings"].items() if "uuid" in p}
    for body in (sealed or {}).values():
        for p in body["products"]:
            contents = dict(p["contents"])
            if "cards" in contents:
                contents["cards"] = [{**item, "printingUuid": uuid_of[item["printing"]]}
                                     if item["printing"] in uuid_of else item for item in contents["cards"]]
            out["products"][p["id"]] = {**p, "contents": contents}
    return out
