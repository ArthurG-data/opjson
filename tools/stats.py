"""Dataset coverage and health dashboard for opjson.

    uv run python tools/stats.py [--json] [--write PATH]

Summarizes sets, cards, printings (by language/source), field coverage percentages,
rules/legality/translations, sealed product completeness, UUID registry health,
and review queue sizes. Designed to run in CI and locally with zero network calls.
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

import opjson

ROOT = opjson.ROOT
REVIEW = ROOT / "review"
RULES = ROOT / "rules"
LEGALITY = ROOT / "legality"
BLOCKS_FILE = ROOT / "sets" / "blocks.json"
TRANSLATIONS_FILE = ROOT / "data" / "translations.json"

PROMO_SETS = frozenset({"P", "OTHER", "OP-PR", "OP-CS", "OP-RP"})


def _pct(num: int, den: int) -> float:
    return round(100.0 * num / den, 2) if den else 0.0


def _cov(num: int, den: int) -> dict:
    return {"count": num, "total": den, "pct": _pct(num, den)}


def _load_json(path: Path) -> dict | list | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _review_stats() -> dict:
    out: dict[str, object] = {}
    logos = _load_json(REVIEW / "logos.json")
    if isinstance(logos, list):
        out["logos"] = len(logos)
    key_art = _load_json(REVIEW / "key_art.json")
    if isinstance(key_art, list):
        out["keyArt"] = len(key_art)
    blocks = _load_json(REVIEW / "blocks.json")
    if isinstance(blocks, dict):
        out["blocks"] = {k: len(v) for k, v in blocks.items() if isinstance(v, list)}
    reprint = _load_json(REVIEW / "reprint-art.json")
    if isinstance(reprint, dict):
        out["reprintArt"] = {k: len(v) for k, v in reprint.items() if isinstance(v, list)}
    twins = _load_json(REVIEW / "twins.json")
    if isinstance(twins, dict):
        out["twins"] = {k: len(v) for k, v in twins.items() if isinstance(v, list)}
    artists = _load_json(REVIEW / "artists.json")
    if isinstance(artists, list):
        out["artists"] = len(artists)
    tcg = _load_json(REVIEW / "tcgplayer-68.json")
    if isinstance(tcg, dict):
        out["tcgplayer"] = {k: len(v) for k, v in tcg.items() if isinstance(v, list)}
    lim = _load_json(REVIEW / "limitless-crosscheck.json")
    if isinstance(lim, dict):
        out["limitless"] = {
            "genuineDisagreements": len(lim.get("tcgplayerDisagreements", [])),
            "reconciled": sum(lim.get("reconciledSummary", {}).values()),
            "artistClashes": len(lim.get("artistClashes", [])),
            "limitlessIdsNotInOpjson": len(lim.get("limitlessIdsNotInOpjson", [])),
        }
    cm = _load_json(REVIEW / "cardmarket.json")
    if isinstance(cm, dict):
        singles = cm.get("singles", {})
        sealed = cm.get("sealed", {})
        out["cardmarket"] = {
            "multiVariantSingles": singles.get("multiVariantCount", 0),
            "ambiguousOpSingles": singles.get("ambiguousOpCount", 0),
            "unmatchedCmSingles": singles.get("unmatchedCmCount", 0),
            "ambiguousSealed": sealed.get("ambiguousCount", 0),
            "unmatchedSealed": sealed.get("unmatchedCount", 0),
        }
    ja = _load_json(REVIEW / "japanese.json")
    if isinstance(ja, dict):
        out["japanese"] = {
            "attributeDisagreements": len(ja.get("attributeDisagreements", [])),
            "untranslatedTypes": len(ja.get("untranslatedTypes", [])),
        }
    return out


def collect_stats() -> dict:
    sets = opjson.load_sets()
    card_files = opjson.load_cards()
    sealed_files = opjson.load_sealed()

    cards = [c for body in card_files.values() for c in body["cards"]]
    printings = [p for c in cards for p in c["printings"]]
    sealed = [p for body in sealed_files.values() for p in body["products"]]

    # Sets
    sets_by_type = collections.Counter(s["type"] for s in sets)
    sets_by_lang = {
        lang: sum(1 for s in sets if opjson.has_release(s, lang))
        for lang in opjson.LANGUAGES
    }
    blocks_doc = _load_json(BLOCKS_FILE)
    blocks_count = len(blocks_doc.get("blocks", [])) if isinstance(blocks_doc, dict) else 0
    cm_exp = _load_json(ROOT / "mappings" / "cardmarket_expansions.json")
    cm_exp_sets = {
        v["set"]
        for v in (cm_exp.get("expansions", {}) if isinstance(cm_exp, dict) else {}).values()
        if isinstance(v, dict) and v.get("set")
    }

    # Cards
    non_don_cards = [c for c in cards if c["number"] != "DON"]
    card_texts_by_lang = {
        lang: sum(1 for c in non_don_cards if lang in (c.get("texts") or {}))
        for lang in opjson.LANGUAGES
    }
    card_names_by_lang = {
        lang: sum(1 for c in non_don_cards if lang in (c.get("names") or {}))
        for lang in opjson.LANGUAGES
    }

    # Printings
    by_lang = collections.Counter(opjson.language(p) for p in printings)
    by_source = collections.Counter(p["source"] for p in printings)
    image_status = collections.Counter(opjson.image_metadata(p)[0] for p in printings)

    en_printings = [p for p in printings if opjson.language(p) == "en"]
    en_bandai = [p for p in en_printings if p["source"] == "bandai"]
    en_non_promo = [p for p in en_printings if p["set"] not in PROMO_SETS and not p["set"].endswith(("-PRE", "-RE", "-ANN"))]
    non_en_printings = [p for p in printings if opjson.language(p) != "en"]
    non_don_printings = [p for c in cards if c["number"] != "DON" for p in c["printings"]]

    # Sealed
    sealed_status = collections.Counter(p.get("contentsStatus", "unset") for p in sealed)
    sealed_by_lang = collections.Counter(p.get("language", "en") for p in sealed)
    sealed_by_cat = collections.Counter(p.get("category", "unknown") for p in sealed)

    # Rules & legality
    rules_doc = _load_json(RULES / "rules.json")
    errata_doc = _load_json(RULES / "errata.json")
    rulings_doc = _load_json(RULES / "rulings.json")
    formats_doc = _load_json(LEGALITY / "formats.json")
    bans_doc = _load_json(LEGALITY / "bans.json")
    block_desig_doc = _load_json(LEGALITY / "block_designations.json")
    translations = _load_json(TRANSLATIONS_FILE)

    errata_entries = errata_doc.get("entries", []) if isinstance(errata_doc, dict) else []
    errata_cards = {e["card"] for e in errata_entries if isinstance(e, dict) and e.get("card")}

    rulings_list = rulings_doc.get("rulings", []) if isinstance(rulings_doc, dict) else []
    rulings_cards = {
        cn
        for item in rulings_list
        if isinstance(item, dict)
        for cn in (item.get("cards") or ([item["card"]] if item.get("card") else []))
    }

    # UUID registry: active = distinct UUIDs referenced by live records; retired = registered UUIDs not currently live.
    reg = _load_json(ROOT / "data" / "uuids.json") or {}
    live_uuids: dict[str, set[str]] = {
        "sets": {s["uuid"] for s in sets if "uuid" in s},
        "cards": {c["uuid"] for c in cards if "uuid" in c},
        "oracles": {c["oracleId"] for c in cards if "oracleId" in c},
        "printings": {p["uuid"] for p in printings if "uuid" in p},
        "versions": {p["versionId"] for p in printings if "versionId" in p},
        "illustrations": {p["illustrationId"] for p in printings if "illustrationId" in p},
        "products": {p["uuid"] for p in sealed if "uuid" in p},
    }
    uuid_stats = {}
    for kind, live in live_uuids.items():
        bucket = reg.get(kind, {})
        all_known = set(bucket.get("keys", {}).values()) if isinstance(bucket, dict) else set()
        uuid_stats[kind] = {
            "active": len(live),
            "retired": len(all_known - live),
        }

    return {
        "sets": {
            "total": len(sets),
            "blocks": blocks_count,
            "byType": dict(sorted(sets_by_type.items())),
            "byLanguage": sets_by_lang,
            "withLogo": _cov(sum(1 for s in sets if any(r.get("logo") for r in s.get("releases", []))), len(sets)),
            "withKeyArt": _cov(sum(1 for s in sets if any(r.get("keyArt") for r in s.get("releases", []))), len(sets)),
            "withPrintedSize": _cov(sum(1 for s in sets if s.get("printedSize") is not None), len(sets)),
            "withCardmarketExpansion": _cov(sum(1 for s in sets if s["id"] in cm_exp_sets), len(sets)),
            "withTcgplayerGroups": _cov(sum(1 for s in sets if s.get("tcgplayerGroupIds")), len(sets)),
        },
        "cards": {
            "total": len(cards),
            "nonDon": len(non_don_cards),
            "namesByLanguage": {lang: _cov(cnt, len(non_don_cards)) for lang, cnt in card_names_by_lang.items()},
            "textsByLanguage": {lang: _cov(cnt, len(non_don_cards)) for lang, cnt in card_texts_by_lang.items()},
            "withKeywords": _cov(sum(1 for c in non_don_cards if c.get("keywords")), len(non_don_cards)),
            "withErrata": len(errata_cards),
        },
        "printings": {
            "total": len(printings),
            "byLanguage": {lang: by_lang.get(lang, 0) for lang in opjson.LANGUAGES},
            "bySource": dict(sorted(by_source.items())),
            "imageStatus": dict(sorted(image_status.items())),
            "coverage": {
                "rarity": _cov(sum(1 for p in printings if p.get("rarity")), len(printings)),
                "finishesAll": _cov(sum(1 for p in printings if p.get("finishes")), len(printings)),
                "finishesEn": _cov(sum(1 for p in en_printings if p.get("finishes")), len(en_printings)),
                "finishesEnNonPromo": _cov(sum(1 for p in en_non_promo if p.get("finishes")), len(en_non_promo)),
                "artistAll": _cov(sum(1 for p in printings if p.get("artist")), len(printings)),
                "artistEn": _cov(sum(1 for p in en_printings if p.get("artist")), len(en_printings)),
                "artistEnBandai": _cov(sum(1 for p in en_bandai if p.get("artist")), len(en_bandai)),
                "blockNonDon": _cov(sum(1 for p in non_don_printings if p.get("block")), len(non_don_printings)),
                "illustrationId": _cov(sum(1 for p in printings if p.get("illustrationId")), len(printings)),
                "tcgplayerEn": _cov(
                    sum(1 for p in en_printings if p.get("identifiers", {}).get("tcgplayerProductIds")),
                    len(en_printings),
                ),
                "cardmarketAll": _cov(
                    sum(1 for p in printings if p.get("identifiers", {}).get("cardmarketProductId")),
                    len(printings),
                ),
                "cardmarketEn": _cov(
                    sum(1 for p in en_printings if p.get("identifiers", {}).get("cardmarketProductId")),
                    len(en_printings),
                ),
                "twinOfNonEn": _cov(sum(1 for p in non_en_printings if p.get("twinOf")), len(non_en_printings)),
            },
            "flags": {
                "hasParallelStar": sum(1 for p in printings if p.get("hasParallelStar")),
                "stamp": sum(1 for p in printings if p.get("stamp")),
                "isFullArt": sum(1 for p in printings if p.get("isFullArt")),
                "isReprint": sum(1 for p in printings if p.get("isReprint")),
            },
        },
        "sealed": {
            "total": len(sealed),
            "byLanguage": dict(sorted(sealed_by_lang.items())),
            "byCategory": dict(sorted(sealed_by_cat.items())),
            "contentsStatus": {
                k: _cov(sealed_status.get(k, 0), len(sealed))
                for k in ("complete", "partial", "unknown")
            },
            "withOtherContents": sum(1 for p in sealed if p.get("contents", {}).get("other")),
            "withTcgplayer": _cov(
                sum(1 for p in sealed if p.get("identifiers", {}).get("tcgplayerProductIds")),
                len(sealed),
            ),
            "withCardmarket": _cov(
                sum(1 for p in sealed if p.get("identifiers", {}).get("cardmarketProductId")),
                len(sealed),
            ),
        },
        "rulesAndLegality": {
            "ruleDocuments": len(rules_doc.get("documents", [])) if isinstance(rules_doc, dict) else 0,
            "errataEntries": len(errata_entries),
            "faqDocuments": len(rulings_doc.get("documents", [])) if isinstance(rulings_doc, dict) else 0,
            "rulingsTotal": len(rulings_list),
            "rulingsCards": len(rulings_cards),
            "formats": len(formats_doc.get("formats", [])) if isinstance(formats_doc, dict) else 0,
            "banEvents": len(bans_doc.get("events", [])) if isinstance(bans_doc, dict) else 0,
            "blockDesignations": len(block_desig_doc.get("designations", [])) if isinstance(block_desig_doc, dict) else 0,
            "translationSections": (
                {k: len(v) for k, v in translations.items() if isinstance(v, dict) and not k.startswith("_")}
                if isinstance(translations, dict) else {}
            ),
        },
        "uuids": uuid_stats,
        "review": _review_stats(),
    }


def _fmt_cov(c: dict) -> str:
    return f"{c['count']:,} / {c['total']:,} ({c['pct']:.2f}%)"


def render_markdown(stats: dict) -> str:
    lines: list[str] = ["# opjson Dataset Statistics", ""]

    s = stats["sets"]
    lines += [
        "## Sets & Blocks",
        f"- **Sets**: {s['total']:,} ({s['blocks']} blocks)",
        "- **By type**: " + ", ".join(f"{k}={v}" for k, v in s["byType"].items()),
        "- **By language release**: " + ", ".join(f"{k}={v}" for k, v in s["byLanguage"].items()),
        f"- **Logo**: {_fmt_cov(s['withLogo'])} | **Key art**: {_fmt_cov(s['withKeyArt'])} | **printedSize**: {_fmt_cov(s['withPrintedSize'])}",
        f"- **TCGplayer groups**: {_fmt_cov(s['withTcgplayerGroups'])} | **Cardmarket expansions**: {_fmt_cov(s['withCardmarketExpansion'])}",
        "",
    ]

    c = stats["cards"]
    lines += [
        "## Cards",
        f"- **Total cards**: {c['total']:,} ({c['nonDon']:,} non-DON)",
        "- **Localized names**: " + ", ".join(f"{k} {v['pct']:.1f}%" for k, v in c["namesByLanguage"].items()),
        "- **Localized texts**: " + ", ".join(f"{k} {v['pct']:.1f}%" for k, v in c["textsByLanguage"].items()),
        f"- **Keywords**: {_fmt_cov(c['withKeywords'])} | **Cards with official errata**: {c['withErrata']:,}",
        "",
    ]

    p = stats["printings"]
    cov = p["coverage"]
    lines += [
        "## Printings",
        f"- **Total printings**: {p['total']:,}",
        "- **By language**: " + ", ".join(f"{k}={v:,}" for k, v in p["byLanguage"].items()),
        "- **By source**: " + ", ".join(f"{k}={v:,}" for k, v in p["bySource"].items()),
        "- **Image status**: " + ", ".join(f"{k}={v:,}" for k, v in p["imageStatus"].items()),
        f"- **Rarity**: {_fmt_cov(cov['rarity'])}",
        f"- **Finishes**: all {_fmt_cov(cov['finishesAll'])} | EN {_fmt_cov(cov['finishesEn'])} | EN non-promo {_fmt_cov(cov['finishesEnNonPromo'])}",
        f"- **Artist**: all {_fmt_cov(cov['artistAll'])} | EN {_fmt_cov(cov['artistEn'])} | EN Bandai {_fmt_cov(cov['artistEnBandai'])}",
        f"- **Block (non-DON)**: {_fmt_cov(cov['blockNonDon'])} | **illustrationId**: {_fmt_cov(cov['illustrationId'])}",
        f"- **TCGplayer (EN)**: {_fmt_cov(cov['tcgplayerEn'])} | **Cardmarket (EN)**: {_fmt_cov(cov['cardmarketEn'])} (all {_fmt_cov(cov['cardmarketAll'])})",
        f"- **twinOf (non-EN)**: {_fmt_cov(cov['twinOfNonEn'])}",
        "- **Visual flags**: " + ", ".join(f"{k}={v:,}" for k, v in p["flags"].items()),
        "",
    ]

    se = stats["sealed"]
    cs = se["contentsStatus"]
    lines += [
        "## Sealed Products",
        f"- **Total sealed**: {se['total']:,} (" + ", ".join(f"{k}={v}" for k, v in se["byLanguage"].items()) + ")",
        f"- **Contents status**: complete {_fmt_cov(cs['complete'])} | partial {_fmt_cov(cs['partial'])} | unknown {_fmt_cov(cs['unknown'])}",
        f"- **With non-card accessories (`contents.other`)**: {se['withOtherContents']:,}",
        f"- **TCGplayer**: {_fmt_cov(se['withTcgplayer'])} | **Cardmarket**: {_fmt_cov(se['withCardmarket'])}",
        "",
    ]

    rl = stats["rulesAndLegality"]
    lines += [
        "## Rules, Legality & Translations",
        f"- **Official rule documents**: {rl['ruleDocuments']:,} | **Errata**: {rl['errataEntries']:,} entries | **FAQ PDFs**: {rl['faqDocuments']:,} ({rl['rulingsTotal']:,} Q&As across {rl['rulingsCards']:,} cards)",
        f"- **Formats**: {rl['formats']} | **Ban/restriction events**: {rl['banEvents']} | **Block designations**: {rl['blockDesignations']}",
        "- **Translation vocabularies**: " + ", ".join(f"{k}={v}" for k, v in rl["translationSections"].items()),
        "",
    ]

    lines.append("## UUID Registry")
    for kind, u in stats["uuids"].items():
        lines.append(f"- **{kind}**: {u['active']:,} active, {u['retired']:,} retired")
    lines.append("")

    lines.append("## Review Queues")
    for k, v in stats["review"].items():
        if isinstance(v, dict):
            lines.append(f"- **{k}**: " + ", ".join(f"{sk}={sv}" for sk, sv in v.items()))
        else:
            lines.append(f"- **{k}**: {v}")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Report opjson dataset coverage and review queue health.")
    ap.add_argument("--json", action="store_true", help="output machine-readable JSON instead of markdown")
    ap.add_argument("--write", type=Path, help="also write the output to a file")
    args = ap.parse_args()

    stats = collect_stats()
    output = json.dumps(stats, indent=2, ensure_ascii=False) + "\n" if args.json else render_markdown(stats)
    if args.write:
        opjson.write_atomic(args.write, output)
    print(output, end="")


if __name__ == "__main__":
    main()
