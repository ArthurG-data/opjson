"""Unit tests for Issue #32 review backlog burn-down improvements across tools."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import import_key_art
import import_limitless
import import_logos
import import_tcgplayer
import link_twins
import ocr_artists
import tcgcsv


def _prod(pid: int, name: str, number: str = "P-078") -> tcgcsv.Product:
    return tcgcsv.Product(
        product_id=pid,
        name=name,
        clean_name=name,
        image_url="",
        url="",
        group_id=1,
        extended={"Number": number},
    )


def test_link_twins_variant_kind_and_art_corr() -> None:
    assert link_twins._variant_kind("OP01-001_p2~ja") == "p"
    assert link_twins._variant_kind("OP01-001_r1") == "r"
    assert link_twins._variant_kind("OP01-001~ja") is None

    # Disambiguates _p vs _r when both are within TWIN_SAME bits
    ja = [{"id": "OP01-001_p1~ja", "set": "PRB01", "rarity": "C"}]
    en = [
        {"id": "OP01-001_r1", "set": "PRB01", "rarity": "C"},
        {"id": "OP01-001_p2", "set": "PRB01", "rarity": "C"},
    ]
    hashes = {"OP01-001_p1~ja": 0, "OP01-001_r1": 0b111, "OP01-001_p2": 0b1111}
    links, review = link_twins.match(ja, en, set(), lambda p: hashes[p["id"]])
    assert links == {"OP01-001_p1~ja": {"en": "OP01-001_p2", "distance": 4}}
    assert review == []

    # Settles a single close candidate (20 < d < 40) when interior art_corr >= SAME_ART_CORR
    ja2 = [{"id": "OP02-001_p1~ja", "set": "OP02", "rarity": "SR"}]
    en2 = [{"id": "OP02-001_p2", "set": "OP02", "rarity": "SR"}]
    # 25 bits apart: > TWIN_SAME (20) and < REVIEW_BELOW (40)
    hashes2 = {"OP02-001_p1~ja": 0, "OP02-001_p2": (1 << 25) - 1}
    links2, review2 = link_twins.match(
        ja2, en2, set(), lambda p: hashes2[p["id"]], art_corr=lambda a, b: 0.91
    )
    assert links2 == {"OP02-001_p1~ja": {"en": "OP02-001_p2", "distance": 25}}
    assert review2 == []


def test_ocr_artists_cleaning_and_noise_filter() -> None:
    assert ocr_artists.credit_name("TV animation ONE PIECE Key Animation: Katsumi Ishizuka") == "Katsumi Ishizuka"
    assert ocr_artists.credit_name("TV animation ONE PIECE Key Animalion: Katsumi Ishizuka") == "Katsumi Ishizuka"
    assert ocr_artists.credit_name("TV animation ONE PIECE General Animation Director: Midori Matsuda") == "Midori Matsuda"
    assert ocr_artists.is_border_noise("NOT FOR SALE")
    assert ocr_artists.is_border_noise("SAMPLE")
    assert ocr_artists.is_border_noise("ANEN")
    assert not ocr_artists.is_border_noise("Katsumi Ishizuka")


def test_tcgplayer_exact_cardset_and_event_normalisation() -> None:
    # Exact cardSet match prevents "CS 25-26 Event Pack" colliding with "CS 25-26 Event Pack Finalist Ver."
    p_base = _prod(649618, "Zoro-Juurou (CS 25-26 Event Pack)", "OP05-067")
    p_fin = _prod(649663, "Zoro-Juurou (CS 25-26 Event Pack Finalist Ver.)", "OP05-067")
    csets = {
        "OP05-067_p5": "CS 25-26 Event Pack",
        "OP05-067_p6": "CS 25-26 Event Pack Finalist Ver.",
    }
    assert import_tcgplayer.card_set_pick(p_base, list(csets), csets.get, normalised=True) == "OP05-067_p5"
    assert import_tcgplayer.card_set_pick(p_fin, list(csets), csets.get, normalised=True) == "OP05-067_p6"

    # 2025 Vol.1 -> 25-26 Season 1 + champion role disambiguation
    p_champ = _prod(623632, "Adio (Online Regional Champion Card Set 2025 Vol.1)", "P-078")
    p_fin2 = _prod(623620, "Adio (Offline Regional Finalist Card Set 2025 Vol.1)", "P-078")
    reg_sets = {
        "P-078_p1": "Offline Regional Finalist Card Set 25-26 Season 1",
        "P-078_p4": "Online Regional Finalist Card Set 25-26 Season 1",
        "P-078_p5": "Online Regional Champion Card Set 25-26 Season 1",
    }
    assert import_tcgplayer.card_set_pick(p_champ, list(reg_sets), reg_sets.get, normalised=True) == "P-078_p5"
    assert import_tcgplayer.card_set_pick(p_fin2, list(reg_sets), reg_sets.get, normalised=True) == "P-078_p1"

    # "Vol. 2" filler matches Bandai's "Top Player Pack 2"
    p_top = _prod(668421, "Vinsmoke Sora (CS 25-26 Top Player Pack Vol. 2)", "OP06-063")
    top_sets = {
        "OP06-063_p2": "CS 25-26 Top Player Pack 2",
        "OP06-063_p3": "CS 25-26 Finalist Card Set 2",
    }
    assert import_tcgplayer.card_set_pick(p_top, list(top_sets), top_sets.get, normalised=True) == "OP06-063_p2"


def test_limitless_disagreement_classification() -> None:
    en = {
        "OP01-001": {"id": "OP01-001", "source": "bandai", "illustrationId": "art-a"},
        "OP01-001_p1": {"id": "OP01-001_p1", "source": "bandai", "illustrationId": "art-a"},
        "OP01-001_p2": {"id": "OP01-001_p2", "source": "bandai", "illustrationId": "art-b"},
        "OP01-001~tcg1": {"id": "OP01-001~tcg1", "source": "tcgplayer"},
    }
    all_p = {
        **en,
        "OP01-001_p3~ja": {"id": "OP01-001_p3~ja", "source": "bandai", "twinOf": "OP01-001_p2"},
        "OP01-001_p9~ja": {"id": "OP01-001_p9~ja", "source": "bandai"},
    }
    assert import_limitless.classify_disagreement("OP01-001_p9", en["OP01-001~tcg1"], en, all_p) == "mintedNotOnEnBandai"
    assert import_limitless.classify_disagreement("OP01-001", en["OP01-001~tcg1"], en, all_p) == "mintedCollapsedByLimitless"
    assert import_limitless.classify_disagreement("OP01-001_p9", en["OP01-001"], en, all_p) == "jaSuffixNotOnEnBandai"
    assert import_limitless.classify_disagreement("OP01-001_p99", en["OP01-001"], en, all_p) == "limitlessIdNotInEnBandai"
    assert import_limitless.classify_disagreement("OP01-001", en["OP01-001_p1"], en, all_p) == "sameIllustrationSuffix"
    assert import_limitless.classify_disagreement("OP01-001_p2", en["OP01-001"], en, all_p) is None


def test_logos_and_key_art_filters() -> None:
    # import_logos skips site chrome /common/ paths
    html = '<img src="/images/common/logo.png"><img src="/images/products/boosters/op17/logo.png">'
    found = import_logos.find_logos(html, "https://en.onepiece-cardgame.com/products/boosters/op17.php")
    urls = [u for u, _ in found]
    assert urls == ["https://en.onepiece-cardgame.com/images/products/boosters/op17/logo.png"]

    # import_key_art maps ld01.php to LT01 and skips multi-deck overview pages
    assert import_key_art.page_sets("", "https://en.onepiece-cardgame.com/products/decks/ld01.php") == ["LT01"]
    assert import_key_art.page_sets("", "https://en.onepiece-cardgame.com/products/decks/st01-04.php") == []
