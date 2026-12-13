"""Unit tests for Issue #30: illustrationId, imageStatus/imageUris, art-box correlation, and Cardmarket import."""
from __future__ import annotations

import copy
import io

from PIL import Image

import import_cardmarket as cm
import link_reprint_art
import opjson
import uuids
import uuids_file
from test_uuids import SETS, bandai, card, cards, minted, printing_of, product, run, sealed


def _make_png_bytes(rgb_fn) -> bytes:
    img = Image.new("RGB", (600, 838))
    px = img.load()
    for y in range(0, 838, 4):
        for x in range(0, 600, 4):
            color = rgb_fn(x, y)
            for dy in range(min(4, 838 - y)):
                for dx in range(min(4, 600 - x)):
                    px[x + dx, y + dy] = color
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_illustration_id_groups_art_of_and_twin_of_across_languages():
    en_base = bandai("OP01-001", [10])
    en_reprint = {**bandai("OP01-001_r1", [11]), "artOf": "OP01-001"}
    en_alt = bandai("OP01-001_p1", [12])
    ja_twin = {**bandai("OP01-001~ja"), "language": "ja", "twinOf": "OP01-001"}
    ja_reprint_twin = {**bandai("OP01-001_r1~ja"), "language": "ja", "twinOf": "OP01-001_r1"}
    sets_with_ja = copy.deepcopy(SETS)
    sets_with_ja[0]["releases"].append({"language": "ja", "releaseDate": "2022-07-22"})
    c = card("OP01-001", en_base, en_reprint, en_alt, ja_twin, ja_reprint_twin)
    c["names"]["ja"] = "ロロノア・ゾロ"
    files = cards(c)
    registry = uuids.empty()
    uuids.assign(sets_with_ja, files, {}, registry)

    p_base = printing_of(files, "OP01-001")
    p_rep = printing_of(files, "OP01-001_r1")
    p_alt = printing_of(files, "OP01-001_p1")
    p_ja = printing_of(files, "OP01-001~ja")
    p_ja_rep = printing_of(files, "OP01-001_r1~ja")

    # Base, reprint, and both Japanese twins share one illustrationId; alt art gets a distinct illustrationId.
    assert p_base["illustrationId"] == p_rep["illustrationId"] == p_ja["illustrationId"] == p_ja_rep["illustrationId"]
    assert p_alt["illustrationId"] != p_base["illustrationId"]
    assert len(registry["illustrations"]["keys"]) == 2

    # Splitting an artOf link later must not cause a UUID conflict.
    del p_rep["artOf"]
    uuids.assign(sets_with_ja, files, {}, registry)
    assert p_rep["illustrationId"] != p_base["illustrationId"]
    assert uuids.errors(sets_with_ja, files, {}, registry) == []

    # Uuids.json exposes illustrations cleanly.
    flat = opjson.flatten(sets_with_ja, files, {})
    doc = uuids_file.document(flat, registry, {"version": "0.6.0", "date": "2026-12-13"})
    assert uuids_file.errors(doc, flat) == []
    assert p_base["illustrationId"] in doc["data"]["illustrations"]
    assert p_alt["illustrationId"] in doc["data"]["illustrations"]


def test_image_metadata_and_flatten_preserve_image_and_derive_status_and_uris():
    en_bandai_with_tcg = bandai("OP01-001", [12345])
    en_bandai_only = bandai("OP01-002")
    ja_bandai = {**bandai("OP01-001~ja"), "language": "ja",
                 "image": "https://www.onepiece-cardgame.com/images/cardlist/card/OP01-001.png"}
    fr_bandai = {**bandai("OP01-001~fr"), "language": "fr",
                 "image": "https://fr.onepiece-cardgame.com/images/cardlist/card/OP01-001.webp"}
    tcg_only = minted("OP01-001~tcg99", 99)

    assert opjson.image_metadata(en_bandai_with_tcg) == (
        "official_sample",
        {
            "official": en_bandai_with_tcg["image"],
            "tcgplayer": "https://tcgplayer-cdn.tcgplayer.com/product/12345_in_400x400.jpg",
        },
    )
    assert opjson.image_metadata(en_bandai_only) == (
        "official_sample",
        {"official": en_bandai_only["image"]},
    )
    assert opjson.image_metadata(ja_bandai) == (
        "official_clean",
        {"official": ja_bandai["image"]},
    )
    assert opjson.image_metadata(fr_bandai) == (
        "official_sample",
        {"official": fr_bandai["image"]},
    )
    assert opjson.image_metadata(tcg_only) == (
        "highres_scan",
        {"tcgplayer": tcg_only["image"]},
    )

    sets, files, sealed_, _ = run(cards(card("OP01-001", en_bandai_with_tcg, tcg_only)))
    flat = opjson.flatten(sets, files, sealed_)
    assert flat["printings"]["OP01-001"]["image"] == en_bandai_with_tcg["image"]
    assert flat["printings"]["OP01-001"]["imageStatus"] == "official_sample"
    assert flat["printings"]["OP01-001"]["imageUris"]["tcgplayer"].endswith("/12345_in_400x400.jpg")
    assert flat["printings"]["OP01-001~tcg99"]["imageStatus"] == "highres_scan"


def test_art_correlation_distinguishes_same_art_from_different_art(tmp_path, monkeypatch):
    same_a = tmp_path / "a.png"
    same_b = tmp_path / "b.png"
    diff = tmp_path / "c.png"

    # Same interior gradient, completely different border/frame colors (simulating reprint frame/foil border).
    same_a.write_bytes(_make_png_bytes(
        lambda x, y: (x % 256, (y // 2) % 256, (x + y) % 256) if 80 <= x <= 520 and 100 <= y <= 400 else (20, 20, 20)
    ))
    same_b.write_bytes(_make_png_bytes(
        lambda x, y: (x % 256, (y // 2) % 256, (x + y) % 256) if 80 <= x <= 520 and 100 <= y <= 400 else (240, 210, 40)
    ))
    diff.write_bytes(_make_png_bytes(
        lambda x, y: ((255 - x) % 256, (255 - y // 2) % 256, (x * 3) % 256)
    ))

    paths = {"OP01-001": same_a, "OP01-001_r1": same_b, "OP01-001_p1": diff}
    monkeypatch.setattr(link_reprint_art.images, "path_for", lambda _src, pid: paths[pid])
    corr = link_reprint_art.make_art_corr()
    assert corr("OP01-001", "OP01-001_r1") > 0.99
    assert corr("OP01-001", "OP01-001_p1") < 0.30

    # End-to-end link(): a close hash pair (distance 20) links when art_corr >= SAME_ART_CORR, else goes to review.
    hashes = {"OP01-001": 0, "OP01-001_r1": (1 << 20) - 1, "OP01-001_p1": ((1 << 20) - 1) << 20}
    links, close, missing = link_reprint_art.link(
        [{"id": "OP01-001"}, {"id": "OP01-001_r1"}, {"id": "OP01-001_p1"}],
        hash_of=lambda p: hashes[p["id"]],
        art_corr=corr,
    )
    assert links == {"OP01-001_r1": "OP01-001"}
    assert len(close) == 1 and close[0]["printing"] == "OP01-001_p1"
    assert missing == []


def test_cardmarket_singles_and_sealed_matching_and_ambiguity_guards():
    assert cm.extract_card_number("Roronoa Zoro (OP01-001)") == "OP01-001"
    assert cm.extract_card_number("Don!! (OP15)") is None

    files = cards(
        card("OP01-001", bandai("OP01-001"), bandai("OP01-001_p1")),  # 2 printings
        card("OP01-002", bandai("OP01-002")),                         # 1 printing
        card("OP01-003", bandai("OP01-003")),                         # 1 printing, 1 CM match
    )
    singles = [
        {"idProduct": 100, "idExpansion": 5229, "name": "Roronoa Zoro (OP01-001)"},
        {"idProduct": 101, "idExpansion": 5229, "name": "Roronoa Zoro (OP01-001)"},  # multi-variant: must NOT guess
        {"idProduct": 102, "idExpansion": 5229, "name": "Trafalgar Law (OP01-002)"},
        {"idProduct": 103, "idExpansion": 5229, "name": "Monkey.D.Luffy (OP01-003)"},
        {"idProduct": 104, "idExpansion": 5229, "name": "Ghost Card (OP01-999)"},    # unmatched in opjson
        {"idProduct": 105, "idExpansion": 9999, "name": "Unmapped (OP01-002)"},      # unmapped expansion
    ]
    expansions = {5229: {"set": "OP01", "language": "en", "name": "Romance Dawn"}}
    matches, report = cm.match_singles(singles, files, expansions)
    assert matches == {"OP01-002": 102, "OP01-003": 103}
    assert report["multiVariantCount"] == 1
    assert report["unmatchedCmCount"] == 1

    # Curated override resolves one variant, leaving the other 1-to-1 pair unambiguous by elimination.
    matches_ov, _ = cm.match_singles(singles, files, expansions, overrides={"OP01-001": 100})
    assert matches_ov["OP01-001"] == 100
    assert matches_ov["OP01-001_p1"] == 101

    # Sealed matching: skips lots (1626), maps booster/box/case cleanly, routes multi-wave boxes to ambiguous.
    sealed_data = {
        "OP01": {"products": [
            {"id": "op01-pack", "set": "OP01", "category": "booster_pack", "name": "Romance Dawn - Booster Pack",
             "contentsStatus": "unknown", "contents": {}, "sources": ["https://example.com"]},
            {"id": "op01-box-w1", "set": "OP01", "category": "booster_box", "name": "Romance Dawn - Booster Box (Wave 1)",
             "contentsStatus": "unknown", "contents": {}, "sources": ["https://example.com"]},
            {"id": "op01-box-w2", "set": "OP01", "category": "booster_box", "name": "Romance Dawn - Booster Box (Wave 2)",
             "contentsStatus": "unknown", "contents": {}, "sources": ["https://example.com"]},
        ]},
        "ST01-PRE": {"products": [
            {"id": "st01-pre-deck", "set": "ST01-PRE", "category": "starter_deck",
             "name": "Super Pre-Release Starter Deck 1", "contentsStatus": "unknown", "contents": {},
             "sources": ["https://example.com"]},
        ]},
    }
    expansions[5237] = {"set": "ST01", "language": "en", "name": "ST01", "singles": False, "preReleaseSet": "ST01-PRE"}
    nonsingles = [
        {"idProduct": 500, "idExpansion": 5229, "idCategory": 1622, "name": "Romance Dawn Booster"},
        {"idProduct": 501, "idExpansion": 5229, "idCategory": 1624, "name": "Romance Dawn Booster Box"},
        {"idProduct": 502, "idExpansion": 5229, "idCategory": 1626, "name": "Common Set - Romance Dawn (OP01)"},
        {"idProduct": 503, "idExpansion": 5237, "idCategory": 1625, "name": "Super PreRelease Starter Deck: Straw Hat Crew"},
    ]
    s_matches, s_report = cm.match_sealed(nonsingles, sealed_data, expansions)
    assert s_matches == {"op01-pack": 500, "st01-pre-deck": 503}
    assert s_report["ambiguousCount"] == 1
    assert s_report["ignoredCount"] == 1


def test_duplicate_cardmarket_or_cardtrader_ids_fail_validation():
    p1 = {**bandai("OP01-001"), "identifiers": {"cardmarketProductId": 777}}
    p2 = {**bandai("OP01-002"), "identifiers": {"cardmarketProductId": 777}}
    errs = opjson.validate(SETS, cards(card("OP01-001", p1), card("OP01-002", p2)))
    assert any("Cardmarket product 777" in e for e in errs)

    p3 = {**bandai("OP01-001"), "identifiers": {"cardtraderId": 888}}
    s1 = {**product("op01-box", 5), "identifiers": {"tcgplayerProductIds": [5], "cardtraderId": 888}}
    errs2 = opjson.validate(SETS, cards(card("OP01-001", p3)), sealed(s1))
    assert any("CardTrader blueprint 888" in e for e in errs2)
