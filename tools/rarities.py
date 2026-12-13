"""Canonical One Piece Card Game rarities, rarity tiers, and normalisers.

Modeled on ygjson/tools/rarities.py: one module is the single source of truth for
rarity codes across Bandai's regional card lists (en, ja, fr, asia-en, zh-cn, ko)
and TCGplayer / TCGCSV.

Every physical One Piece card prints a short code in the lower-right corner:
  C      Common         (tier 1)
  UC     Uncommon       (tier 2)
  R      Rare           (tier 3)
  L      Leader         (tier 3)
  SR     Super Rare     (tier 4)
  SEC    Secret Rare    (tier 5)
  SP     Special Rare   (tier 5 — Bandai's HTML lists "SP CARD" / "SPカード")
  TR     Treasure Rare  (tier 5)
  P      Promo          (tier 2)
  DON!!  DON!!          (tier 1)
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RarityInfo:
    code: str
    name: str
    tier: int  # 1 (Common/DON!!) .. 5 (SEC/SP/TR)
    sort_order: int


RARITIES: dict[str, RarityInfo] = {
    "C": RarityInfo("C", "Common", 1, 10),
    "UC": RarityInfo("UC", "Uncommon", 2, 20),
    "R": RarityInfo("R", "Rare", 3, 30),
    "L": RarityInfo("L", "Leader", 3, 35),
    "SR": RarityInfo("SR", "Super Rare", 4, 40),
    "SEC": RarityInfo("SEC", "Secret Rare", 5, 50),
    "SP": RarityInfo("SP", "Special Rare", 5, 60),
    "TR": RarityInfo("TR", "Treasure Rare", 5, 65),
    "P": RarityInfo("P", "Promo", 2, 70),
    "DON!!": RarityInfo("DON!!", "DON!!", 1, 80),
}

CODES: tuple[str, ...] = tuple(RARITIES)

# Upstream spellings from Bandai regional card lists and TCGplayer/TCGCSV.
ALIASES: dict[str, str | None] = {
    "C": "C",
    "Common": "C",
    "UC": "UC",
    "Uncommon": "UC",
    "R": "R",
    "Rare": "R",
    "L": "L",
    "Leader": "L",
    "SR": "SR",
    "Super Rare": "SR",
    "SEC": "SEC",
    "Secret Rare": "SEC",
    "SP": "SP",
    "SP CARD": "SP",
    "SP C": "SP",
    "SP UC": "SP",
    "SP R": "SP",
    "SP L": "SP",
    "SP SR": "SP",
    "SP SEC": "SP",
    "SP P": "SP",
    "C SP": "SP",
    "UC SP": "SP",
    "R SP": "SP",
    "L SP": "SP",
    "SR SP": "SP",
    "SEC SP": "SP",
    "P SP": "SP",
    "SPカード": "SP",
    "Special Rare": "SP",
    "Carte SP": "SP",
    "TR": "TR",
    "Treasure Rare": "TR",
    "P": "P",
    "PR": "P",
    "Promo": "P",
    "DON!!": "DON!!",
    "DON": "DON!!",
    "None": None,
    "": None,
}


def normalise(raw: str | None) -> str | None:
    """Map an upstream rarity label to its canonical code, or None for empty/'None'.

    Raises ValueError on an unrecognised non-empty string so new upstream rarities
    are surfaced explicitly rather than silently passed through.
    """
    if raw is None:
        return None
    cleaned = raw.strip()
    if cleaned in ALIASES:
        return ALIASES[cleaned]
    upper = cleaned.upper()
    if upper in ALIASES:
        return ALIASES[upper]
    raise ValueError(f"unknown rarity {raw!r}; add it to tools/rarities.py")


def tier(code: str | None) -> int | None:
    """Value ladder tier 1..5 for a canonical rarity code, or None if absent."""
    info = RARITIES.get(code or "")
    return info.tier if info else None


def display_name(code: str) -> str:
    return RARITIES[code].name
