"""Unit tests for canonical rarities (tools/rarities.py) and rarityTier emission."""
from __future__ import annotations

import pytest

import rarities


def test_normalise_maps_all_upstream_aliases_to_canonical_codes():
    assert rarities.normalise("C") == "C"
    assert rarities.normalise("Common") == "C"
    assert rarities.normalise("UC") == "UC"
    assert rarities.normalise("Uncommon") == "UC"
    assert rarities.normalise("R") == "R"
    assert rarities.normalise("L") == "L"
    assert rarities.normalise("SR") == "SR"
    assert rarities.normalise("SEC") == "SEC"
    assert rarities.normalise("SP") == "SP"
    assert rarities.normalise("SP CARD") == "SP"
    assert rarities.normalise("SP SEC") == "SP"
    assert rarities.normalise("SR SP") == "SP"
    assert rarities.normalise("SPカード") == "SP"
    assert rarities.normalise("Carte SP") == "SP"
    assert rarities.normalise("TR") == "TR"
    assert rarities.normalise("PR") == "P"
    assert rarities.normalise("Promo") == "P"
    assert rarities.normalise("DON!!") == "DON!!"
    assert rarities.normalise("DON") == "DON!!"
    assert rarities.normalise("None") is None
    assert rarities.normalise("") is None
    assert rarities.normalise(None) is None


def test_normalise_rejects_unknown_rarity():
    with pytest.raises(ValueError, match="unknown rarity"):
        rarities.normalise("MYTHIC")


def test_tier_ladder_and_display_names():
    for code in rarities.CODES:
        assert 1 <= rarities.tier(code) <= 5
        assert rarities.display_name(code)
    assert rarities.tier("C") == 1
    assert rarities.tier("DON!!") == 1
    assert rarities.tier("UC") == 2
    assert rarities.tier("P") == 2
    assert rarities.tier("R") == 3
    assert rarities.tier("L") == 3
    assert rarities.tier("SR") == 4
    assert rarities.tier("SEC") == 5
    assert rarities.tier("SP") == 5
    assert rarities.tier("TR") == 5
    assert rarities.tier(None) is None
