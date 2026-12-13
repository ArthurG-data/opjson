"""Enrich data/sealed/<set>.json with official Bandai product contents, accessories (`contents.other`),
verified container counts, and `contentsStatus: "complete"` where every item and count is established.

    uv run python tools/enrich_sealed.py

Idempotent: safe to run after import_sealed.py and import_sealed_ja.py. Never alters product IDs or UUIDs.
"""
from __future__ import annotations

import collections
import json
import re
from pathlib import Path

import opjson

ROOT = Path(__file__).resolve().parents[1]
SEALED = ROOT / "data" / "sealed"

# Official Bandai EN product URLs for major product lines.
_DP_URLS = {
    1: "https://en.onepiece-cardgame.com/products/other/dp01.php",
    2: "https://en.onepiece-cardgame.com/products/other/dp02.php",
    3: "https://en.onepiece-cardgame.com/products/other/dp03.php",
    4: "https://en.onepiece-cardgame.com/products/other/dp04.php",
    5: "https://en.onepiece-cardgame.com/products/other/dp05.php",
    6: "https://en.onepiece-cardgame.com/products/other/dp06.php",
    7: "https://en.onepiece-cardgame.com/products/other/dp07.php",
    8: "https://en.onepiece-cardgame.com/products/other/dp08.php",
    9: "https://en.onepiece-cardgame.com/products/other/dp09.php",
    10: "https://en.onepiece-cardgame.com/products/other/dp10.php",
    11: "https://en.onepiece-cardgame.com/products/dp11.html",
    12: "https://en.onepiece-cardgame.com/products/dp12.html",
    13: "https://en.onepiece-cardgame.com/products/dp13.html",
}

# Illustration Box booster pack allocations from official Bandai EN product pages.
_IB_SPECS: dict[str, dict] = {
    "one-piece-card-game-illustration-box-vol-1": {
        "packs": [("OP06", 2), ("OP08", 2)],
        "card_set": None,
        "source": "https://en.onepiece-cardgame.com/products/other/ib01.php",
    },
    "one-piece-card-game-illustration-box-vol-2": {
        "packs": [("OP06", 2), ("OP08", 2)],
        "card_set": None,
        "source": "https://en.onepiece-cardgame.com/products/other/ib02.php",
    },
    "one-piece-card-game-illustration-box-vol-3": {
        "packs": [("OP12", 2), ("OP11", 1), ("OP08", 1)],
        "card_set": None,
        "source": "https://en.onepiece-cardgame.com/products/other/ib03.php",
    },
    "one-piece-card-game-illustration-box-vol-4": {
        "packs": [("OP12", 2), ("OP11", 1), ("OP08", 1)],
        "card_set": None,
        "source": "https://en.onepiece-cardgame.com/products/other/ib04.php",
    },
    "one-piece-card-game-illustration-box-vol-5": {
        "packs": [("PRB02", 2), ("OP13", 2)],
        "card_set": "Illustration Box Vol.5",
        "source": "https://en.onepiece-cardgame.com/products/other/ib05.php",
    },
    "one-piece-card-game-illustration-box-vol-6": {
        "packs": [("PRB02", 2), ("OP13", 2)],
        "card_set": "Illustration Box Vol.6",
        "source": "https://en.onepiece-cardgame.com/products/other/ib06.php",
    },
    "one-piece-card-game-illustration-box-vol-7": {
        "packs": [("OP15-EB04", 2), ("OP16", 2)],
        "card_set": "Illustration Box Vol.7",
        "source": "https://en.onepiece-cardgame.com/products/ib07.html",
    },
    "one-piece-card-game-illustration-box-vol-8": {
        "packs": [("OP15-EB04", 2), ("OP16", 2)],
        "card_set": "Illustration Box Vol.8",
        "source": "https://en.onepiece-cardgame.com/products/ib08.html",
    },
    "one-piece-card-game-illustration-box-vol-9": {
        "packs": [],
        "card_set": "Illustration Box Vol.9",
        "source": None,
    },
    "one-piece-card-game-illustration-box-vol-10": {
        "packs": [],
        "card_set": "Illustration Box Vol.10",
        "source": None,
    },
    "one-piece-card-game-illustration-box-ex": {
        "packs": [("OP08", 2), ("OP09", 2)],
        "card_set": None,
        "source": "https://en.onepiece-cardgame.com/products/other/ib_ex01.php",
    },
}

# Curated Premium Card Collections & Collector Sets verified against official Bandai EN pages + cardSet printings.
_COLLECTION_SPECS: dict[str, dict] = {
    "premium-card-collection-25th-edition": {
        "card_set": "Premium Card Collection -25th Edition-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection25th.php",
    },
    "premium-card-collection-one-piece-film-red-edition": {
        "card_set": "Premium Card Collection -FILM RED Edition-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_filmred.php",
    },
    "premium-card-collection-best-selection-vol-1": {
        "card_set": "Premium Card Collection -Best Selection-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_best.php",
    },
    "premium-card-collection-best-selection-vol-3": {
        "card_set": "Premium Card Collection -Best Selection Vol.3-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_best3.php",
    },
    "premium-card-collection-best-selection-vol-4": {
        "card_set": "Premium Card Collection -Best Selection Vol.4-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_best4.php",
    },
    "premium-card-collection-best-selection-vol-5": {
        "card_set": "Premium Card Collection -Best Selection Vol.5-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_best5.php",
    },
    "premium-card-collection-best-selection-vol-6": {
        "card_set": "Premium Card Collection -Best Selection Vol.6-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/card_collection_007.html",
    },
    "premium-card-collection-bandai-card-games-fest-23-24-edition": {
        "card_set": "Premium Card Collection -BANDAI CARD GAMES Fest. 23-24 Edition-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_bcgf23-24.php",
    },
    "premium-card-collection-live-action-edition": {
        "card_set": "Premium Card Collection -Live Action Edition-",
        "other": [{"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_liveaction.php",
    },
    "premium-card-collection-flame-flame-fruit-coliseum-edition": {
        "card_set": "Premium Card Collection - Flame-Flame Fruit Coliseum Edition",
        "other": [],
        "source": "https://en.onepiece-cardgame.com/products/collection_flame.html",
    },
    "gift-collection-one-piece-heroines-set": {
        "packs": [("EB05", 2)],
        "card_set": "Gift Collection -ONE PIECE Heroines- [GC-2026]",
        "other": [{"name": "Card Sleeves", "count": 70, "notes": "1 design"}],
        "source": "https://en.onepiece-cardgame.com/products/gift_collection.html",
    },
    "devil-fruits-collection-vol-1": {
        "packs": [("OP03", 1), ("OP04", 2)],
        "other": [
            {"name": "DON!! Card", "count": 1, "notes": "1 of 2 designs"},
            {"name": "Card Sleeves", "count": 10, "notes": "1 of 2 designs"},
            {"name": "Devil Fruit Case", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/df01.php",
    },
    "devil-fruits-collection-vol-2": {
        "packs": [("OP08", 3)],
        "other": [
            {"name": "DON!! Card", "count": 1, "notes": "1 of 2 designs"},
            {"name": "Card Sleeves", "count": 10, "notes": "1 of 2 designs"},
            {"name": "Devil Fruit Case", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/df02.php",
    },
    "devil-fruits-collection-vol-3": {
        "packs": [("OP12", 3)],
        "other": [
            {"name": "DON!! Card", "count": 1, "notes": "1 of 2 designs"},
            {"name": "Card Sleeves", "count": 10, "notes": "1 of 2 designs"},
            {"name": "Devil Fruit Case", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/df03.php",
    },
    "devil-fruits-collection-vol-3-retail-box-version": {
        "packs": [("OP12", 3)],
        "other": [
            {"name": "DON!! Card", "count": 1, "notes": "1 of 2 designs"},
            {"name": "Card Sleeves", "count": 10, "notes": "1 of 2 designs"},
            {"name": "Devil Fruit Case", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/df03.php",
    },
    "treasure-booster-set": {
        "other": [
            {"name": "Booster Pack", "count": 4, "notes": "randomly inserted from OP01-OP05"},
            {"name": "Promotion Card", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/boosters/treasure-boosters-set.php",
    },
    "one-piece-card-game-english-version-1st-anniversary-set-sealed-promotional-bundle": {
        "card_set": "English Version 1st Anniversary Set",
        "other": [
            {"name": "Storage Box", "count": 1},
            {"name": "Playmat", "count": 1},
            {"name": "Card Sleeves", "count": 100},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/1st_anniversary_set.php",
    },
    "one-piece-english-version-2nd-anniversary-set-sealed-promotional-bundle": {
        "other": [
            {"name": "Leader Card", "count": 4},
            {"name": "Character Card", "count": 4},
            {"name": "DON!! Card", "count": 10},
            {"name": "Playmat", "count": 1},
            {"name": "Storage Box", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/2nd_anniversary_set.php",
    },
    "one-piece-english-version-3rd-anniversary-set-sealed-promotional-bundle": {
        "other": [
            {"name": "Leader Card", "count": 3},
            {"name": "Character Card", "count": 4},
            {"name": "DON!! Card", "count": 10},
            {"name": "Leather Card Case", "count": 1},
            {"name": "Storage Box", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/3rd_anniversary_set.php",
    },
    "one-piece-card-game-japanese-1st-anniversary-set-sealed-promotional-bundle": {
        "card_set": "Japanese 1st Anniversary Set",
        "other": [
            {"name": "Storage Box", "count": 1},
            {"name": "Playmat (Holo)", "count": 1},
            {"name": "Card Sleeves", "count": 200, "notes": "2 sets of 100"},
            {"name": "Card Case", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/goods_set_1st_anniversary.php",
    },
    "one-piece-japanese-version-2nd-anniversary-set-sealed-promotional-bundle": {
        "card_set": "Japanese 2nd Anniversary Set",
        "other": [
            {"name": "Storage Box", "count": 1},
            {"name": "Playmat", "count": 1},
            {"name": "Card Case", "count": 1},
            {"name": "Playmat Case", "count": 1},
            {"name": "Dice", "count": 4},
            {"name": "Card Sleeves", "count": 70},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/goods_set_2nd_anniversary.php",
    },
    "one-piece-japanese-version-3rd-anniversary-set-sealed-promotional-bundle": {
        "card_set": "Japanese 3rd ANNIVERSARY SET",
        "other": [
            {"name": "DON!! Card", "count": 10},
            {"name": "Card Sleeves", "count": 70},
            {"name": "Leather Card Case", "count": 1},
            {"name": "Leather Storage Box", "count": 1},
            {"name": "Power Counter", "count": 6},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/anniversaryset3rd.php",
    },
    "seven-warlords-of-the-sea-binder-set-bundle": {
        "card_set": "Seven Warlords of the Sea Binder Set",
        "other": [{"name": "9-Pocket Binder", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/9pocket_binder002.php",
    },
    "one-piece-heroines-special-set-sealed-promotional-bundle": {
        "other": [
            {"name": "Promotion Card", "count": 1},
            {"name": "DON!! Card", "count": 10, "notes": "1 design (normal or alt-art)"},
            {"name": "Card Sleeves", "count": 70, "notes": "1 design"},
            {"name": "Playmat", "count": 1},
            {"name": "Storage Box", "count": 1},
        ],
        "source": "https://en.onepiece-cardgame.com/products/heroines_special.html",
    },
    "official-9-pocket-binder-vol-1-sealed-promotional-bundle": {
        "other": [
            {"name": "9-Pocket Binder", "count": 1},
            {"name": "9-Pocket Pages", "count": 10},
            {"name": "DON!! Card", "count": 10},
        ],
        "source": "https://en.onepiece-cardgame.com/products/9poket_binder001.html",
    },
    "premium-card-collection-6-assort-vol-1": {
        "other": [{"name": "Card", "count": 6}, {"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_6assort.php",
    },
    "premium-card-collection-best-selection-vol-2": {
        "other": [{"name": "Card", "count": 12}, {"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_bestselection_vol2.php",
    },
    "premium-card-collection-leader-collection": {
        "other": [{"name": "Card", "count": 6}, {"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_leader.php",
    },
    "premium-card-collection-live-action-edition-vol-2-baroque-works": {
        "other": [{"name": "Card", "count": 7}, {"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/collection_drama002.html",
    },
    "premium-card-collection-live-action-edition-vol-2-straw-hat-crew": {
        "other": [{"name": "Card", "count": 7}, {"name": "Card Booklet", "count": 1}],
        "source": "https://en.onepiece-cardgame.com/products/collection_drama003.html",
    },
    "premium-card-collection-uta": {
        "other": [
            {"name": "Card", "count": 6},
            {"name": "Card Case", "count": 1},
            {"name": "Card Sleeves", "count": 70},
        ],
        "source": "https://en.onepiece-cardgame.com/products/other/cardcollection_uta.php",
    },
}

# Multi-deck and multi-tin bundle displays ([Set of N]).
_DECK_BUNDLES: dict[str, list[str]] = {
    "starter-decks-1-4-set-of-4": [
        "starter-deck-1-straw-hat-crew",
        "starter-deck-2-worst-generation",
        "starter-deck-3-the-seven-warlords-of-the-sea",
        "starter-deck-4-animal-kingdom-pirates",
    ],
    "super-pre-release-starter-decks-1-4-set-of-4": [
        "super-pre-release-starter-deck-1-straw-hat-crew",
        "super-pre-release-starter-deck-2-worst-generation",
        "super-pre-release-starter-deck-3-the-seven-warlords-of-the-sea",
        "super-pre-release-starter-deck-4-animal-kingdom-pirates",
    ],
    "starter-decks-15-20-set-of-6": [
        "starter-deck-15-red-edward-newgate",
        "starter-deck-16-green-uta",
        "starter-deck-17-blue-donquixote-doflamingo",
        "starter-deck-18-purple-monkey-d-luffy",
        "starter-deck-19-black-smoker",
        "starter-deck-20-yellow-charlotte-katakuri",
    ],
    "starter-decks-23-28-set-of-6": [
        "starter-deck-23-red-shanks",
        "starter-deck-24-green-jewelry-bonney",
        "starter-deck-25-blue-buggy",
        "starter-deck-26-purple-black-monkey-d-luffy",
        "starter-deck-27-black-marshall-d-teach",
        "starter-deck-28-green-yellow-yamato",
    ],
    "starter-decks-31-36-set-of-6": [
        "starter-deck-31-red-monkey-d-luffy",
        "starter-deck-32-green-roronoa-zoro",
        "starter-deck-33-blue-kuzan",
        "starter-deck-34-purple-charlotte-katakuri",
        "starter-deck-35-red-black-sabo",
        "starter-deck-36-yellow-eustass-captain-kid",
    ],
    "one-piece-tin-pack-set-vol-1-set-of-2": [
        "one-piece-tin-pack-set-vol-1-gol-d-roger",
        "one-piece-tin-pack-set-vol-1-monkey-d-luffy",
    ],
    "one-piece-tin-pack-set-vol-2-set-of-3": [
        "one-piece-tin-pack-set-vol-2-monkey-d-luffy",
        "one-piece-tin-pack-set-vol-2-portgas-d-ace",
        "one-piece-tin-pack-set-vol-2-sabo",
    ],
}

# Explicit box/case/bundle links where wave/title phrasing prevented automatic name-matching in import_sealed.py.
_EXPLICIT_CONTAINER_LINKS: dict[str, tuple[str, int]] = {
    "romance-dawn-booster-box-wave-1-blue": ("romance-dawn-booster-pack", 24),
    "romance-dawn-booster-box-wave-2-white": ("romance-dawn-booster-pack", 24),
    "romance-dawn-booster-box-case-wave-1-blue": ("romance-dawn-booster-box-wave-1-blue", 12),
    "romance-dawn-booster-box-case-wave-2-white": ("romance-dawn-booster-box-wave-2-white", 12),
    "extra-booster-anime-25th-collection-box-case": ("extra-booster-anime-25th-collection-box", 12),
    "extra-booster-one-piece-heroines-edition-box-case": ("extra-booster-one-piece-heroines-edition-box", 12),
    "the-world-s-strongest-warriors-sleeved-booster-pack-art-bundle-set-of-4": ("the-world-s-strongest-warriors-sleeved-booster-pack", 4),
    "the-dominance-of-god-sleeved-booster-pack-art-bundle-set-of-4": ("the-dominance-of-god-sleeved-booster-pack", 4),
}


def _add_source(product: dict, url: str | None) -> None:
    if url and url not in product["sources"]:
        product["sources"].append(url)


def _deck_accessories(set_id: str, lang: str, en_pack_by_set: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """Return (other_items, sealed_items) for a Starter Deck / Starter Deck EX / Ultra Deck."""
    if set_id.endswith("-PRE"):
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Rule Index Card", "count": 3},
        ], []
    if set_id == "LT01":
        return [
            {"name": "DON!! Card", "count": 30, "notes": "10 per deck across 3 decks"},
            {"name": "Deck Case", "count": 3},
            {"name": "Extra Card Pack", "count": 3, "notes": "5 cards per pack, 3 types"},
            {"name": "2-Player Playsheet", "count": 1},
            {"name": "Guide Book", "count": 3},
        ], []
    if set_id == "SD01":
        sealed = [{"product": en_pack_by_set["OP17"], "count": 1}] if "OP17" in en_pack_by_set else []
        return [
            {"name": "DON!! Card", "count": 20, "notes": "10 per deck across 2 decks"},
            {"name": "Deck Case", "count": 2},
            {"name": "2-Player Playsheet", "count": 1},
            {"name": "Guide Book", "count": 2},
        ], sealed
    if set_id == "ST05":
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Rule Index Card", "count": 3},
        ], []
    if set_id == "ST10":
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Playsheet", "count": 1},
            {"name": "Card Case", "count": 1},
        ], []
    if set_id == "ST13":
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Playsheet", "count": 1},
            {"name": "Card Case", "count": 1},
            {"name": "Bonus Pack", "count": 1, "notes": "3 alternate-art cards from 16 types"},
        ], []
    if set_id == "ST21":
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Playsheet", "count": 1},
            {"name": "Card Sleeves", "count": 70, "notes": "1 design"},
            {"name": "Bonus Pack", "count": 1, "notes": "3 cards from 15 types"},
        ], []
    if set_id in ("ST22", "ST29"):
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Playsheet", "count": 1},
            {"name": "Bonus Pack", "count": 1, "notes": "3 cards from 14 types"},
        ], []
    if set_id == "ST30":
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Playsheet", "count": 1},
            {"name": "Bonus Pack", "count": 1, "notes": "3 cards from 17 types"},
        ], []
    if set_id in ("ST37", "ST38"):
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Playsheet", "count": 1},
            {"name": "Bonus Pack", "count": 1, "notes": "3 cards"},
        ], []
    sealed: list[dict] = []
    if lang == "en":
        if set_id in ("ST15", "ST16", "ST17", "ST18", "ST19", "ST20") and "PRB01" in en_pack_by_set:
            sealed = [{"product": en_pack_by_set["PRB01"], "count": 1}]
        elif set_id in ("ST23", "ST24", "ST25", "ST26", "ST27", "ST28") and "OP11" in en_pack_by_set:
            sealed = [{"product": en_pack_by_set["OP11"], "count": 1}]
        elif set_id in ("ST31", "ST32", "ST33", "ST34", "ST35", "ST36") and "OP16" in en_pack_by_set:
            sealed = [{"product": en_pack_by_set["OP16"], "count": 1}]
    if set_id.startswith("ST"):
        return [
            {"name": "DON!! Card", "count": 10},
            {"name": "Playsheet", "count": 1},
        ], sealed
    return [], []


def enrich(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict]) -> dict[str, int]:
    """Enrich all sealed products in place. Returns summary counters."""
    stats = collections.Counter()
    all_products = {p["id"]: p for body in sealed.values() for p in body["products"]}

    # Index EN unsleeved booster pack per set, and box promotion pack per set.
    en_pack_by_set: dict[str, str] = {}
    box_promo_by_set: dict[str, str] = {}
    for p in all_products.values():
        if opjson.language(p) == "en" and p["category"] == "booster_pack":
            en_pack_by_set.setdefault(p["set"], p["id"])
        if opjson.language(p) == "en" and p["category"] == "promo_pack" and "box-promotion-pack" in p["id"]:
            box_promo_by_set.setdefault(p["set"], p["id"])

    # Index English printings by cardSet and by set, and Japanese base printings by set.
    en_by_card_set: dict[str, list[str]] = collections.defaultdict(list)
    en_by_set: dict[str, list[str]] = collections.defaultdict(list)
    ja_base_by_set: dict[str, list[str]] = collections.defaultdict(list)
    for body in files.values():
        for card in body["cards"]:
            for pr in card["printings"]:
                lang = opjson.language(pr)
                if lang == "en":
                    en_by_set[pr["set"]].append(pr["id"])
                    if pr.get("cardSet"):
                        en_by_card_set[pr["cardSet"]].append(pr["id"])
                elif lang == "ja" and pr["source"] == "bandai":
                    base = opjson.strip_lang_suffix(pr["id"], "ja")
                    if "_p" not in base:
                        ja_base_by_set[pr["set"]].append(pr["id"])

    # 1. Booster packs & sleeved booster packs: exact cards-per-pack count -> complete.
    for p in all_products.values():
        if p["category"] not in ("booster_pack", "sleeved_booster_pack"):
            continue
        pool = p["contents"].get("pool")
        if not pool or len(pool) != 1:
            continue
        sid = pool[0]["set"]
        lang = opjson.language(p)
        if sid.startswith("PRB"):
            count = 10
        elif lang == "ja":
            count = 6
        else:
            count = 12
        pool[0]["count"] = count
        p["contentsStatus"] = "complete"
        stats["booster_pack_complete"] += 1

    # 2. Explicit wave / title container fixes (OP01 Wave 1/2 boxes & cases, EB02/EB03 cases).
    for pid, (child_id, count) in _EXPLICIT_CONTAINER_LINKS.items():
        p = all_products.get(pid)
        if p and child_id in all_products:
            sealed_items = [{"product": child_id, "count": count}]
            if p["category"] == "booster_box" and p["set"] in box_promo_by_set:
                sealed_items.append({"product": box_promo_by_set[p["set"]], "count": 1})
            p["contents"]["sealed"] = sealed_items
            p["contentsStatus"] = "complete"
            stats["explicit_container_complete"] += 1

    # 3. Standard booster boxes (24 packs OP/EB, 20 packs PRB; + box promo pack if present).
    for p in all_products.values():
        if p["category"] != "booster_box" or p["id"] in _EXPLICIT_CONTAINER_LINKS:
            continue
        items = p["contents"].get("sealed")
        if items and len(items) == 1:
            items[0]["count"] = 20 if p["set"].startswith("PRB") else 24
            if p["set"] in box_promo_by_set:
                promo_id = box_promo_by_set[p["set"]]
                if not any(x["product"] == promo_id for x in items):
                    items.append({"product": promo_id, "count": 1})
            p["contentsStatus"] = "complete"
            stats["booster_box_complete"] += 1

    # 4. Booster box cases (12 boxes OP/EB, 10 boxes PRB).
    for p in all_products.values():
        if p["category"] != "case" or p["id"] in _EXPLICIT_CONTAINER_LINKS:
            continue
        items = p["contents"].get("sealed")
        if items and len(items) == 1:
            child = all_products.get(items[0]["product"])
            if child and child["category"] == "booster_box":
                items[0]["count"] = 10 if p["set"].startswith("PRB") else 12
                p["contentsStatus"] = "complete"
                stats["booster_case_complete"] += 1

    # 5. Double packs (2 booster packs + 1 DON!! card).
    for p in all_products.values():
        if p["category"] != "double_pack":
            continue
        pack_id = en_pack_by_set.get(p["set"])
        if not pack_id:
            continue
        p["contents"] = {
            "sealed": [{"product": pack_id, "count": 2}],
            "other": [{"name": "DON!! Card", "count": 1, "notes": "1 of 2 designs"}],
        }
        p["contentsStatus"] = "complete"
        m = re.search(r"(?:vol(?:ume)?\.?\s*)(\d+)", p["name"], re.I)
        if m:
            _add_source(p, _DP_URLS.get(int(m.group(1))))
        stats["double_pack_complete"] += 1

    # 6. Displays: starter deck displays (6), double pack displays (8), [Set of N] bundles.
    for pid, children in _DECK_BUNDLES.items():
        p = all_products.get(pid)
        if p and all(c in all_products for c in children):
            p["contents"] = {"sealed": [{"product": c, "count": 1} for c in children]}
            p["contentsStatus"] = "complete"
            stats["deck_bundle_complete"] += 1

    for p in all_products.values():
        if p["category"] != "display" or p["id"] in _DECK_BUNDLES:
            continue
        # Check "[Set of N]" sleeved pack bundles or identical product bundles.
        m_set = re.search(r"\[set of (\d+)\]", p["name"], re.I)
        if m_set and not p["contents"].get("sealed"):
            n = int(m_set.group(1))
            base_name = re.sub(r"\s*\[set of \d+\]", "", p["name"], flags=re.I).strip().casefold()
            child = next(
                (cand for cand in all_products.values()
                 if cand["set"] == p["set"] and cand["id"] != p["id"] and cand["name"].casefold() == base_name),
                None,
            )
            if child:
                p["contents"] = {"sealed": [{"product": child["id"], "count": n}]}
                p["contentsStatus"] = "complete"
                stats["set_of_n_complete"] += 1
                continue
        items = p["contents"].get("sealed")
        if items and len(items) == 1:
            child = all_products.get(items[0]["product"])
            if not child:
                continue
            if child["category"] in ("starter_deck", "ultra_deck") and child["set"].startswith("ST"):
                items[0]["count"] = 6
                p["contentsStatus"] = "complete"
                stats["deck_display_complete"] += 1
            elif child["category"] == "double_pack":
                items[0]["count"] = 8
                p["contentsStatus"] = "complete"
                stats["dp_display_complete"] += 1

    # 7. Illustration Boxes.
    for pid, spec in _IB_SPECS.items():
        p = all_products.get(pid)
        if not p:
            continue
        sealed_items = [
            {"product": en_pack_by_set[sid], "count": cnt}
            for sid, cnt in spec["packs"]
            if sid in en_pack_by_set
        ]
        card_ids = sorted(en_by_card_set.get(spec["card_set"], [])) if spec["card_set"] else []
        contents: dict = {}
        if sealed_items:
            contents["sealed"] = sealed_items
        if card_ids:
            contents["cards"] = [{"printing": cid, "count": 1} for cid in card_ids]
        elif sealed_items:
            contents["other"] = [{"name": "Promotion Card", "count": 2, "notes": "2 types"}]
        if contents:
            p["contents"] = contents
            p["contentsStatus"] = "complete" if sealed_items else "partial"
            _add_source(p, spec["source"])
            stats[f"illustration_box_{p['contentsStatus']}"] += 1

    # 8. Tins & Mini Case Sets (TS-01, TS-02, TS-03).
    for p in all_products.values():
        if p["category"] != "tin":
            continue
        if p["id"].startswith("one-piece-tin-pack-set-vol-1-") and "OP10" in en_pack_by_set:
            p["contents"] = {
                "sealed": [{"product": en_pack_by_set["OP10"], "count": 2}],
                "other": [
                    {"name": "DON!! Card", "count": 1, "notes": "1 of 2 designs"},
                    {"name": "Tin Case", "count": 1},
                ],
            }
            p["contentsStatus"] = "complete"
            _add_source(p, "https://en.onepiece-cardgame.com/products/other/ts01.php")
            stats["tin_complete"] += 1
        elif p["id"].startswith("one-piece-tin-pack-set-vol-2-") and "OP13" in en_pack_by_set:
            p["contents"] = {
                "sealed": [{"product": en_pack_by_set["OP13"], "count": 2}],
                "other": [
                    {"name": "Promotion Card", "count": 1},
                    {"name": "Tin Case", "count": 1},
                ],
            }
            p["contentsStatus"] = "complete"
            _add_source(p, "https://en.onepiece-cardgame.com/products/other/ts02.php")
            stats["tin_complete"] += 1
        elif p["id"].startswith("one-piece-mini-case-set-vol-3-") and "OP17" in en_pack_by_set:
            p["contents"] = {
                "sealed": [{"product": en_pack_by_set["OP17"], "count": 2}],
                "other": [
                    {"name": "Promotion Card", "count": 1},
                    {"name": "Mini Case", "count": 1},
                ],
            }
            p["contentsStatus"] = "complete"
            _add_source(p, "https://en.onepiece-cardgame.com/products/ts03.html")
            stats["tin_complete"] += 1

    # 9. Premium Card Collections, Gift Collections, Devil Fruits, Anniversary Sets, Binder Sets.
    for pid, spec in _COLLECTION_SPECS.items():
        p = all_products.get(pid)
        if not p:
            continue
        contents = {}
        if spec.get("packs"):
            sealed_items = [
                {"product": en_pack_by_set[sid], "count": cnt}
                for sid, cnt in spec["packs"]
                if sid in en_pack_by_set
            ]
            if sealed_items:
                contents["sealed"] = sealed_items
        if spec.get("card_set"):
            cids = sorted(en_by_card_set.get(spec["card_set"], []))
            if cids:
                contents["cards"] = [{"printing": cid, "count": 1} for cid in cids]
        if spec.get("other"):
            contents["other"] = [dict(x) for x in spec["other"]]
        if contents:
            p["contents"] = contents
            p["contentsStatus"] = "complete"
            _add_source(p, spec.get("source"))
            stats["collection_complete"] += 1

    # 10. Starter Decks, Starter Deck EX, Ultra Decks (EN & JA): accessories + bonus packs + missing deck cards.
    for p in all_products.values():
        if p["category"] not in ("starter_deck", "ultra_deck"):
            continue
        sid = p["set"]
        lang = opjson.language(p)
        # Fill missing deck cards on ST01-PRE..ST04-PRE and JA bonus-parallel decks (ST13, ST21, ST22, ST29, ST30).
        if not p["contents"].get("cards"):
            if lang == "en" and sid.endswith("-PRE") and en_by_set.get(sid):
                p["contents"]["cards"] = [{"printing": pid} for pid in sorted(en_by_set[sid])]
                p["contentsStatus"] = "partial"
                stats["deck_cards_filled"] += 1
            elif lang == "ja" and ja_base_by_set.get(sid):
                p["contents"]["cards"] = [{"printing": pid} for pid in sorted(ja_base_by_set[sid])]
                p["contentsStatus"] = "partial"
                stats["deck_cards_filled"] += 1
        other_items, sealed_items = _deck_accessories(sid, lang, en_pack_by_set)
        if other_items:
            p["contents"]["other"] = other_items
            if p["contentsStatus"] == "unknown":
                p["contentsStatus"] = "partial"
            stats["deck_accessories_added"] += 1
        if sealed_items:
            p["contents"]["sealed"] = sealed_items
            if p["contentsStatus"] == "unknown":
                p["contentsStatus"] = "partial"
            stats["deck_bonus_pack_linked"] += 1

    return dict(stats)


def main() -> None:
    sets = opjson.load_sets()
    files = opjson.load_cards()
    sealed = opjson.load_sealed()
    stats = enrich(sets, files, sealed)
    for stem, body in sorted(sealed.items()):
        opjson.write_atomic(SEALED / f"{stem}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    statuses = collections.Counter(p["contentsStatus"] for b in sealed.values() for p in b["products"])
    print("Sealed enrichment:", stats)
    print("contentsStatus totals:", dict(statuses))


if __name__ == "__main__":
    main()
