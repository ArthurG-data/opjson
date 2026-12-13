"""Populate official Bandai card text (en, ja, asia-en), extracted keywords, bandai_corrections, and pre-errata
printedText onto data/cards/*.json.

    uv run python tools/import_texts.py

Reads cached Bandai series pages from .cache/bandai/ (en), .cache/bandai/ja/ (ja), and .cache/bandai/asia-en/
(official English fallback for East-only cards), applies mappings/bandai_corrections.json, and annotates
pre-errata printedText on English printings whose release predates an official text erratum in rules/errata.json.
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

import bandai
import crawl_bandai
import keywords
import opjson

CORRECTIONS = opjson.ROOT / "mappings" / "bandai_corrections.json"
ERRATA = opjson.RULES_DIR / "errata.json"


def _order(p: bandai.Printing) -> tuple:
    return ({None: 0, "p": 1, "r": 2}[p.variant_kind], p.variant_n or 0, p.printing_id)


def load_cached_bandai(language: str) -> dict[str, bandai.Printing]:
    """Read every cached series HTML page for language and return {card_number: canonical Printing}."""
    cache_dir = crawl_bandai.cache(language)
    if not cache_dir.exists():
        return {}
    by_number: dict[str, list[bandai.Printing]] = collections.defaultdict(list)
    for html_path in sorted(cache_dir.glob("*.html")):
        page = html_path.read_text(encoding="utf-8", errors="replace")
        if bandai.CARDLIST_MARKER not in page:
            continue
        series_id = html_path.stem.rsplit("_", 1)[-1]
        for p in bandai.parse_cards(page, series_id, language):
            by_number[p.number].append(p)
    return {num: min(group, key=_order) for num, group in by_number.items()}


def _text_dict(p: bandai.Printing | None) -> dict[str, str] | None:
    if p is None:
        return None
    d = {k: v for k, v in (("effect", p.effect), ("trigger", p.trigger)) if v}
    return d or None


def _set_release_dates(sets: list[dict], language: str = "en") -> dict[str, str]:
    """{set_id: ISO releaseDate} for language, falling back to parent set releaseDate when a child stamp set has none."""
    by_id = {s["id"]: s for s in sets}
    direct: dict[str, str] = {}
    for s in sets:
        for r in s.get("releases", []):
            if r["language"] == language and r.get("releaseDate"):
                direct[s["id"]] = r["releaseDate"]
    out = dict(direct)
    for s in sets:
        if s["id"] not in out and s.get("parent") in direct:
            out[s["id"]] = direct[s["parent"]]
    return out


def _errata_by_card(errata_doc: dict | None) -> dict[str, list[dict]]:
    """{card_number: [text errata entries sorted chronologically by date]}."""
    if not errata_doc:
        return {}
    grouped: dict[str, list[dict]] = collections.defaultdict(list)
    for entry in errata_doc.get("entries", []):
        if entry.get("kind") == "text" and entry.get("before") and entry.get("date"):
            grouped[entry["card"]].append(entry)
    for entries in grouped.values():
        entries.sort(key=lambda e: e["date"])
    return dict(grouped)


def pre_errata_text(printing: dict, card_errata: list[dict], release_dates: dict[str, str]) -> str | None:
    """Return pre-errata printed text if an English printing predates an official text erratum, else None."""
    if opjson.language(printing) != "en" or not card_errata:
        return None
    rel_date = release_dates.get(printing["set"])
    if not rel_date:
        return None
    for entry in card_errata:
        edate = entry["date"]
        if rel_date < edate or (rel_date == edate and printing["set"] == entry.get("set")):
            return entry["before"]
    return None


def _insert_before_printings(card: dict, key: str, value) -> None:
    printings = card.pop("printings")
    card[key] = value
    card["printings"] = printings


def apply_texts(
    sets: list[dict],
    files: dict[str, dict],
    en_cards: dict[str, bandai.Printing],
    ja_cards: dict[str, bandai.Printing],
    asia_en_cards: dict[str, bandai.Printing],
    corrections: dict[str, dict] | None = None,
    errata_doc: dict | None = None,
) -> dict[str, int]:
    """Update cards and printings in place with official texts, keywords, corrections, and pre-errata printedText."""
    corrections = {k: v for k, v in (corrections or {}).items() if not k.startswith("_")}
    errata_map = _errata_by_card(errata_doc)
    en_dates = _set_release_dates(sets, "en")

    stats = collections.Counter()
    for body in files.values():
        for card in body["cards"]:
            num = card["number"]
            # Apply editorial fact corrections (e.g. Bandai EN attribute mistakes verified from physical scans).
            fixed = corrections.get(num, {}).get("facts", {})
            for fk, fv in fixed.items():
                if card.get(fk) != fv:
                    card[fk] = fv
                    stats["facts_corrected"] += 1

            en_p = en_cards.get(num)
            aen_p = asia_en_cards.get(num)
            ja_p = ja_cards.get(num)

            # Fill missing English name on East-only cards from official Bandai Asia-EN.
            if "en" not in card["names"] and aen_p is not None and aen_p.name:
                card["names"]["en"] = aen_p.name
                card["name"] = aen_p.name
                stats["names_en_from_asia_en"] += 1

            # Build official oracle texts dict (Global EN takes precedence over Asia-EN).
            texts = dict(card.get("texts", {}))
            en_text = _text_dict(en_p) or _text_dict(aen_p)
            if en_text:
                texts["en"] = en_text
                if en_p is None and aen_p is not None:
                    stats["texts_en_from_asia_en"] += 1
            ja_text = _text_dict(ja_p)
            if ja_text:
                texts["ja"] = ja_text

            if texts:
                _insert_before_printings(card, "texts", texts)
                stats["cards_with_texts"] += 1
                if "en" in texts:
                    stats["texts_en"] += 1
                    kws = keywords.extract(texts["en"].get("effect"), texts["en"].get("trigger"))
                    if kws:
                        _insert_before_printings(card, "keywords", kws)
                        stats["cards_with_keywords"] += 1
                    else:
                        card.pop("keywords", None)
                if "ja" in texts:
                    stats["texts_ja"] += 1

            # Annotate pre-errata printedText on English printings released before a text erratum.
            card_errata = errata_map.get(num, [])
            for p in card["printings"]:
                pt = pre_errata_text(p, card_errata, en_dates)
                if pt:
                    p["printedText"] = pt
                    stats["printings_with_printed_text"] += 1
                else:
                    p.pop("printedText", None)

    return dict(stats)


def main() -> None:
    sets = opjson.load_sets()
    files = opjson.load_cards()
    en_cards = load_cached_bandai("en")
    ja_cards = load_cached_bandai("ja")
    asia_en_cards = load_cached_bandai("asia-en")
    corrections = json.loads(CORRECTIONS.read_text(encoding="utf-8")) if CORRECTIONS.exists() else {}
    errata_doc = json.loads(ERRATA.read_text(encoding="utf-8")) if ERRATA.exists() else None

    stats = apply_texts(sets, files, en_cards, ja_cards, asia_en_cards, corrections, errata_doc)
    for stem, body in files.items():
        opjson.write_atomic(opjson.CARDS / f"{stem}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    print("import_texts:", ", ".join(f"{k}={v}" for k, v in sorted(stats.items())))


if __name__ == "__main__":
    main()
