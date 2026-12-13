"""Enrich sets/sets.json and data/cards/*.json with canonical metadata, overrides, cross-links, and visual frame flags.

    uv run python tools/enrich.py

Runs after the importers (import_bandai, import_tcgplayer, import_bandai_ja, import_bandai_lang, import_bandai_cn,
import_bandai_kr, link_twins, link_reprint_art) and before infer_finishes.py and uuids.py. Everything it does is
deterministic and idempotent:

1. Sets:
   - Classifies Starter Deck EX sets (ST21, ST22, ST30) as starter_deck_ex.
   - Populates `series` (product-line label), `counterparts` (regional split/merged sets such as OP14-EB04 <-> OP14/EB04
     and ST31-ST34 <-> ST31/ST34), `printedSize` (Bandai's numbered base set size), and per-release `bandaiSeriesId`.
2. Printings:
   - Normalises `rarity` through rarities.normalise() (SP CARD -> SP, PR -> P; DON cards default to DON!!).
   - Applies curated overrides from mappings/print_overrides.json (tools/decisions.py).
   - Propagates `block` across `artOf`, `twinOf`, and stamp-set `parent` sets (never on DON!!).
   - Propagates `artist` across `twinOf` and `artOf`.
   - Propagates artwork-intrinsic `treatments` and `foil-pattern` promoTypes across `twinOf`, and classifies
     non-EN-only parallels/reprints directly from Bandai suffix and rarity metadata.
   - Propagates `finishes` across `twinOf` when a non-English twin lacks finishes.
   - Derives structured visual frame flags (`hasParallelStar`, `stamp`, `isFullArt`, `isReprint`).
"""
from __future__ import annotations

import collections
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import decisions
import opjson
import rarities

STARTER_DECK_EX = frozenset({"ST21", "ST22", "ST30"})

# Regional counterparts where markets merge or split releases.
COUNTERPARTS: dict[str, list[str]] = {
    "OP14-EB04": ["OP14", "EB04"],
    "OP15-EB04": ["OP15", "EB04"],
    "OP14": ["OP14-EB04"],
    "OP15": ["OP15-EB04"],
    "EB04": ["OP14-EB04", "OP15-EB04"],
    "ST31-ST34": ["ST31", "ST34"],
    "ST32-ST36": ["ST32", "ST36"],
    "ST33-ST35": ["ST33", "ST35"],
    "ST31": ["ST31-ST34"],
    "ST34": ["ST31-ST34"],
    "ST32": ["ST32-ST36"],
    "ST36": ["ST32-ST36"],
    "ST33": ["ST33-ST35"],
    "ST35": ["ST33-ST35"],
}

SERIES_BY_TYPE = {
    "booster": "Booster Pack",
    "extra_booster": "Extra Booster",
    "premium_booster": "Premium Booster",
    "starter_deck": "Starter Deck",
    "starter_deck_ex": "Starter Deck EX",
    "ultra_deck": "Ultra Deck",
    "promo": "Promotion Cards",
    "box_set": "Box Set",
}

NUMBERED_SET_TYPES = frozenset({
    "booster", "extra_booster", "premium_booster", "starter_deck", "starter_deck_ex", "ultra_deck",
})
MAINLINE_BOOSTER_TYPES = frozenset({"booster", "extra_booster", "premium_booster"})

PARALLEL_TREATMENTS = frozenset({"parallel", "alternate_art", "manga", "sp", "wanted_poster", "gold", "serial"})
FULL_ART_TREATMENTS = frozenset({"full_art", "parallel", "alternate_art", "manga", "sp", "wanted_poster"})
ARTWORK_TWIN_TREATMENTS = frozenset({"parallel", "alternate_art", "manga", "sp", "full_art", "wanted_poster", "gold", "serial"})

_PARALLEL_RE = re.compile(r"_p\d+$")
_REPRINT_RE = re.compile(r"_r\d+$")

SET_STAMPS: dict[str, str] = {
    "ST01-PRE": "Super Pre-Release",
    "ST02-PRE": "Super Pre-Release",
    "ST03-PRE": "Super Pre-Release",
    "ST04-PRE": "Super Pre-Release",
    "OP05-ANN": "1st Anniversary",
    "OP09-ANN": "2nd Anniversary",
    "OP13-ANN": "3rd Anniversary",
}


def _series_label(s: dict) -> str:
    sid = s["id"]
    if sid.endswith("-PRE"):
        return "Super Pre-Release" if sid.startswith("ST") else "Pre-Release"
    if sid.endswith("-RE"):
        return "Release Event"
    if sid.endswith("-ANN"):
        return "Anniversary Tournament"
    if sid == "OP-RP":
        return "Revision Pack"
    if sid == "OP-DD":
        return "Demo Deck"
    return SERIES_BY_TYPE.get(s["type"], s["type"])


def _series_id_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    vals = parse_qs(parsed.query).get("series")
    if vals and re.fullmatch(r"[0-9]{6}", vals[0]):
        return vals[0]
    return None


def _printed_size(s: dict, files: dict[str, dict]) -> int | None:
    """Official base set card count for numbered product sets, or None for open-ended promo/event sets."""
    sid = s["id"]
    if s["type"] not in NUMBERED_SET_TYPES or sid in ("P", "OTHER", "OP-DD", "LT01", "SD01", "FAMILY"):
        return None
    if sid.startswith("CN-"):
        return None
    if sid in files:
        own = [c["number"] for c in files[sid]["cards"] if c["number"] != "DON"]
        return len(own) if own else None
    # Combined regional sets (e.g. OP14-EB04, ST31-ST34): count distinct cards whose prefix is one of the parts
    # and that have a printing in this combined set.
    parts = set(sid.split("-"))
    if len(parts) > 1 and all(part in files for part in parts):
        found = {
            c["number"]
            for part in parts
            for c in files[part]["cards"]
            if c["number"] != "DON" and any(p["set"] == sid for p in c["printings"])
        }
        return len(found) if found else None
    return None


def enrich_sets(sets: list[dict], files: dict[str, dict] | None = None) -> dict[str, int]:
    """Update sets in place with starter_deck_ex, series, counterparts, printedSize, and per-release bandaiSeriesId."""
    known_ids = {s["id"] for s in sets}
    counts: collections.Counter[str] = collections.Counter()
    for s in sets:
        if s["id"] in STARTER_DECK_EX and s["type"] != "starter_deck_ex":
            s["type"] = "starter_deck_ex"
            counts["starter_deck_ex"] += 1
        label = _series_label(s)
        if s.get("series") != label:
            s["series"] = label
            counts["series"] += 1
        wanted = [c for c in COUNTERPARTS.get(s["id"], []) if c in known_ids]
        if wanted:
            if s.get("counterparts") != wanted:
                s["counterparts"] = wanted
                counts["counterparts"] += 1
        elif "counterparts" in s:
            del s["counterparts"]
        if files is not None:
            psize = _printed_size(s, files)
            if psize is not None and s.get("printedSize") != psize:
                s["printedSize"] = psize
                counts["printed_size"] += 1
        for r in s["releases"]:
            if "bandaiSeriesId" not in r:
                sid = _series_id_from_url(r.get("source", ""))
                if sid:
                    r["bandaiSeriesId"] = sid
                    counts["release_series_id"] += 1
    return dict(counts)


def _derive_stamp(p: dict) -> str | None:
    """Derive a clean event/anniversary/tournament stamp label when the printing carries a physical stamp."""
    sid = p["set"]
    if sid in SET_STAMPS:
        return SET_STAMPS[sid]
    if sid.endswith("-PRE"):
        return "Pre-Release"
    if sid.endswith("-RE"):
        return "Release Event"

    promos = {pt["type"] for pt in (p.get("promoTypes") or [])}
    tcg_name = (p.get("tcgplayer") or {}).get("name", "")
    low_name = tcg_name.lower()

    if "judgegift" in promos:
        return "Judge"
    if "prerelease" in promos:
        return "Pre-Release"
    if "release" in promos:
        return "Release Event"
    if "treasure_cup" in promos:
        return "Treasure Cup"
    if "championship" in promos:
        return "Championship"
    if "anniversary" in promos:
        for ordinal in ("1st", "2nd", "3rd", "4th"):
            if f"{ordinal} anniversary" in low_name:
                return f"{ordinal} Anniversary"
        return "Anniversary"
    if "placement" in promos:
        if "finalist" in low_name:
            return "Finalist"
        if "winner" in low_name:
            return "Winner"
        return "Placement"
    if "stamped" in promos:
        return "Stamped"
    return None


def _is_jolly_roger_only(p: dict) -> bool:
    """PRB01 Jolly Roger Foils carry no parallel star (verified on all 93 Bandai scans; see import_tcgplayer.py)."""
    promos = {pt["type"] for pt in (p.get("promoTypes") or [])}
    treats = set(p.get("treatments") or [])
    return "jolly_roger_foil" in promos and not (treats & PARALLEL_TREATMENTS)


def _is_reprint(p: dict, number: str, by_set: dict[str, dict]) -> bool:
    if number == "DON":
        return False
    bid = opjson.strip_lang_suffix(p["id"], opjson.language(p))
    if _REPRINT_RE.search(bid):
        return True
    if "reprint" in (p.get("treatments") or []):
        return True
    if "artOf" in p:
        return True
    prefix = number.split("-", 1)[0]
    sid = p["set"]
    if sid == prefix:
        return False
    # Combined regional home sets (OP14-EB04, OP15-EB04, ST31-ST34, etc.) are the debut release in that region.
    if prefix in sid.split("-"):
        return False
    # Stamp sets whose parent is the card's home set are stamped promos/reprints of that set.
    return True


PARALLEL_SUFFIX_RARITIES = frozenset({"R", "L", "SR", "SEC", "SP", "TR"})


def _is_suffix_parallel(p: dict, by_set: dict[str, dict]) -> bool:
    """True for Bandai _pN parallels in mainline boosters (excluding nonfoil C/UC art variants like OP17 Pandaman Art)."""
    if p["source"] != "bandai" or _is_jolly_roger_only(p):
        return False
    bid = opjson.strip_lang_suffix(p["id"], opjson.language(p))
    if not _PARALLEL_RE.search(bid):
        return False
    if by_set.get(p["set"], {}).get("type") not in MAINLINE_BOOSTER_TYPES:
        return False
    if p.get("finishes") == ["nonfoil"]:
        return False
    return p.get("rarity") in PARALLEL_SUFFIX_RARITIES


def _derive_frame_flags(p: dict, number: str, by_set: dict[str, dict]) -> dict[str, object]:
    """Compute structured visual frame flags (`hasParallelStar`, `stamp`, `isFullArt`, `isReprint`) for one printing."""
    treats = set(p.get("treatments") or [])
    rarity = p.get("rarity")
    jolly_only = _is_jolly_roger_only(p)
    suffix_parallel = _is_suffix_parallel(p, by_set)

    flags: dict[str, object] = {}
    if not jolly_only and (
        rarity == "SP"
        or bool(treats & PARALLEL_TREATMENTS)
        or suffix_parallel
    ):
        flags["hasParallelStar"] = True

    stamp = _derive_stamp(p)
    if stamp:
        flags["stamp"] = stamp

    if not jolly_only and (
        rarity == "SP"
        or bool(treats & FULL_ART_TREATMENTS)
        or suffix_parallel
    ):
        flags["isFullArt"] = True

    if _is_reprint(p, number, by_set):
        flags["isReprint"] = True

    return flags


def enrich_cards_and_printings(
    sets: list[dict],
    files: dict[str, dict],
    overrides: dict[str, dict] | None = None,
) -> dict[str, int]:
    """Enrich printings in place. Returns counts of fields populated/fixed."""
    counts: collections.Counter[str] = collections.Counter()
    by_set = {s["id"]: s for s in sets}
    if overrides is None:
        overrides = decisions.load_print_overrides()

    all_printings: dict[str, dict] = {}
    card_of_printing: dict[str, dict] = {}

    # 1. Normalize printing rarity & index every printing.
    for body in files.values():
        for card in body["cards"]:
            number = card["number"]
            for p in card["printings"]:
                old_r = p.get("rarity")
                new_r = rarities.normalise(old_r)
                if new_r is None and number == "DON":
                    new_r = "DON!!"
                if new_r is not None and new_r != old_r:
                    p["rarity"] = new_r
                    counts["rarity_normalised"] += 1
                all_printings[p["id"]] = p
                card_of_printing[p["id"]] = card

    # 2. Apply curated overrides (before propagation so overrides flow to twins).
    counts["overrides"] = decisions.apply_print_overrides(files, overrides)

    # 3. Cross-link propagation (twinOf and artOf) + Bandai metadata classification.
    # Run in two passes so artOf -> en -> non-en twinOf chains resolve cleanly.
    for _pass in range(2):
        for pid, p in all_printings.items():
            card = card_of_printing[pid]
            twin_id = p.get("twinOf")
            twin = all_printings.get(twin_id) if twin_id else None
            art_id = p.get("artOf")
            art = all_printings.get(art_id) if art_id else None

            # Block propagation: artOf, then twinOf, then stamp-set parent block (never on DON!!).
            if not p.get("block") and card["number"] != "DON":
                if art and art.get("block"):
                    p["block"] = art["block"]
                    counts["block_from_art"] += 1
                elif twin and twin.get("block"):
                    p["block"] = twin["block"]
                    counts["block_from_twin"] += 1
                else:
                    s = by_set.get(p["set"])
                    parent = by_set.get(s["parent"]) if s and s.get("parent") else None
                    if parent and parent.get("block"):
                        p["block"] = parent["block"]
                        counts["block_from_parent"] += 1

            # Artist propagation: twinOf, then artOf.
            if not p.get("artist"):
                if twin and twin.get("artist"):
                    p["artist"] = twin["artist"]
                    counts["artist_from_twin"] += 1
                elif art and art.get("artist"):
                    p["artist"] = art["artist"]
                    counts["artist_from_art"] += 1

            # Treatments & foil-pattern promoTypes propagation across twinOf.
            if twin:
                twin_art_treats = [t for t in (twin.get("treatments") or []) if t in ARTWORK_TWIN_TREATMENTS]
                if twin_art_treats:
                    cur = list(p.get("treatments") or [])
                    added_t = [t for t in twin_art_treats if t not in cur]
                    if added_t:
                        p["treatments"] = sorted(set(cur) | set(added_t))
                        counts["treatments_from_twin"] += 1
                foil_promos = [x for x in (twin.get("promoTypes") or []) if x.get("category") == "foil-pattern"]
                if foil_promos:
                    existing = {(x["type"], x["category"]) for x in (p.get("promoTypes") or [])}
                    added_p = [(x["type"], x["category"]) for x in foil_promos if (x["type"], x["category"]) not in existing]
                    if added_p:
                        merged = existing | set(added_p)
                        p["promoTypes"] = [{"type": t, "category": c} for t, c in sorted(merged)]
                        counts["foil_pattern_from_twin"] += 1
                if twin.get("finishes") and not p.get("finishes"):
                    p["finishes"] = list(twin["finishes"])
                    counts["finishes_from_twin"] += 1

    # 4. Classify non-EN-only parallels/SPs directly from Bandai metadata and stamp visual frame flags.
    for pid, p in all_printings.items():
        card = card_of_printing[pid]
        number = card["number"]
        treats = set(p.get("treatments") or [])

        if p.get("rarity") == "SP" and "sp" not in treats:
            treats.add("sp")
            p["treatments"] = sorted(treats)
            counts["sp_treatment_classified"] += 1
        if _is_suffix_parallel(p, by_set) and not (treats & PARALLEL_TREATMENTS):
            treats.add("parallel")
            p["treatments"] = sorted(treats)
            counts["parallel_treatment_classified"] += 1

        flags = _derive_frame_flags(p, number, by_set)
        for fk in ("hasParallelStar", "stamp", "isFullArt", "isReprint"):
            want = flags.get(fk)
            if want is None:
                if fk in p:
                    del p[fk]
            elif p.get(fk) != want:
                p[fk] = want
                counts[f"flag_{fk}"] += 1

    # 5. Re-apply overrides last so curated overrides always win on visual frame flags too.
    decisions.apply_print_overrides(files, overrides)

    return dict(counts)


def main() -> None:
    sets = opjson.load_sets()
    files = opjson.load_cards()
    set_counts = enrich_sets(sets, files)
    card_counts = enrich_cards_and_printings(sets, files)
    opjson.write_atomic(opjson.SETS, json.dumps(sets, indent=2, ensure_ascii=False) + "\n")
    for stem, body in files.items():
        opjson.write_atomic(opjson.CARDS / f"{stem}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    print("sets enriched:", set_counts)
    print("cards & printings enriched:", card_counts)


if __name__ == "__main__":
    main()
