"""Extract structured One Piece Card Game keywords and ability markers from official English card text.

In Bandai's official English card text, keywords and ability timings appear in square brackets:
  - Ability keywords: [Rush], [Blocker], [Banish], [Double Attack], [Unblockable], [Rush: Character]
  - Trigger / Counter / Timing markers: [Trigger], [Counter], [On Play], [When Attacking],
    [On K.O.], [Activate: Main], [Main], [Once Per Turn], [Your Turn], [Opponent's Turn],
    [End of Your Turn], [On Block], [On Your Opponent's Attack], [Start of Your Main Phase]
  - DON!! conditions/costs: [DON!! x1], [DON!! x2], [DON!! -1], etc.

Extracting these deterministically gives Scryfall-style `keywords` on every card without
requiring hand-maintained lists.
"""
from __future__ import annotations

import re

# Canonical keywords & ability markers recognized in Bandai's official English text.
# Keys are normalised lower-case bracket inner strings; values are the canonical display names.
CANONICAL_TAGS: dict[str, str] = {
    "rush": "Rush",
    "rush: character": "Rush: Character",
    "blocker": "Blocker",
    "banish": "Banish",
    "double attack": "Double Attack",
    "unblockable": "Unblockable",
    "trigger": "Trigger",
    "counter": "Counter",
    "main": "Main",
    "activate: main": "Activate: Main",
    "on play": "On Play",
    "when attacking": "When Attacking",
    "on k.o.": "On K.O.",
    "on block": "On Block",
    "on your opponent's attack": "On Your Opponent's Attack",
    "once per turn": "Once Per Turn",
    "your turn": "Your Turn",
    "opponent's turn": "Opponent's Turn",
    "end of your turn": "End of Your Turn",
    "start of your main phase": "Start of Your Main Phase",
    "end of your opponent's turn": "End of Your Opponent's Turn",
}

_BRACKET = re.compile(r"\[([^\[\]]+)\]")
_DON_X = re.compile(r"^don!!\s*x\s*\d+$", re.I)
_DON_MINUS_INLINE = re.compile(r"\bdon!!\s*[-−]\s*\d+", re.I)


def _normalise_tag(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw.strip())
    s = s.replace("’", "'").replace("−", "-")
    return s.lower()


def extract(effect: str | None = None, trigger: str | None = None) -> list[str]:
    """Return sorted, deduplicated canonical keywords found in official English effect/trigger text."""
    found: set[str] = set()
    for text in (effect, trigger):
        if not text:
            continue
        for raw in _BRACKET.findall(text):
            norm = _normalise_tag(raw)
            if norm in CANONICAL_TAGS:
                found.add(CANONICAL_TAGS[norm])
            elif _DON_X.match(norm):
                found.add("DON!! x")
            elif _DON_MINUS_INLINE.fullmatch(norm):
                found.add("DON!! -")
        if _DON_MINUS_INLINE.search(text):
            found.add("DON!! -")
    if trigger:
        found.add("Trigger")
    return sorted(found)
