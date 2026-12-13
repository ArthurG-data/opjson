"""Import Cardmarket product IDs (idGame=18, One Piece Card Game) from Cardmarket's daily public S3 catalog.

Cardmarket publishes two unauthenticated daily JSON files on AWS S3:
- products_singles_18.json (singles across official Western and Asia-region expansions)
- products_nonsingles_18.json (booster packs, boxes, cases, starter decks, collections)

Cardmarket S3 product names for singles omit variant markers (e.g., V.1 vs V.2 Alternate Art share the exact same name
"Roronoa Zoro (OP01-001)"). This tool therefore only auto-matches unambiguous 1-to-1 pairs within explicitly mapped
expansions (mappings/cardmarket_expansions.json) and routes multi-variant or unmatched items to review/cardmarket.json
rather than guessing.

    uv run python tools/import_cardmarket.py [--fetch] [--dry-run]
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import urllib.request
from pathlib import Path

import opjson

SINGLES_URL = "https://downloads.s3.cardmarket.com/productCatalog/productList/products_singles_18.json"
NONSINGLES_URL = "https://downloads.s3.cardmarket.com/productCatalog/productList/products_nonsingles_18.json"
CACHE_DIR = opjson.ROOT / ".cache" / "cardmarket"
EXPANSIONS_PATH = opjson.ROOT / "mappings" / "cardmarket_expansions.json"
OVERRIDES_PATH = opjson.ROOT / "mappings" / "cardmarket_overrides.json"
REVIEW_PATH = opjson.ROOT / "review" / "cardmarket.json"

CARD_NUMBER_RE = re.compile(r"\(([A-Z]+[0-9]*-[0-9]{3})\)")
REGION_SUFFIX_RE = re.compile(
    r"\s*\((?:Non-English|Asia Region Lega[l]?|Japanese)\)\s*$", re.IGNORECASE
)
# Cardmarket idCategory=1626 holds seller-assembled Complete/Common/Rare/Leader sets, not official sealed products.
CARDMARKET_LOT_CATEGORY = 1626


def fetch_catalog(cache_dir: Path = CACHE_DIR, refresh: bool = False) -> tuple[list[dict], list[dict]]:
    """Load Cardmarket S3 singles and nonsingles lists, downloading them if missing or refresh=True."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    out: list[list[dict]] = []
    for filename, url in (("products_singles_18.json", SINGLES_URL),
                          ("products_nonsingles_18.json", NONSINGLES_URL)):
        path = cache_dir / filename
        if refresh or not path.exists():
            req = urllib.request.Request(url, headers={"User-Agent": opjson.USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                opjson.write_atomic(path, resp.read())
        payload = json.loads(path.read_text(encoding="utf-8"))
        out.append(payload["products"])
    return out[0], out[1]


def load_expansions(path: Path = EXPANSIONS_PATH) -> dict[int, dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {int(eid): info for eid, info in raw["expansions"].items()}


def load_overrides(path: Path = OVERRIDES_PATH) -> dict[str, dict[str, int]]:
    if not path.exists():
        return {"singles": {}, "sealed": {}}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        "singles": {k: int(v) for k, v in raw.get("singles", {}).items()},
        "sealed": {k: int(v) for k, v in raw.get("sealed", {}).items()},
    }


def extract_card_number(name: str) -> str | None:
    """Return the printed One Piece card number (e.g. 'OP01-001') from a Cardmarket single name, or None."""
    match = CARD_NUMBER_RE.search(name)
    return match.group(1) if match else None


def classify_cm_sealed(product: dict, exp_info: dict) -> tuple[str, str, str] | None:
    """Map a Cardmarket nonsingle product to (set_id, language, bucket), or None if ignored/unclassified."""
    cat = product.get("idCategory")
    if cat == CARDMARKET_LOT_CATEGORY:
        return None
    raw_name = product.get("name", "")
    name = REGION_SUFFIX_RE.sub("", raw_name).strip()
    low = name.lower()
    set_id = exp_info["set"]
    lang = exp_info["language"]

    if "pre-errata" in low:
        return None

    if cat == 1622:
        if "sleeved booster" in low:
            return (set_id, lang, "sleeved_booster_pack")
        if "box promotion" in low:
            return (set_id, lang, "promo_pack:box_promotion")
        if any(tok in low for tok in ("release event", "pre-release", "anniversary tournament pack")):
            return (set_id, lang, "promo_pack:event")
        if any(tok in low for tok in ("bonus pack", "deck pack")):
            return (set_id, lang, "promo_pack:deck_pack")
        if low.endswith("booster") or low.endswith("booster pack"):
            return (set_id, lang, "booster_pack")
        return None

    if cat == 1624:
        if "case" in low and ("booster box" in low or "12x" in low):
            return (set_id, lang, "case:booster_box")
        if "booster box" in low and "case" not in low:
            return (set_id, lang, "booster_box")
        return None

    if cat == 1625:
        if "super prerelease" in low or "super pre-release" in low:
            pre_set = exp_info.get("preReleaseSet")
            return (pre_set, lang, "starter_deck") if pre_set else None
        if any(tok in low for tok in ("bonus pack", "deck pack")):
            return (set_id, lang, "promo_pack:deck_pack")
        if "ultimate deck" in low or "ultra deck" in low:
            return (set_id, lang, "ultra_deck")
        if "starter deck" in low:
            return (set_id, lang, "starter_deck")
        return None

    if cat == 1628:
        if "double pack" in low and "display" not in low and "case" not in low:
            return (set_id, lang, "double_pack")
        if "illustration box" in low and "display" not in low and "case" not in low:
            return (set_id, lang, "illustration_box")
        if "gift collection" in low and "display" not in low and "case" not in low:
            return (set_id, lang, "gift_collection")
        if "tin" in low and "display" not in low and "case" not in low:
            return (set_id, lang, "tin")
        return None

    return None


def classify_op_sealed(product: dict) -> tuple[str, str, str] | None:
    """Map an opjson sealed product to the same (set_id, language, bucket) key space as classify_cm_sealed."""
    set_id = product["set"]
    lang = opjson.language(product)
    cat = product["category"]
    low = product["name"].lower()

    if cat == "starter_deck" and any(tok in low for tok in ("bonus pack", "deck pack")):
        return (set_id, lang, "promo_pack:deck_pack")
    if cat in ("booster_pack", "booster_box", "sleeved_booster_pack", "starter_deck", "ultra_deck",
               "double_pack", "illustration_box", "gift_collection", "tin"):
        return (set_id, lang, cat)
    if cat == "case":
        if "booster box case" in low:
            return (set_id, lang, "case:booster_box")
        return None
    if cat == "promo_pack":
        if "box promotion" in low:
            return (set_id, lang, "promo_pack:box_promotion")
        if any(tok in low for tok in ("release event", "pre-release", "anniversary tournament")):
            return (set_id, lang, "promo_pack:event")
        if any(tok in low for tok in ("bonus pack", "deck pack")):
            return (set_id, lang, "promo_pack:deck_pack")
        return None
    return None


def match_singles(
    singles: list[dict],
    files: dict[str, dict],
    expansions: dict[int, dict],
    overrides: dict[str, int] | None = None,
) -> tuple[dict[str, int], dict]:
    """Match Cardmarket singles to opjson printing IDs.

    Returns (matches={printing_id: cardmarketProductId}, review_report).
    """
    overrides = overrides or {}
    op_by_key: dict[tuple[str, str, str], list[str]] = collections.defaultdict(list)
    all_printing_ids: set[str] = set()
    for body in files.values():
        for card in body["cards"]:
            num = card["number"]
            for p in card["printings"]:
                all_printing_ids.add(p["id"])
                op_by_key[(p["set"], opjson.language(p), num)].append(p["id"])

    matches: dict[str, int] = {}
    used_cm: set[int] = set()
    for pid, cm_id in sorted(overrides.items()):
        if pid in all_printing_ids and cm_id not in used_cm:
            matches[pid] = cm_id
            used_cm.add(cm_id)

    cm_by_key: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    unmapped_expansions: collections.Counter[int] = collections.Counter()
    no_number_count = 0
    for prod in singles:
        eid = prod["idExpansion"]
        info = expansions.get(eid)
        if not info or info.get("singles") is False:
            unmapped_expansions[eid] += 1
            continue
        num = extract_card_number(prod["name"])
        if not num:
            no_number_count += 1
            continue
        cm_by_key[(info["set"], info["language"], num)].append(prod)

    multi_variant: list[dict] = []
    ambiguous_op: list[dict] = []
    unmatched_cm: list[dict] = []

    for key in sorted(cm_by_key):
        set_id, lang, num = key
        cm_list = [p for p in cm_by_key[key] if p["idProduct"] not in used_cm]
        op_list = [pid for pid in op_by_key.get(key, []) if pid not in matches]
        if not cm_list:
            continue
        if not op_list:
            unmatched_cm.append({
                "set": set_id, "language": lang, "card": num,
                "cardmarketProducts": [{"id": p["idProduct"], "name": p["name"]} for p in cm_list],
            })
        elif len(cm_list) == 1 and len(op_list) == 1:
            cm_id = cm_list[0]["idProduct"]
            matches[op_list[0]] = cm_id
            used_cm.add(cm_id)
        elif len(cm_list) > 1:
            multi_variant.append({
                "set": set_id, "language": lang, "card": num,
                "opjsonPrintings": sorted(op_list),
                "cardmarketProducts": [{"id": p["idProduct"], "name": p["name"]} for p in cm_list],
            })
        else:
            ambiguous_op.append({
                "set": set_id, "language": lang, "card": num,
                "opjsonPrintings": sorted(op_list),
                "cardmarketProducts": [{"id": p["idProduct"], "name": p["name"]} for p in cm_list],
            })

    report = {
        "matched": len(matches),
        "multiVariantCount": len(multi_variant),
        "ambiguousOpCount": len(ambiguous_op),
        "unmatchedCmCount": len(unmatched_cm),
        "noCardNumberCount": no_number_count,
        "unmappedExpansionCounts": {str(k): v for k, v in sorted(unmapped_expansions.items())},
        "multiVariant": multi_variant,
        "ambiguousOp": ambiguous_op,
        "unmatchedCm": unmatched_cm,
    }
    return matches, report


def match_sealed(
    nonsingles: list[dict],
    sealed: dict[str, dict],
    expansions: dict[int, dict],
    used_cm_ids: set[int] | None = None,
    overrides: dict[str, int] | None = None,
) -> tuple[dict[str, int], dict]:
    """Match Cardmarket nonsingles to opjson sealed product IDs.

    Returns (matches={sealed_product_id: cardmarketProductId}, review_report).
    """
    used_cm = set(used_cm_ids or set())
    overrides = overrides or {}
    op_by_key: dict[tuple[str, str, str], list[str]] = collections.defaultdict(list)
    all_sealed_ids: set[str] = set()
    for body in sealed.values():
        for prod in body["products"]:
            all_sealed_ids.add(prod["id"])
            key = classify_op_sealed(prod)
            if key is not None:
                op_by_key[key].append(prod["id"])

    matches: dict[str, int] = {}
    for pid, cm_id in sorted(overrides.items()):
        if pid in all_sealed_ids and cm_id not in used_cm:
            matches[pid] = cm_id
            used_cm.add(cm_id)

    cm_by_key: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    ignored = 0
    for prod in nonsingles:
        info = expansions.get(prod["idExpansion"])
        if not info or info.get("sealed") is False:
            ignored += 1
            continue
        key = classify_cm_sealed(prod, info)
        if key is None:
            ignored += 1
            continue
        cm_by_key[key].append(prod)

    ambiguous: list[dict] = []
    unmatched: list[dict] = []
    for key in sorted(cm_by_key):
        set_id, lang, bucket = key
        cm_list = [p for p in cm_by_key[key] if p["idProduct"] not in used_cm]
        op_list = [pid for pid in op_by_key.get(key, []) if pid not in matches]
        if not cm_list:
            continue
        if not op_list:
            unmatched.append({
                "set": set_id, "language": lang, "bucket": bucket,
                "cardmarketProducts": [{"id": p["idProduct"], "name": p["name"]} for p in cm_list],
            })
        elif len(cm_list) == 1 and len(op_list) == 1:
            cm_id = cm_list[0]["idProduct"]
            matches[op_list[0]] = cm_id
            used_cm.add(cm_id)
        else:
            ambiguous.append({
                "set": set_id, "language": lang, "bucket": bucket,
                "opjsonProducts": sorted(op_list),
                "cardmarketProducts": [{"id": p["idProduct"], "name": p["name"]} for p in cm_list],
            })

    report = {
        "matched": len(matches),
        "ambiguousCount": len(ambiguous),
        "unmatchedCount": len(unmatched),
        "ignoredCount": ignored,
        "ambiguous": ambiguous,
        "unmatched": unmatched,
    }
    return matches, report


def apply_singles(files: dict[str, dict], matches: dict[str, int]) -> set[str]:
    """Stamp cardmarketProductId onto matched printings (and clear stale ones). Returns changed file stems."""
    changed: set[str] = set()
    for stem, body in files.items():
        dirty = False
        for card in body["cards"]:
            for p in card["printings"]:
                want = matches.get(p["id"])
                idents = p.get("identifiers")
                have = idents.get("cardmarketProductId") if idents else None
                if want == have:
                    continue
                dirty = True
                if want is None:
                    del idents["cardmarketProductId"]
                    if not idents:
                        del p["identifiers"]
                else:
                    if idents is None:
                        p["identifiers"] = {"cardmarketProductId": want}
                    else:
                        idents["cardmarketProductId"] = want
        if dirty:
            changed.add(stem)
    return changed


def apply_sealed(sealed: dict[str, dict], matches: dict[str, int]) -> set[str]:
    """Stamp cardmarketProductId onto matched sealed products (and clear stale ones). Returns changed file stems."""
    changed: set[str] = set()
    for stem, body in sealed.items():
        dirty = False
        for prod in body["products"]:
            want = matches.get(prod["id"])
            idents = prod.get("identifiers")
            have = idents.get("cardmarketProductId") if idents else None
            if want == have:
                continue
            dirty = True
            if want is None:
                del idents["cardmarketProductId"]
                if not idents:
                    del prod["identifiers"]
            else:
                if idents is None:
                    prod["identifiers"] = {"cardmarketProductId": want}
                else:
                    idents["cardmarketProductId"] = want
        if dirty:
            changed.add(stem)
    return changed


def main() -> None:
    ap = argparse.ArgumentParser(description="Import Cardmarket idGame=18 product IDs into opjson.")
    ap.add_argument("--fetch", action="store_true", help="Re-download Cardmarket S3 JSON files into .cache/cardmarket/")
    ap.add_argument("--dry-run", action="store_true", help="Compute matches and print stats without writing files")
    args = ap.parse_args()

    singles, nonsingles = fetch_catalog(refresh=args.fetch)
    expansions = load_expansions()
    overrides = load_overrides()
    files = opjson.load_cards()
    sealed = opjson.load_sealed()

    single_matches, single_report = match_singles(singles, files, expansions, overrides["singles"])
    sealed_matches, sealed_report = match_sealed(
        nonsingles, sealed, expansions, used_cm_ids=set(single_matches.values()), overrides=overrides["sealed"]
    )

    print(
        f"Cardmarket singles: {single_report['matched']} matched, "
        f"{single_report['multiVariantCount']} multi-variant, "
        f"{single_report['ambiguousOpCount']} ambiguous-op, "
        f"{single_report['unmatchedCmCount']} unmatched-cm"
    )
    print(
        f"Cardmarket sealed:  {sealed_report['matched']} matched, "
        f"{sealed_report['ambiguousCount']} ambiguous, "
        f"{sealed_report['unmatchedCount']} unmatched"
    )

    if args.dry_run:
        return

    def _write_json(path: Path, doc: dict) -> None:
        opjson.write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")

    changed_cards = apply_singles(files, single_matches)
    for stem in sorted(changed_cards):
        _write_json(opjson.CARDS / f"{stem}.json", files[stem])

    changed_sealed = apply_sealed(sealed, sealed_matches)
    for stem in sorted(changed_sealed):
        _write_json(opjson.SEALED / f"{stem}.json", sealed[stem])

    review_doc = {
        "note": "Generated by tools/import_cardmarket.py from Cardmarket S3 idGame=18. Multi-variant singles share identical names in S3 and require variant verification or mappings/cardmarket_overrides.json.",
        "singles": {k: v for k, v in single_report.items() if k != "matched"} | {"matched": single_report["matched"]},
        "sealed": {k: v for k, v in sealed_report.items() if k != "matched"} | {"matched": sealed_report["matched"]},
    }
    _write_json(REVIEW_PATH, review_doc)
    print(f"Updated {len(changed_cards)} card files, {len(changed_sealed)} sealed files, and review/cardmarket.json")


if __name__ == "__main__":
    main()
