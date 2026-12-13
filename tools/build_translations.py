"""Build data/translations.json (published as AllTranslations.json) from mappings/translations.json and cached
official Bandai card lists across all 5 languages (en/asia-en, ja, fr, zh-cn, ko).

    uv run python tools/build_translations.py

Combines the curated closed-vocabulary translations (category, colors, attributes, rarity, keywords,
finishes, treatments, setType, legalityStatus) with localized card traits (`types`, e.g. Straw Hat Crew <->
麦わらの一味 <-> Équipage de Chapeau de Paille <-> 草帽一伙 <-> 밀짚모자 일당) mined directly from the
cached official Bandai portals.
"""
from __future__ import annotations

import collections
import copy
import json

from jsonschema import Draft202012Validator, FormatChecker

import bandai
import crawl_bandai
import import_bandai_cn
import import_bandai_kr
import opjson

ROOT = opjson.ROOT
CURATED = ROOT / "mappings" / "translations.json"
OUT = opjson.TRANSLATIONS
TYPE_SHARE = 0.85


def _cached_bandai_types(language: str) -> dict[str, list[str]]:
    """{card_number: [localized types]} from cached Bandai HTML cardlist pages (en, asia-en, ja, fr)."""
    cache_dir = crawl_bandai.cache(language)
    first = crawl_bandai.FIRST_SERIES.get(language)
    if not first or not cache_dir.is_dir():
        return {}
    index_file = bandai.cache_path(bandai.cardlist(first, language), cache_dir)
    if not index_file.exists():
        return {}
    series = bandai.parse_series(index_file.read_text(encoding="utf-8"), language)
    out: dict[str, list[str]] = {}
    for s in series:
        page_file = bandai.cache_path(bandai.cardlist(s.series_id, language), cache_dir)
        if not page_file.exists():
            continue
        for p in bandai.parse_cards(page_file.read_text(encoding="utf-8"), s.series_id, language):
            if p.number not in out and p.facts.get("types"):
                out[p.number] = p.facts["types"]
    return out


def _cached_cn_types() -> dict[str, list[str]]:
    """{card_number: [Simplified Chinese traits]} from cached Bandai China details.jsonl."""
    details_path = import_bandai_cn.CACHE / "details.jsonl"
    if not details_path.exists():
        return {}
    out: dict[str, list[str]] = {}
    for line in details_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parsed = import_bandai_cn.parse_detail(json.loads(line))
        if parsed and parsed.number not in out and parsed.facts.get("types"):
            out[parsed.number] = parsed.facts["types"]
    return out


def _cached_kr_types() -> dict[str, list[str]]:
    """{card_number: [Korean traits]} from cached Bandai Korea page_*.html files."""
    if not import_bandai_kr.CACHE.is_dir():
        return {}
    out: dict[str, list[str]] = {}
    for page_path in sorted(import_bandai_kr.CACHE.glob("page_*.html")):
        for p in import_bandai_kr.parse_page(page_path.read_text(encoding="utf-8")):
            if p.number not in out and p.facts.get("types"):
                out[p.number] = p.facts["types"]
    return out


def mine_type_translations(en_types: dict[str, list[str]], other_types: dict[str, list[str]]) -> dict[str, str]:
    """Pair English card traits with another language's official traits when list lengths match and >= TYPE_SHARE agree."""
    seen: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for number, en_list in en_types.items():
        other_list = other_types.get(number)
        if other_list and len(en_list) == len(other_list):
            for e, o in zip(en_list, other_list):
                if e and o:
                    seen[e][o] += 1
    out: dict[str, str] = {}
    for en_val, counts in sorted(seen.items()):
        top, n = counts.most_common(1)[0]
        if n >= TYPE_SHARE * sum(counts.values()):
            out[en_val] = top
    return out


def build() -> dict[str, dict[str, dict[str, str]]]:
    base = copy.deepcopy(json.loads(CURATED.read_text(encoding="utf-8")))
    en_types = _cached_bandai_types("en")
    for number, tlist in _cached_bandai_types("asia-en").items():
        en_types.setdefault(number, tlist)

    all_en_types = sorted({t for tlist in en_types.values() for t in tlist if t})
    if all_en_types:
        base.setdefault("en", {})["types"] = {t: t for t in all_en_types}

    miners = {
        "ja": lambda: _cached_bandai_types("ja"),
        "fr": lambda: _cached_bandai_types("fr"),
        "zh-cn": _cached_cn_types,
        "ko": _cached_kr_types,
    }
    for lang, loader in miners.items():
        other = loader()
        if other:
            mined = mine_type_translations(en_types, other)
            if mined:
                base.setdefault(lang, {})["types"] = mined

    ordered = {
        lang: {
            vocab: dict(sorted(entries.items()))
            for vocab, entries in sorted(vocabs.items())
        }
        for lang, vocabs in sorted(base.items())
    }
    schema = json.loads((opjson.SCHEMAS / "translations.schema.json").read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(ordered))
    if errors:
        raise ValueError(
            "translations.schema.json failed:\n" + "\n".join(f"{e.json_path}: {e.message}" for e in errors[:15])
        )
    return ordered


def main() -> None:
    doc = build()
    opjson.write_atomic(OUT, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    summary = {lang: {v: len(m) for v, m in vocabs.items()} for lang, vocabs in doc.items()}
    print("data/translations.json written:", summary)


if __name__ == "__main__":
    main()
