"""Unit tests for tools/enrich.py, tools/decisions.py, sets/blocks.json, and cardCount/rarityTier in flatten()."""
from __future__ import annotations

import copy

import decisions
import enrich
import opjson


def _sample_world():
    sets = [
        {"id": "OP01", "type": "booster", "block": "1",
         "releases": [{"language": "en", "name": "Romance Dawn", "source": "https://en.onepiece-cardgame.com/cardlist/?series=569101"},
                      {"language": "ja", "name": "ROMANCE DAWN", "source": "https://www.onepiece-cardgame.com/cardlist/?series=550101"}]},
        {"id": "OP14-EB04", "type": "booster", "block": "4",
         "releases": [{"language": "en", "name": "Azure Sea's Seven", "source": "https://en.onepiece-cardgame.com/cardlist/?series=569114"}]},
        {"id": "OP14", "type": "booster", "block": "4",
         "releases": [{"language": "ja", "name": "蒼海の七傑", "source": "https://www.onepiece-cardgame.com/cardlist/?series=550114"}]},
        {"id": "EB04", "type": "extra_booster", "block": "4",
         "releases": [{"language": "ja", "name": "EGGHEAD CRISIS", "source": "https://www.onepiece-cardgame.com/cardlist/?series=550204"}]},
        {"id": "ST21", "type": "starter_deck", "block": "3",
         "releases": [{"language": "en", "name": "GEAR5", "source": "https://en.onepiece-cardgame.com/cardlist/?series=569021"}]},
        {"id": "OP02-PRE", "type": "promo", "parent": "OP01",
         "releases": [{"language": "en", "name": "Pre-Release", "source": "https://example.com"}]},
    ]
    files = {
        "OP01": {"cards": [{
            "number": "OP01-001", "name": "Roronoa Zoro", "names": {"en": "Roronoa Zoro", "ja": "ロロノア・ゾロ"},
            "category": "Leader",
            "printings": [
                {"id": "OP01-001", "set": "OP01", "rarity": "L", "block": "1", "artist": "Katsumi",
                 "image": "https://en.onepiece-cardgame.com/images/cardlist/card/OP01-001.png", "source": "bandai",
                 "finishes": ["nonfoil"]},
                {"id": "OP01-001_p1", "set": "OP01", "rarity": "SP CARD", "block": "1", "artist": "Akira",
                 "image": "https://en.onepiece-cardgame.com/images/cardlist/card/OP01-001_p1.png", "source": "bandai",
                 "treatments": ["alternate_art"], "finishes": ["foil"]},
                {"id": "OP01-001_p1~ja", "language": "ja", "set": "OP01", "rarity": "SP CARD", "twinOf": "OP01-001_p1",
                 "image": "https://www.onepiece-cardgame.com/images/cardlist/card/OP01-001_p1.png", "source": "bandai"},
                {"id": "OP01-001~tcg99", "set": "OP02-PRE", "rarity": "L", "artOf": "OP01-001",
                 "image": "https://tcgplayer-cdn.tcgplayer.com/product/99_in_400x400.jpg", "source": "tcgplayer",
                 "identifiers": {"tcgplayerProductIds": [99]}},
            ],
        }]},
        "DON": {"cards": [{
            "number": "DON", "name": "DON!!", "names": {"en": "DON!!"}, "category": "DON",
            "printings": [
                {"id": "DON~tcg719668", "set": "OP01",
                 "image": "https://tcgplayer-cdn.tcgplayer.com/product/719668_in_400x400.jpg", "source": "tcgplayer",
                 "identifiers": {"tcgplayerProductIds": [719668]}},
            ],
        }]},
    }
    return sets, files


def test_enrich_sets_classifies_ex_series_counterparts_and_printed_size():
    sets, files = _sample_world()
    enrich.enrich_sets(sets, files)
    by_id = {s["id"]: s for s in sets}

    assert by_id["ST21"]["type"] == "starter_deck_ex"
    assert by_id["ST21"]["series"] == "Starter Deck EX"
    assert by_id["OP01"]["series"] == "Booster Pack"
    assert by_id["OP01"]["printedSize"] == 1
    assert by_id["OP02-PRE"]["series"] == "Pre-Release"
    assert "printedSize" not in by_id["OP02-PRE"]
    assert by_id["OP14-EB04"]["counterparts"] == ["OP14", "EB04"]
    assert by_id["OP14"]["counterparts"] == ["OP14-EB04"]
    assert by_id["EB04"]["counterparts"] == ["OP14-EB04"]
    assert by_id["OP01"]["releases"][0]["bandaiSeriesId"] == "569101"
    assert by_id["OP01"]["releases"][1]["bandaiSeriesId"] == "550101"


def test_enrich_cards_propagates_twin_metadata_normalises_rarity_and_derives_frame_flags():
    sets, files = _sample_world()
    enrich.enrich_sets(sets, files)
    enrich.enrich_cards_and_printings(sets, files, overrides={})

    ps = {p["id"]: p for b in files.values() for c in b["cards"] for p in c["printings"]}
    assert ps["OP01-001_p1"]["rarity"] == "SP"
    assert ps["OP01-001_p1~ja"]["rarity"] == "SP"
    assert ps["DON~tcg719668"]["rarity"] == "DON!!"

    # Twin propagation fills block, artist, treatments, and finishes on the Japanese twin.
    ja = ps["OP01-001_p1~ja"]
    assert ja["block"] == "1"
    assert ja["artist"] == "Akira"
    assert set(ja["treatments"]) == {"alternate_art", "sp"}
    assert ja["finishes"] == ["foil"]
    assert ja["hasParallelStar"] is True
    assert ja["isFullArt"] is True
    assert "isReprint" not in ja

    # Base printing has no parallel star or reprint flag.
    base = ps["OP01-001"]
    assert "hasParallelStar" not in base
    assert "isFullArt" not in base
    assert "isReprint" not in base

    # Pre-Release stamped printing inherits artist & block from artOf, gets stamp + isReprint.
    pre = ps["OP01-001~tcg99"]
    assert pre["artist"] == "Katsumi"
    assert pre["block"] == "1"
    assert pre["stamp"] == "Pre-Release"
    assert pre["isReprint"] is True


def test_flatten_emits_card_count_and_rarity_tier():
    sets, files = _sample_world()
    enrich.enrich_sets(sets, files)
    enrich.enrich_cards_and_printings(sets, files, overrides={})
    flat = opjson.flatten(sets, files)

    assert flat["sets"]["OP01"]["cardCount"] == {"base": 1, "total": 3}  # 2 OP01-001 en + 1 DON en
    assert flat["printings"]["OP01-001"]["rarityTier"] == 3
    assert flat["printings"]["OP01-001_p1"]["rarityTier"] == 5
    assert flat["printings"]["DON~tcg719668"]["rarityTier"] == 1


def test_decisions_validate_and_apply_overrides():
    sets, files = _sample_world()
    bad = {"NO-SUCH-ID": {"fields": {"rarity": "SR"}}}
    errs = decisions.validate_overrides(files, bad)
    assert any("not a live printing" in e for e in errs)
    assert any("why" in e for e in errs)

    good = {"OP01-001": {"fields": {"artist": "Override Artist"}, "why": "Verified on card scan"}}
    assert decisions.validate_overrides(files, good) == []
    changed = decisions.apply_print_overrides(files, good)
    assert changed == 1
    assert files["OP01"]["cards"][0]["printings"][0]["artist"] == "Override Artist"


def test_blocks_json_validates():
    blocks = opjson.load_blocks()
    assert blocks is not None
    assert opjson.validate_blocks(blocks) == []
    dup = copy.deepcopy(blocks)
    dup["blocks"].append(dup["blocks"][0])
    assert any("listed 2 times" in e for e in opjson.validate_blocks(dup))
