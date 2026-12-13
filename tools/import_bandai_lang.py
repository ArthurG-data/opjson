"""Import Bandai's French card list (fr.onepiece-cardgame.com) and Asia-English reference portal
(asia-en.onepiece-cardgame.com) into sets/sets.json and data/cards/*.json.

    uv run python tools/import_bandai_lang.py --language fr [--refresh-products]
    uv run python tools/import_bandai_lang.py --language asia-en

- ``fr``: adds ``fr`` releases (with releaseDate from Bandai FR's products pages and per-release
  bandaiSeriesId), ``names.fr``, ``texts.fr``, and ``~fr`` printings with twinOf linking.
- ``asia-en``: enriches East-only cards that lack official English names, texts, keywords, or
  translated types without creating duplicate English printings.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys

import bandai
import crawl_bandai
import import_bandai
import infer_finishes
import keywords
import opjson
import twins

FR_SPECIAL_SERIES = {"622901": "P", "622801": "OTHER"}
FR_KINDS = (
    ("PREMIUM BOOSTER", "premium_booster"),
    ("EXTRA BOOSTER", "extra_booster"),
    ("BOOSTER", "booster"),
    ("ULTRA DECK", "ultra_deck"),
    ("DECK POUR DÉBUTANT EX", "starter_deck"),
    ("DECK DE DÉMARRAGE EX", "starter_deck"),
    ("STARTER DECK EX", "starter_deck"),
    ("DECK POUR DÉBUTANT", "starter_deck"),
    ("DECK DE DÉMARRAGE", "starter_deck"),
    ("STARTER DECK", "starter_deck"),
)


def fr_set_code(series: bandai.Series) -> str:
    if series.series_id in FR_SPECIAL_SERIES:
        return FR_SPECIAL_SERIES[series.series_id]
    if series.code:
        return re.sub(r"^([A-Z]+)-(\d+)$", r"\1\2", series.code)
    raise ValueError(f"French series {series.series_id} ({series.title!r}) has no set code")


def fr_kind(series: bandai.Series) -> str:
    if series.series_id == "622901":
        return "promo"
    if series.series_id == "622801":
        return "box_set"
    upper = series.title.upper()
    for prefix, kind in FR_KINDS:
        if upper.startswith(prefix):
            return kind
    return "box_set"


def fr_release_name(series: bandai.Series) -> str:
    if series.series_id == "622901":
        return "Cartes promotionnelles"
    if series.series_id == "622801":
        return "Cartes d'autres produits"
    name = re.sub(r"\s*\[[^\]]+\]\s*$", "", series.title)
    for prefix, _ in FR_KINDS:
        if name.upper().startswith(prefix):
            name = name[len(prefix):].strip(" -")
            break
    return import_bandai.display_name(name)


def fr_release_dates(refresh: bool = False, fetch=bandai.fetch) -> dict[str, str]:
    """Fetch {set_code: YYYY-MM-DD} from Bandai FR's products index pages (boosters, decks, others)."""
    cache_dir = crawl_bandai.cache("fr") / "products"
    out: dict[str, str] = {}
    for subcat in ("boosters", "decks", "others"):
        for page_num in range(1, 10):
            url = f"{bandai.SITES['fr']}/products/?subcategory={subcat}&page={page_num}"
            try:
                html = fetch(url, cache_dir, refresh=refresh, expect=bandai.PRODUCT_MARKER_FR)
            except (bandai.UnexpectedPage, OSError):
                break
            dates = bandai.parse_fr_product_dates(html)
            if not dates:
                break
            before = len(out)
            for code, iso in dates.items():
                out.setdefault(code, iso)
            if f"subcategory={subcat}&amp;page={page_num + 1}" not in html and f"subcategory={subcat}&page={page_num + 1}" not in html:
                break
            if len(out) == before and page_num > 1:
                break
    return out


def _printing_order(p: bandai.Printing) -> tuple:
    return ({None: 0, "p": 1, "r": 2}[p.variant_kind], p.variant_n or 0)


def _same_set(lang_set: str, en_set: str) -> bool:
    return lang_set == en_set or lang_set in en_set.split("-") or en_set in lang_set.split("-")


def _twin(en: dict | None, lang_set: str, rarity: str) -> dict | None:
    if en is None or en.get("rarity") != rarity or not _same_set(lang_set, en["set"]):
        return None
    return en


def strip_language(sets: list[dict], files: dict[str, dict], lang: str) -> None:
    """Remove all releases, names, texts, and printings belonging to `lang`."""
    for s in sets:
        s["releases"] = [r for r in s["releases"] if r["language"] != lang]
    sets[:] = [s for s in sets if s["releases"]]
    for body in files.values():
        kept = []
        for card in body["cards"]:
            card["printings"] = [p for p in card["printings"] if opjson.language(p) != lang]
            if not card["printings"]:
                continue
            if "names" in card:
                card["names"].pop(lang, None)
            if "texts" in card:
                card["texts"].pop(lang, None)
                if not card["texts"]:
                    card.pop("texts", None)
            canonical = opjson.canonical_name(card["names"])
            if canonical:
                card["name"] = canonical
            kept.append(card)
        body["cards"] = kept


def _insert_before_printings(card: dict, key: str, value) -> None:
    if key in card:
        card[key] = value
        return
    printings = card.pop("printings")
    card[key] = value
    card["printings"] = printings


def merge_fr(
    sets: list[dict],
    files: dict[str, dict],
    series: list[bandai.Series],
    printings: list[bandai.Printing],
    dates: dict[str, str] | None = None,
    settled: dict[str, dict] | None = None,
    twin_corrections: dict[str, str | None] | None = None,
) -> dict[str, int]:
    """Merge Bandai's French card list into sets and files in place."""
    strip_language(sets, files, "fr")
    dates = dates or {}
    by_set = {s["id"]: s for s in sets}
    code_of = {s.series_id: fr_set_code(s) for s in series}

    stats: collections.Counter[str] = collections.Counter()
    for s in series:
        code = code_of[s.series_id]
        release = {
            "language": "fr",
            "name": fr_release_name(s),
            "releaseDate": dates.get(code),
            "bandaiSeriesId": s.series_id,
            "source": bandai.cardlist(s.series_id, "fr"),
        }
        release = {k: v for k, v in release.items() if v is not None}
        if code in by_set:
            by_set[code]["releases"].append(release)
        else:
            entry = {"id": code, "type": fr_kind(s), "releases": [release]}
            sets.append(entry)
            by_set[code] = entry
            stats["new_sets"] += 1
        stats["releases"] += 1
        if "releaseDate" in release:
            stats["dated_releases"] += 1

    seen: set[str] = set()
    by_number: dict[str, list[bandai.Printing]] = collections.defaultdict(list)
    for p in printings:
        if p.printing_id in seen:
            continue
        seen.add(p.printing_id)
        by_number[p.number].append(p)

    cards = {c["number"]: c for body in files.values() for c in body["cards"]}
    english = {p["id"]: p for c in cards.values() for p in c["printings"] if opjson.language(p) == "en"}

    fr_printings: list[dict] = []
    for number, group in sorted(by_number.items()):
        group = sorted(group, key=_printing_order)
        base = group[0]
        card = cards.get(number)
        fr_text = {k: v for k, v in (("effect", base.effect), ("trigger", base.trigger)) if v}
        if card is None:
            facts = {
                "category": base.category,
                "cost": base.facts.get("cost"),
                "power": base.facts.get("power"),
                "counter": base.facts.get("counter"),
                "life": base.facts.get("life"),
                "attributes": base.facts.get("attributes") or None,
                "colors": base.facts.get("colors") or None,
                "types": base.facts.get("types") or None,
            }
            facts = {k: v for k, v in facts.items() if v not in (None, [])}
            extra = {"texts": {"fr": fr_text}} if fr_text else {}
            card = {"number": number, "name": base.name, "names": {"fr": base.name}, **facts, **extra, "printings": []}
            body = files.setdefault(import_bandai.card_file(number), {"cards": []})
            body["cards"].append(card)
            body["cards"].sort(key=lambda c: c["number"])
            cards[number] = card
            stats["new_cards"] += 1
        else:
            card["names"]["fr"] = base.name
            if fr_text:
                texts = dict(card.get("texts") or {})
                texts["fr"] = fr_text
                _insert_before_printings(card, "texts", texts)
        for p in group:
            twin = _twin(english.get(p.printing_id), code_of[p.series_id], p.rarity)
            printing_id = f"{p.printing_id}~fr"
            twin_id = twins.twin_of(
                printing_id,
                twin["id"] if twin else None,
                settled or {},
                twin_corrections or {},
            )
            printing = {
                "id": printing_id,
                "language": "fr",
                "set": code_of[p.series_id],
                "rarity": p.rarity,
                "block": twin.get("block") if twin else p.facts["block"],
                "image": p.image,
                "cardSet": p.card_set,
                "source": "bandai",
                "twinOf": twin_id,
                "finishes": list(twin["finishes"]) if twin and twin.get("finishes") else None,
            }
            printing = {k: v for k, v in printing.items() if v is not None}
            card["printings"].append(printing)
            fr_printings.append(printing)
            stats["printings"] += 1
            if twin_id:
                stats["twins"] += 1

    infer_finishes.infer(fr_printings)
    return dict(stats)


def merge_asia_en(files: dict[str, dict], printings: list[bandai.Printing]) -> dict[str, int]:
    """Fill official Bandai English names, texts, keywords, and types on East-only cards missing English data."""
    by_number: dict[str, list[bandai.Printing]] = collections.defaultdict(list)
    for p in printings:
        by_number[p.number].append(p)
    cards = {c["number"]: c for body in files.values() for c in body["cards"]}
    stats: collections.Counter[str] = collections.Counter()
    for number, group in sorted(by_number.items()):
        card = cards.get(number)
        if card is None:
            continue
        base = min(group, key=_printing_order)
        names = card.setdefault("names", {})
        if "en" not in names and base.name:
            names["en"] = base.name
            card["name"] = base.name
            stats["names_en"] += 1
        texts = dict(card.get("texts") or {})
        text_en = {k: v for k, v in (("effect", base.effect), ("trigger", base.trigger)) if v}
        if "en" not in texts and text_en:
            texts["en"] = text_en
            _insert_before_printings(card, "texts", texts)
            stats["texts_en"] += 1
            kws = keywords.extract(text_en.get("effect"), text_en.get("trigger"))
            if kws and not card.get("keywords"):
                _insert_before_printings(card, "keywords", kws)
                stats["keywords"] += 1
        if base.facts.get("types") and any(not t.isascii() for t in card.get("types") or []):
            _insert_before_printings(card, "types", base.facts["types"])
            stats["types_en"] += 1
    return dict(stats)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Import Bandai FR or Asia-EN card lists.")
    ap.add_argument("--language", choices=["fr", "asia-en"], required=True)
    ap.add_argument("--refresh-products", action="store_true", help="re-fetch Bandai FR product index pages")
    args = ap.parse_args(argv)

    series, printings = crawl_bandai.crawl(language=args.language)
    sets, files = opjson.load_sets(), opjson.load_cards()
    if args.language == "fr":
        dates = fr_release_dates(refresh=args.refresh_products)
        stats = merge_fr(sets, files, series, printings, dates, twins.load_settled(), twins.load_corrections())
        opjson.write_atomic(opjson.SETS, json.dumps(sets, indent=2, ensure_ascii=False) + "\n")
    else:
        stats = merge_asia_en(files, printings)
    for stem, body in files.items():
        opjson.write_atomic(opjson.CARDS / f"{stem}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    print(f"import_bandai_lang ({args.language}):", stats)


if __name__ == "__main__":
    main(sys.argv[1:])
